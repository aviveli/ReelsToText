"""Local Windows OCR for reducing targeted visual evidence sent to Copilot."""

import base64
import json
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from typing import Literal

from pydantic import Field

from reels_to_text.frames import TargetedFrameMapping
from reels_to_text.interpretation import TargetedVisualGap
from reels_to_text.models import (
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
    text_by_frame: dict[str, Text] = Field(default_factory=dict, max_length=TARGETED_FRAME_LIMIT)
    selected_frame_ids_by_candidate: dict[str, list[str]] = Field(default_factory=dict)
    fallback_candidate_ids: list[Text] = Field(default_factory=list)
    failure_reason: Text | None = None


class LocalOcrResult(Contract):
    status: Literal["completed", "unavailable", "failed"]
    text_by_frame: dict[str, str] = Field(default_factory=dict, max_length=TARGETED_FRAME_LIMIT)
    failure_reason: str | None = None


class TargetedFrameSelection(Contract):
    frames: list[FrameEvidence] = Field(max_length=TARGETED_FRAME_LIMIT)
    mappings: list[TargetedFrameMapping] = Field(max_length=TARGETED_FRAME_LIMIT)
    record: TargetedOcrRecord


def _readable_frame_paths(
    frames: list[FrameEvidence], frame_root: str | Path
) -> list[dict[str, str]]:
    if len(frames) > TARGETED_FRAME_LIMIT:
        raise ValueError("OCR frame count exceeds the targeted frame limit.")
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


def recognize_frame_text(frames: list[FrameEvidence], frame_root: str | Path) -> LocalOcrResult:
    """Run Windows' installed OCR engine locally; never send frames to a service."""
    if not frames:
        return LocalOcrResult(status="completed")
    if sys.platform != "win32":
        return LocalOcrResult(
            status="unavailable",
            failure_reason=(
                "Windows OCR is unavailable on this platform; all sampled frames are retained."
            ),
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
                _encoded_powershell(_OCR_SCRIPT, inputs),
            ],
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="strict",
            timeout=_OCR_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        return LocalOcrResult(
            status="unavailable",
            failure_reason="Windows PowerShell is not available; all sampled frames are retained.",
        )
    except subprocess.TimeoutExpired:
        return LocalOcrResult(
            status="failed",
            failure_reason="Local OCR exceeded its time limit; all sampled frames are retained.",
        )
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
    for item in decoded:
        if (
            not isinstance(item, dict)
            or item.get("frame_id") not in known_ids
            or not isinstance(item.get("text"), str)
            or item["frame_id"] in text_by_frame
        ):
            return LocalOcrResult(
                status="failed", failure_reason="Windows OCR output did not match sampled frames."
            )
        text = " ".join(item["text"].split())[:500]
        if text:
            text_by_frame[item["frame_id"]] = text
    if set(item.get("frame_id") for item in decoded if isinstance(item, dict)) != known_ids:
        return LocalOcrResult(
            status="failed", failure_reason="Windows OCR did not return every sampled frame."
        )
    return LocalOcrResult(status="completed", text_by_frame=text_by_frame)


def _ocr_score(text: str) -> tuple[int, int, int]:
    words = re.findall(r"[\w]{2,}", text, flags=re.UNICODE)
    return len(words), sum(map(len, words)), len(text)


def select_named_frames(
    frames: list[FrameEvidence],
    mappings: list[TargetedFrameMapping],
    candidates: list[TargetedVisualGap],
    ocr: LocalOcrResult,
) -> TargetedFrameSelection:
    """Send one OCR-positive frame per name; retain all frames when OCR finds none."""
    frame_by_id = {frame.id: frame for frame in frames}
    selected_ids: set[str] = set()
    selected_by_candidate: dict[str, list[str]] = {}
    fallback_ids: list[str] = []
    candidate_ids = {candidate.candidate_id for candidate in candidates}

    mappings_by_candidate: dict[str, list[TargetedFrameMapping]] = {}
    for mapping in mappings:
        if mapping.candidate_id in candidate_ids:
            mappings_by_candidate.setdefault(mapping.candidate_id, []).append(mapping)
        elif mapping.frame_id in frame_by_id:
            selected_ids.add(mapping.frame_id)

    for candidate in candidates:
        candidate_mappings = mappings_by_candidate.get(candidate.candidate_id, [])
        candidate_frame_ids = list(
            dict.fromkeys(
                mapping.frame_id
                for mapping in candidate_mappings
                if mapping.frame_id in frame_by_id
            )
        )
        if candidate.gap_kind != "name":
            chosen = candidate_frame_ids
        else:
            readable = [
                frame_id
                for frame_id in candidate_frame_ids
                if len(ocr.text_by_frame.get(frame_id, "").strip()) >= 2
            ]
            if readable:
                chosen = [
                    max(readable, key=lambda frame_id: _ocr_score(ocr.text_by_frame[frame_id]))
                ]
            else:
                chosen = candidate_frame_ids
                fallback_ids.append(candidate.candidate_id)
        selected_by_candidate[candidate.candidate_id] = chosen
        selected_ids.update(chosen)

    # Keep any captured but unmapped frame visible rather than silently dropping evidence.
    selected_ids.update(
        frame.id for frame in frames if frame.id not in {mapping.frame_id for mapping in mappings}
    )
    selected_frames = [frame for frame in frames if frame.id in selected_ids]
    selected_mappings = [
        mapping
        for mapping in mappings
        if (
            mapping.candidate_id not in selected_by_candidate
            or mapping.frame_id in selected_by_candidate[mapping.candidate_id]
        )
        and mapping.frame_id in selected_ids
    ]
    status = (
        ocr.status
        if any(candidate.gap_kind == "name" for candidate in candidates)
        else ("not_requested")
    )
    return TargetedFrameSelection(
        frames=selected_frames,
        mappings=selected_mappings,
        record=TargetedOcrRecord(
            status=status,
            text_by_frame={
                frame_id: text for frame_id, text in ocr.text_by_frame.items() if text.strip()
            },
            selected_frame_ids_by_candidate=selected_by_candidate,
            fallback_candidate_ids=fallback_ids,
            failure_reason=ocr.failure_reason,
        ),
    )


def _encoded_powershell(script: str, inputs: list[dict[str, str]]) -> str:
    payload = base64.b64encode(json.dumps(inputs, ensure_ascii=True).encode("utf-8")).decode(
        "ascii"
    )
    wrapper = (
        "$inputs = [Text.Encoding]::UTF8.GetString("
        f"[Convert]::FromBase64String('{payload}')) | ConvertFrom-Json\n{script}"
    )
    return base64.b64encode(wrapper.encode("utf-16le")).decode("ascii")
