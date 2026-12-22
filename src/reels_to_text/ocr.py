"""Local Windows OCR for reducing targeted visual evidence sent to Copilot."""

import base64
import json
import re
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path, PureWindowsPath
from typing import Literal

from pydantic import Field

from reels_to_text.frames import LABEL_SCAN_CUE_ID, TargetedFrameMapping
from reels_to_text.interpretation import TargetedVisualGap
from reels_to_text.models import (
    TARGETED_CAPTURE_LIMIT,
    TARGETED_FRAME_LIMIT,
    Contract,
    FrameEvidence,
    Text,
)

_OCR_TIMEOUT_SECONDS = 45
_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$awaiter = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
function Resolve-Async($operation, [Type]$type) {
    $task = $awaiter.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $ocr) {
    $message = '{"status":"unavailable","reason":' +
        '"No Windows OCR language is installed."}'
    [Console]::Out.Write($message)
    exit 0
}
$results = @(
    foreach ($item in $inputs) {
        $file = Resolve-Async `
            ([Windows.Storage.StorageFile]::GetFileFromPathAsync($item.path)) `
            ([Windows.Storage.StorageFile])
        $access = [Windows.Storage.FileAccessMode,Windows.Storage,ContentType=WindowsRuntime]::Read
        $stream = Resolve-Async ($file.OpenAsync($access)) `
            ([Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime])
        try {
            $decoder = Resolve-Async `
                ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) `
                ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Resolve-Async `
                ($decoder.GetSoftwareBitmapAsync()) `
                ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime])
            try {
                $recognized = Resolve-Async `
                    ($ocr.RecognizeAsync($bitmap)) `
                    ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
                $text = ($recognized.Text -replace '\s+', ' ').Trim()
                if ($text.Length -gt 500) { $text = $text.Substring(0, 500) }
                [PSCustomObject]@{ frame_id = $item.frame_id; text = $text }
            }
            finally { $bitmap.Dispose() }
        }
        finally { $stream.Dispose() }
    }
)
ConvertTo-Json -InputObject $results -Depth 3 -Compress
"""


class TargetedOcrRecord(Contract):
    status: Literal["not_requested", "completed", "unavailable", "failed"] = "not_requested"
    text_by_frame: dict[str, Text] = Field(default_factory=dict, max_length=TARGETED_CAPTURE_LIMIT)
    selected_frame_ids_by_candidate: dict[str, list[str]] = Field(default_factory=dict)
    fallback_candidate_ids: list[Text] = Field(default_factory=list)
    failure_reason: Text | None = None


class LocalOcrResult(Contract):
    status: Literal["completed", "unavailable", "failed"]
    text_by_frame: dict[str, str] = Field(default_factory=dict, max_length=TARGETED_CAPTURE_LIMIT)
    failure_reason: str | None = None


class TargetedFrameSelection(Contract):
    frames: list[FrameEvidence] = Field(max_length=TARGETED_FRAME_LIMIT)
    mappings: list[TargetedFrameMapping] = Field(max_length=TARGETED_CAPTURE_LIMIT)
    record: TargetedOcrRecord


def _readable_frame_paths(
    frames: list[FrameEvidence], frame_root: str | Path
) -> list[dict[str, str]]:
    if len(frames) > TARGETED_CAPTURE_LIMIT:
        raise ValueError("OCR frame count exceeds the targeted capture limit.")
    root = Path(frame_root).resolve(strict=True)
    inputs = []
    for frame in frames:
        path = (root / Path(*PureWindowsPath(frame.path).parts)).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("An OCR frame is outside its retained evidence directory.")
        if path.suffix.casefold() not in {".jpg", ".jpeg", ".png"}:
            raise ValueError("OCR accepts only retained JPEG or PNG frames.")
        inputs.append({"frame_id": frame.id, "path": str(path)})
    return inputs


def _encoded_powershell(script: str) -> str:
    wrapper = f"$inputs = [Console]::In.ReadToEnd() | ConvertFrom-Json\n{script}"
    return base64.b64encode(wrapper.encode("utf-16le")).decode("ascii")


def recognize_frame_text(frames: list[FrameEvidence], frame_root: str | Path) -> LocalOcrResult:
    """Run Windows' installed OCR engine locally; never send frames to a service."""
    if not frames:
        return LocalOcrResult(status="completed")
    if sys.platform != "win32":
        return LocalOcrResult(
            status="unavailable",
            failure_reason="Windows OCR is unavailable on this platform.",
        )
    if len({frame.id for frame in frames}) != len(frames):
        raise ValueError("OCR frame identifiers must be unique.")
    inputs = _readable_frame_paths(frames, frame_root)
    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                _encoded_powershell(_OCR_SCRIPT),
            ],
            input=json.dumps(inputs, ensure_ascii=True),
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="strict",
            timeout=_OCR_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        return LocalOcrResult(
            status="unavailable",
            failure_reason="Windows PowerShell is not available.",
        )
    except subprocess.TimeoutExpired:
        return LocalOcrResult(status="failed", failure_reason="Local OCR exceeded its time limit.")
    except (OSError, UnicodeError) as error:
        return LocalOcrResult(status="failed", failure_reason=f"Local OCR failed: {error}")
    if completed.returncode != 0:
        reason = completed.stderr.strip()[:500] or "Windows OCR returned an error."
        return LocalOcrResult(status="failed", failure_reason=reason)
    try:
        decoded = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        return LocalOcrResult(
            status="failed", failure_reason=f"Windows OCR returned invalid output: {error.msg}."
        )
    if isinstance(decoded, dict):
        if decoded.get("status") == "unavailable":
            return LocalOcrResult(
                status="unavailable",
                failure_reason=str(decoded.get("reason", "No Windows OCR language is installed.")),
            )
        decoded = [decoded]
    if not isinstance(decoded, list):
        return LocalOcrResult(status="failed", failure_reason="Windows OCR output was not a list.")
    known_ids = {frame.id for frame in frames}
    text_by_frame: dict[str, str] = {}
    returned_ids: set[str] = set()
    for item in decoded:
        if (
            not isinstance(item, dict)
            or item.get("frame_id") not in known_ids
            or not isinstance(item.get("text"), str)
            or item["frame_id"] in returned_ids
        ):
            return LocalOcrResult(
                status="failed", failure_reason="Windows OCR output did not match sampled frames."
            )
        returned_ids.add(item["frame_id"])
        text = " ".join(item["text"].split())[:500]
        if text:
            text_by_frame[item["frame_id"]] = text
    if returned_ids != known_ids:
        return LocalOcrResult(
            status="failed", failure_reason="Windows OCR did not return every sampled frame."
        )
    return LocalOcrResult(status="completed", text_by_frame=text_by_frame)


_NAME_WORD = re.compile(r"[A-Za-z]{4,}")
_NAME_VOWELS = frozenset("aeioAEIO")


def _name_words(text: str) -> list[str]:
    separated = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return [word for word in _NAME_WORD.findall(separated) if _NAME_VOWELS.intersection(word)]


def _same_label(first: str, second: str) -> bool:
    return SequenceMatcher(None, first, second).ratio() >= 0.9


def _same_scan_label(first: str, second: str) -> bool:
    first_words, second_words = set(first.split()), set(second.split())
    overlap = len(first_words & second_words) / max(1, len(first_words | second_words))
    return SequenceMatcher(None, first, second).ratio() >= 0.84 or overlap >= 0.7


def match_scanned_name_frames(
    frames: list[FrameEvidence],
    candidates: list[TargetedVisualGap],
    ocr: LocalOcrResult,
) -> dict[str, FrameEvidence]:
    """Align repeated OCR labels to unnamed recommendations by order and citation time."""
    names = sorted(
        (candidate for candidate in candidates if candidate.gap_kind == "name"),
        key=lambda candidate: candidate.recommendation_index,
    )
    groups: list[list[FrameEvidence]] = []
    group_labels: list[str] = []
    for frame in sorted(frames, key=lambda item: item.timestamp_seconds):
        words = _name_words(ocr.text_by_frame.get(frame.id, ""))
        if len(words) < 2 and not any(len(word) >= 7 for word in words):
            continue
        label = " ".join(word.casefold() for word in words)
        if (
            groups
            and frame.timestamp_seconds - groups[-1][-1].timestamp_seconds <= 2.2
            and _same_scan_label(label, group_labels[-1])
        ):
            groups[-1].append(frame)
            if len(words) > len(group_labels[-1].split()):
                group_labels[-1] = label
        else:
            groups.append([frame])
            group_labels.append(label)
    if not names or not groups:
        return {}

    representatives = [
        min(
            group,
            key=lambda frame: (
                -len(_name_words(ocr.text_by_frame.get(frame.id, ""))),
                -sum(map(len, _name_words(ocr.text_by_frame.get(frame.id, "")))),
                frame.timestamp_seconds,
            ),
        )
        for group in groups
    ]
    skip_candidate_cost, skip_group_cost = 4.0, 0.25
    costs = [[float("inf")] * (len(groups) + 1) for _ in range(len(names) + 1)]
    actions: list[list[str | None]] = [[None] * (len(groups) + 1) for _ in range(len(names) + 1)]
    costs[0][0] = 0.0
    for group_index in range(1, len(groups) + 1):
        costs[0][group_index] = costs[0][group_index - 1] + skip_group_cost
        actions[0][group_index] = "skip_group"
    for candidate_index in range(1, len(names) + 1):
        costs[candidate_index][0] = costs[candidate_index - 1][0] + skip_candidate_cost
        actions[candidate_index][0] = "skip_candidate"

    for candidate_index, candidate in enumerate(names, 1):
        anchor = candidate.cue_refs[0].timestamp_seconds
        for group_index, frame in enumerate(representatives, 1):
            choices = (
                (
                    costs[candidate_index - 1][group_index - 1]
                    + abs(frame.timestamp_seconds - anchor),
                    "match",
                ),
                (costs[candidate_index - 1][group_index] + skip_candidate_cost, "skip_candidate"),
                (costs[candidate_index][group_index - 1] + skip_group_cost, "skip_group"),
            )
            costs[candidate_index][group_index], actions[candidate_index][group_index] = min(
                choices, key=lambda item: (item[0], item[1] != "match")
            )

    matches: dict[str, FrameEvidence] = {}
    candidate_index, group_index = len(names), len(groups)
    while candidate_index or group_index:
        action = actions[candidate_index][group_index]
        if action == "match":
            matches[names[candidate_index - 1].candidate_id] = representatives[group_index - 1]
            candidate_index -= 1
            group_index -= 1
        elif action == "skip_candidate":
            candidate_index -= 1
        elif action == "skip_group":
            group_index -= 1
        else:
            break
    return matches


def select_named_frames(
    frames: list[FrameEvidence],
    mappings: list[TargetedFrameMapping],
    candidates: list[TargetedVisualGap],
    ocr: LocalOcrResult,
) -> TargetedFrameSelection:
    """Select OCR-positive name frames; keep cue-window frames as a bounded fallback."""
    frame_by_id = {frame.id: frame for frame in frames}
    candidate_by_id = {candidate.candidate_id: candidate for candidate in candidates}
    frames_by_candidate: dict[str, list[str]] = {}
    always_selected: set[str] = set()
    for mapping in mappings:
        if mapping.frame_id not in frame_by_id:
            continue
        if mapping.candidate_id in candidate_by_id:
            ids = frames_by_candidate.setdefault(mapping.candidate_id, [])
            if mapping.frame_id not in ids:
                ids.append(mapping.frame_id)
        else:
            always_selected.add(mapping.frame_id)
    mapped_ids = {mapping.frame_id for mapping in mappings}
    always_selected.update(frame.id for frame in frames if frame.id not in mapped_ids)

    anchors = {
        candidate.candidate_id: candidate.cue_refs[0].timestamp_seconds for candidate in candidates
    }

    def distance(candidate_id: str, frame_id: str) -> float:
        return abs(frame_by_id[frame_id].timestamp_seconds - anchors[candidate_id])

    labels = {
        frame_id: " ".join(word.casefold() for word in _name_words(text))
        for frame_id, text in ocr.text_by_frame.items()
        if frame_id in frame_by_id and _name_words(text)
    }
    name_candidates = {
        candidate.candidate_id for candidate in candidates if candidate.gap_kind == "name"
    }
    scan_options = sorted(
        (
            (candidate_id, frame_id)
            for candidate_id in name_candidates
            for frame_id in frames_by_candidate.get(candidate_id, [])
            if frame_id in labels
            and any(
                mapping.frame_id == frame_id and mapping.cue_id == LABEL_SCAN_CUE_ID
                for mapping in mappings
            )
        ),
        key=lambda option: (
            distance(*option),
            -len(labels[option[1]].split()),
            -sum(map(len, labels[option[1]].split())),
        ),
    )
    selected_by_candidate: dict[str, list[str]] = {}
    claimed_frames: set[str] = set()
    claimed_labels: list[str] = []

    def is_claimed(frame_id: str) -> bool:
        label = labels.get(frame_id)
        return frame_id in claimed_frames or (
            label is not None and any(_same_label(label, other) for other in claimed_labels)
        )

    for candidate_id, frame_id in scan_options:
        if candidate_id in selected_by_candidate or is_claimed(frame_id):
            continue
        selected_by_candidate[candidate_id] = [frame_id]
        claimed_frames.add(frame_id)
        claimed_labels.append(labels[frame_id])

    fallback_ids: list[str] = []
    for candidate in candidates:
        candidate_id = candidate.candidate_id
        own = frames_by_candidate.get(candidate_id, [])
        if candidate.gap_kind != "name":
            selected_by_candidate[candidate_id] = own
            continue
        if candidate_id in selected_by_candidate:
            continue
        fallback_ids.append(candidate_id)
        positive = [frame_id for frame_id in own if frame_id in labels and not is_claimed(frame_id)]
        if positive:
            selected_by_candidate[candidate_id] = [
                min(positive, key=lambda frame_id: (distance(candidate_id, frame_id), frame_id))
            ]
            claimed_frames.add(selected_by_candidate[candidate_id][0])
            claimed_labels.append(labels[selected_by_candidate[candidate_id][0]])
        else:
            selected_by_candidate[candidate_id] = [
                frame_id for frame_id in own if not is_claimed(frame_id)
            ]

    def submitted_ids() -> set[str]:
        return always_selected.union(*selected_by_candidate.values())

    while len(submitted_ids()) > TARGETED_FRAME_LIMIT:
        trimmable = [
            candidate_id
            for candidate_id in fallback_ids
            if len(selected_by_candidate[candidate_id]) > 1
        ]
        if not trimmable:
            raise ValueError("Targeted frames exceed the submission limit.")
        candidate_id = max(trimmable, key=lambda item: len(selected_by_candidate[item]))
        ids = selected_by_candidate[candidate_id]
        ids.remove(max(ids, key=lambda frame_id: distance(candidate_id, frame_id)))

    selected_ids = submitted_ids()
    selected_frames = [frame for frame in frames if frame.id in selected_ids]
    selected_mappings = [
        mapping
        for mapping in mappings
        if mapping.frame_id in selected_ids
        and (
            mapping.candidate_id not in selected_by_candidate
            or mapping.frame_id in selected_by_candidate[mapping.candidate_id]
        )
    ]
    return TargetedFrameSelection(
        frames=selected_frames,
        mappings=selected_mappings,
        record=TargetedOcrRecord(
            status=ocr.status if name_candidates else "not_requested",
            text_by_frame={
                frame_id: text for frame_id, text in ocr.text_by_frame.items() if text.strip()
            },
            selected_frame_ids_by_candidate=selected_by_candidate,
            fallback_candidate_ids=fallback_ids,
            failure_reason=ocr.failure_reason,
        ),
    )
