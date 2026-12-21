import base64
import json
import re
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.frames import TargetedFrameMapping
from reels_to_text.interpretation import TargetedVisualGap
from reels_to_text.models import FrameEvidence
from reels_to_text.ocr import LocalOcrResult, recognize_frame_text, select_named_frames


def _frame(root: Path, identifier: str, second: float) -> FrameEvidence:
    path = root / f"{identifier}.jpg"
    path.write_bytes(b"synthetic frame")
    return FrameEvidence(id=identifier, kind="frame", timestamp_seconds=second, path=path.name)


def _candidate(identifier: str, index: int, kind: str = "name") -> TargetedVisualGap:
    return TargetedVisualGap(
        candidate_id=identifier,
        question="What name is shown for this cafe?",
        subject_hint="cafe",
        recommendation_index=index,
        missing_detail_label_he="name",
        cue_refs=[{"evidence_id": "speech-1", "timestamp_seconds": float(index)}],
        gap_kind=kind,
    )


def _mapping(frame: FrameEvidence, candidate: str) -> TargetedFrameMapping:
    return TargetedFrameMapping(
        frame_id=frame.id,
        cue_id="speech-1",
        candidate_id=candidate,
        requested_timestamp_seconds=frame.timestamp_seconds,
        actual_timestamp_seconds=frame.timestamp_seconds,
        window_start_seconds=max(0, frame.timestamp_seconds - 1),
        window_end_seconds=frame.timestamp_seconds + 1,
    )


def test_windows_ocr_runs_locally_and_validates_frame_ids(tmp_path, monkeypatch):
    frame = _frame(tmp_path, "frame-001", 2)
    monkeypatch.setattr("reels_to_text.ocr.sys.platform", "win32")
    runner = Mock(
        return_value=subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({"frame_id": frame.id, "text": "After the rain coffee"}),
            stderr="",
        )
    )
    monkeypatch.setattr("reels_to_text.ocr.subprocess.run", runner)

    result = recognize_frame_text([frame], tmp_path)

    assert result.status == "completed"
    assert result.text_by_frame == {frame.id: "After the rain coffee"}
    args = runner.call_args.args[0]
    assert args[:5] == [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
    ]
    assert runner.call_args.kwargs["timeout"] == 45
    script = base64.b64decode(args[-1]).decode("utf-16le")
    payload = re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)", script)
    assert payload is not None
    inputs = json.loads(base64.b64decode(payload.group(1)))
    assert inputs == [{"frame_id": frame.id, "path": str((tmp_path / frame.path).resolve())}]


def test_local_ocr_unavailable_is_explicit_and_never_invoked_off_windows(tmp_path, monkeypatch):
    frame = _frame(tmp_path, "frame-001", 2)
    runner = Mock()
    monkeypatch.setattr("reels_to_text.ocr.sys.platform", "linux")
    monkeypatch.setattr("reels_to_text.ocr.subprocess.run", runner)

    result = recognize_frame_text([frame], tmp_path)

    assert result.status == "unavailable"
    assert result.failure_reason
    runner.assert_not_called()


@pytest.mark.parametrize(
    "result",
    [
        LocalOcrResult(status="unavailable", failure_reason="No OCR language."),
        LocalOcrResult(status="failed", failure_reason="OCR timed out."),
        LocalOcrResult(status="completed"),
    ],
)
def test_ocr_without_readable_text_keeps_all_name_frames(tmp_path, result):
    frames = [_frame(tmp_path, f"frame-{index}", index) for index in range(3)]
    candidate = _candidate("cafe-1", 1)

    selected = select_named_frames(
        frames,
        [_mapping(frame, candidate.candidate_id) for frame in frames],
        [candidate],
        result,
    )

    assert selected.frames == frames
    assert selected.record.fallback_candidate_ids == [candidate.candidate_id]
    assert selected.record.failure_reason == result.failure_reason


def test_ocr_sends_one_best_text_frame_but_falls_back_per_unreadable_cafe(tmp_path):
    frames = [_frame(tmp_path, f"frame-{index}", index) for index in range(5)]
    readable = _candidate("readable", 1)
    fallback = _candidate("fallback", 2)
    details = _candidate("detail", 3, kind="detail")
    mappings = [
        *[_mapping(frame, readable.candidate_id) for frame in frames[:3]],
        _mapping(frames[3], fallback.candidate_id),
        _mapping(frames[4], details.candidate_id),
    ]

    selected = select_named_frames(
        frames,
        mappings,
        [readable, fallback, details],
        LocalOcrResult(
            status="completed",
            text_by_frame={
                frames[0].id: "Cafe",
                frames[2].id: "After the rain coffee",
            },
        ),
    )

    assert selected.frames == [frames[2], frames[3], frames[4]]
    assert selected.record.selected_frame_ids_by_candidate == {
        "readable": [frames[2].id],
        "fallback": [frames[3].id],
        "detail": [frames[4].id],
    }
    assert selected.record.fallback_candidate_ids == ["fallback"]
    assert [mapping.candidate_id for mapping in selected.mappings] == [
        "readable",
        "fallback",
        "detail",
    ]
    assert selected.record.text_by_frame == {
        frames[0].id: "Cafe",
        frames[2].id: "After the rain coffee",
    }


def test_ocr_candidate_frame_filtering_does_not_share_another_cafes_frame(tmp_path):
    first, second = [_frame(tmp_path, f"frame-{index}", index) for index in range(2)]
    first_candidate = _candidate("first", 1)
    second_candidate = _candidate("second", 2)

    selected = select_named_frames(
        [first, second],
        [
            _mapping(first, first_candidate.candidate_id),
            _mapping(second, second_candidate.candidate_id),
        ],
        [first_candidate, second_candidate],
        LocalOcrResult(status="completed", text_by_frame={first.id: "Readable cafe"}),
    )

    assert selected.frames == [first, second]
    assert selected.record.selected_frame_ids_by_candidate == {
        "first": [first.id],
        "second": [second.id],
    }


def test_ocr_rejects_frame_paths_outside_the_run(tmp_path):
    root = tmp_path / "run"
    root.mkdir()
    elsewhere = _frame(tmp_path, "outside", 0)

    with pytest.raises(ValueError, match="outside"):
        recognize_frame_text([elsewhere], root)
