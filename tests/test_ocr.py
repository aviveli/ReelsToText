import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from reels_to_text.frames import LABEL_SCAN_CUE_ID, TargetedFrameMapping
from reels_to_text.interpretation import TargetedVisualGap
from reels_to_text.models import FrameEvidence
from reels_to_text.ocr import (
    LocalOcrResult,
    match_scanned_name_frames,
    recognize_frame_text,
    select_named_frames,
)


def _frame(frame_id: str, timestamp: float) -> FrameEvidence:
    return FrameEvidence(
        id=frame_id,
        kind="frame",
        timestamp_seconds=timestamp,
        path=f"frames\\{frame_id}.jpg",
    )


def _name_candidate(candidate_id: str, index: int, timestamp: float) -> TargetedVisualGap:
    return TargetedVisualGap(
        candidate_id=candidate_id,
        question="What exact name is clearly shown for this recommendation?",
        subject_hint="the cafe",
        recommendation_index=index,
        missing_detail_label_he="\u05e9\u05dd \u05d4\u05de\u05e7\u05d5\u05dd",
        cue_refs=[{"evidence_id": f"speech-{index}", "timestamp_seconds": timestamp}],
        gap_kind="name",
    )


def test_recognize_frame_text_sends_local_paths_on_stdin(monkeypatch, tmp_path):
    frame_path = tmp_path / "frames" / "frame-001.jpg"
    frame_path.parent.mkdir()
    frame_path.write_bytes(b"synthetic image")
    frame = FrameEvidence(
        id="frame-001",
        kind="frame",
        timestamp_seconds=1.0,
        path=r"frames\frame-001.jpg",
    )
    calls = []

    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps([{"frame_id": frame.id, "text": "Cafe Kafe"}]),
            stderr="",
        )

    monkeypatch.setattr("reels_to_text.ocr.sys.platform", "win32")
    monkeypatch.setattr("reels_to_text.ocr.subprocess.run", run)
    result = recognize_frame_text([frame], tmp_path)
    assert result.status == "completed"
    assert result.text_by_frame == {frame.id: "Cafe Kafe"}
    arguments, kwargs = calls[0]
    assert arguments[0] == "powershell.exe"
    assert arguments[-2] == "-EncodedCommand"
    assert json.loads(kwargs["input"])[0]["path"] == str(frame_path.resolve())
    assert kwargs["timeout"] == 45
    assert "shell" not in kwargs


def test_recognize_frame_text_reports_unavailable_off_windows(monkeypatch):
    monkeypatch.setattr("reels_to_text.ocr.sys.platform", "linux")
    monkeypatch.setattr(
        "reels_to_text.ocr.subprocess.run",
        lambda *_args, **_kwargs: pytest.fail("No OCR process should start."),
    )
    result = recognize_frame_text([_frame("frame-001", 0)], Path.cwd())
    assert result.status == "unavailable"
    assert result.failure_reason


def test_recognize_frame_text_rejects_frames_outside_the_run(tmp_path):
    outside = tmp_path.parent / "frames" / "outside.jpg"
    outside.parent.mkdir()
    outside.write_bytes(b"image")
    frame = FrameEvidence(
        id="frame-001",
        kind="frame",
        timestamp_seconds=0,
        path=r"frames\outside.jpg",
    )
    with pytest.raises(ValueError, match="outside"):
        recognize_frame_text([frame], tmp_path)


def test_scan_matcher_groups_repeated_labels_and_aligns_candidates_in_order():
    frames = [
        _frame("rain-1", 1.0),
        _frame("rain-2", 2.0),
        _frame("noise", 4.0),
        _frame("bubble-1", 7.0),
        _frame("bubble-2", 8.0),
    ]
    ocr = LocalOcrResult(
        status="completed",
        text_by_frame={
            "rain-1": "After the rain coffee",
            "rain-2": "After the rain coffee",
            "noise": "Welcome",
            "bubble-1": "Bubble in the forest",
            "bubble-2": "Bubble in the forest",
        },
    )
    matches = match_scanned_name_frames(
        frames,
        [_name_candidate("name-1", 1, 2.0), _name_candidate("name-2", 2, 7.0)],
        ocr,
    )
    assert matches == {"name-1": frames[0], "name-2": frames[3]}


def test_frame_selection_prefers_matched_scan_and_keeps_cue_fallbacks():
    frames = [
        _frame("cue-1", 1.5),
        _frame("scan-1", 4.0),
        _frame("cue-2a", 6.0),
        _frame("cue-2b", 7.0),
    ]
    candidates = [_name_candidate("name-1", 1, 1.5), _name_candidate("name-2", 2, 6.5)]
    mappings = [
        TargetedFrameMapping(
            frame_id="cue-1",
            cue_id="speech-1",
            candidate_id="name-1",
            requested_timestamp_seconds=1.5,
            actual_timestamp_seconds=1.5,
            window_start_seconds=0.5,
            window_end_seconds=2.5,
        ),
        TargetedFrameMapping(
            frame_id="scan-1",
            cue_id=LABEL_SCAN_CUE_ID,
            candidate_id="name-1",
            requested_timestamp_seconds=4.0,
            actual_timestamp_seconds=4.0,
            window_start_seconds=0,
            window_end_seconds=10,
        ),
        *[
            TargetedFrameMapping(
                frame_id=frame.id,
                cue_id=f"speech-{index}",
                candidate_id="name-2",
                requested_timestamp_seconds=frame.timestamp_seconds,
                actual_timestamp_seconds=frame.timestamp_seconds,
                window_start_seconds=5,
                window_end_seconds=8,
            )
            for index, frame in enumerate(frames[2:], start=2)
        ],
    ]
    selection = select_named_frames(
        frames,
        mappings,
        candidates,
        LocalOcrResult(
            status="completed",
            text_by_frame={"scan-1": "Cafe Kafe", "cue-2a": "Park Cafe"},
        ),
    )
    assert [frame.id for frame in selection.frames] == ["cue-1", "scan-1", "cue-2a", "cue-2b"]
    assert selection.record.selected_frame_ids_by_candidate == {
        "name-1": ["scan-1", "cue-1"],
        "name-2": ["cue-2a", "cue-2b"],
    }
    assert selection.record.fallback_candidate_ids == ["name-2"]


def test_frame_budget_preserves_a_cue_window_for_every_name_alongside_ocr_hints():
    candidates = [_name_candidate(f"name-{i}", i, i * 10.0) for i in range(1, 9)]
    frames = []
    mappings = []
    for candidate in candidates:
        anchor = candidate.cue_refs[0].timestamp_seconds
        for offset in range(-4, 5):
            frame = _frame(f"{candidate.candidate_id}-cue-{offset}", anchor + offset)
            frames.append(frame)
            mappings.append(
                TargetedFrameMapping(
                    frame_id=frame.id,
                    cue_id="speech-1",
                    candidate_id=candidate.candidate_id,
                    requested_timestamp_seconds=frame.timestamp_seconds,
                    actual_timestamp_seconds=frame.timestamp_seconds,
                    window_start_seconds=anchor - 4,
                    window_end_seconds=anchor + 4,
                )
            )
    hint = _frame("scan-1", 7.0)
    frames.append(hint)
    mappings.append(
        TargetedFrameMapping(
            frame_id=hint.id,
            cue_id=LABEL_SCAN_CUE_ID,
            candidate_id="name-1",
            requested_timestamp_seconds=7.0,
            actual_timestamp_seconds=7.0,
            window_start_seconds=0.0,
            window_end_seconds=90.0,
        )
    )
    selection = select_named_frames(
        frames,
        mappings,
        candidates,
        LocalOcrResult(status="completed", text_by_frame={hint.id: "Cafe Kafe"}),
    )
    assert len(selection.frames) == 40
    by_candidate = selection.record.selected_frame_ids_by_candidate
    assert hint.id in by_candidate["name-1"]
    for candidate in candidates:
        assert f"{candidate.candidate_id}-cue-0" in by_candidate[candidate.candidate_id]
