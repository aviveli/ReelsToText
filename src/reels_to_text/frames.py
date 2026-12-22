"""Audio-independent sampling of actual decoded video frames."""

import math
import time
from bisect import bisect_left, bisect_right
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from reels_to_text.media import (
    MediaStageError,
    MediaTools,
    ProbedVideo,
    decoded_video_timestamps,
)
from reels_to_text.models import (
    TARGETED_CAPTURE_LIMIT,
    TARGETED_CUE_LIMIT,
    TARGETED_LABEL_SCAN_LIMIT,
    TARGETED_SAMPLES_PER_NAME,
    TARGETED_WINDOW_CAPTURE_LIMIT,
    Contract,
    FrameEvidence,
    Text,
    Timestamp,
)

LABEL_SCAN_CUE_ID = "label-scan"


class FrameSamplingSettings(Contract):
    interval_seconds: float = Field(default=5.0, gt=0, allow_inf_nan=False)
    max_frames: int = Field(default=40, ge=2, le=40)
    max_edge: int = Field(default=1280, ge=2)


class TargetedFrameSettings(Contract):
    lead_seconds: float = Field(default=1.0, ge=0, le=1, allow_inf_nan=False)
    lag_seconds: float = Field(default=1.0, ge=0, le=1, allow_inf_nan=False)
    max_window_seconds: float = Field(default=5.0, gt=0, le=5, allow_inf_nan=False)
    name_window_seconds: float = Field(default=8.0, gt=0, le=8, allow_inf_nan=False)
    max_cues: int = Field(default=TARGETED_CUE_LIMIT, ge=1, le=TARGETED_CUE_LIMIT)
    max_frames: int = Field(
        default=TARGETED_WINDOW_CAPTURE_LIMIT,
        ge=1,
        le=TARGETED_WINDOW_CAPTURE_LIMIT,
    )
    label_scan_interval_seconds: float = Field(default=1.0, ge=0.25, le=2, allow_inf_nan=False)
    max_edge: int = Field(default=1280, ge=2, le=1280)
    deadline_seconds: float = Field(default=90.0, gt=0, le=120, allow_inf_nan=False)


class TargetedFrameCue(Contract):
    evidence_id: Text
    candidate_id: Text | None = None
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(ge=0, allow_inf_nan=False)
    interior_samples: list[Timestamp] = Field(
        default_factory=list, max_length=TARGETED_SAMPLES_PER_NAME - 2
    )
    name_lookup: bool = False

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.end_seconds < self.start_seconds:
            raise ValueError("Targeted frame cue ends before it starts.")
        if any(
            not self.start_seconds <= sample <= self.end_seconds for sample in self.interior_samples
        ):
            raise ValueError("Targeted interior samples must remain inside their cue.")
        return self


class TargetedFrameMapping(Contract):
    frame_id: Text
    cue_id: Text
    candidate_id: Text | None = None
    requested_timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    actual_timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    window_start_seconds: float = Field(ge=0, allow_inf_nan=False)
    window_end_seconds: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if not (
            self.window_start_seconds <= self.requested_timestamp_seconds <= self.window_end_seconds
        ) or not (
            self.window_start_seconds <= self.actual_timestamp_seconds <= self.window_end_seconds
        ):
            raise ValueError("Targeted request and decoded frame must remain inside its window.")
        return self


class TargetedFrameCollection(Contract):
    evidence: list[FrameEvidence] = Field(max_length=TARGETED_CAPTURE_LIMIT)
    mappings: list[TargetedFrameMapping] = Field(max_length=TARGETED_CAPTURE_LIMIT)

    @model_validator(mode="after")
    def check_mapping(self) -> Self:
        frames = {frame.id: frame for frame in self.evidence}
        mapped = {item.frame_id for item in self.mappings}
        if (
            len(frames) != len(self.evidence)
            or mapped != frames.keys()
            or any(
                item.frame_id not in frames
                or item.actual_timestamp_seconds != frames[item.frame_id].timestamp_seconds
                for item in self.mappings
            )
        ):
            raise ValueError("Targeted mappings must reference their actual decoded frames.")
        return self


def _timestamps(video: ProbedVideo, tools: MediaTools) -> list[float]:
    timestamps = decoded_video_timestamps(video, tools, stage="frames")
    origin = timestamps[0]
    return [value - origin for value in timestamps]


def _select_indices(timestamps: list[float], settings: FrameSamplingSettings) -> list[int]:
    end = timestamps[-1]
    if end == 0:
        return [0]
    if end / settings.interval_seconds > settings.max_frames - 1:
        targets = [end * i / (settings.max_frames - 1) for i in range(settings.max_frames)]
    else:
        targets = [
            i * settings.interval_seconds for i in range(math.ceil(end / settings.interval_seconds))
        ] + [end]
    # Select real frames at/after each target, never synthesized fps-filter frames.
    return sorted(
        {*(bisect_left(timestamps, target) for target in targets[:-1]), len(timestamps) - 1}
    )


def sample_frames(
    video: ProbedVideo,
    output_directory: str | Path,
    *,
    tools: MediaTools | None = None,
    settings: FrameSamplingSettings | None = None,
) -> list[FrameEvidence]:
    """Write a new frames subdirectory and return bundle-relative evidence references."""
    tools = tools if tools is not None else MediaTools()
    settings = settings if settings is not None else FrameSamplingSettings()
    timestamps = _timestamps(video, tools)
    indices = _select_indices(timestamps, settings)
    try:
        directory = Path(output_directory).resolve() / "frames"
        directory.parent.mkdir(parents=True, exist_ok=True)
        directory.mkdir()
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "frames",
            f"Cannot create a new frames directory (existing content is preserved): {error}",
        ) from error

    selection = "+".join(f"eq(n\\,{index})" for index in indices)
    scale = (
        f"scale=w='min(iw,{settings.max_edge})':h='min(ih,{settings.max_edge})':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    try:
        tools.run(
            "ffmpeg",
            [
                "-nostdin",
                "-n",
                "-v",
                "error",
                "-xerror",
                "-abort_on",
                "empty_output",
                "-err_detect",
                "explode",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video.path),
                "-map",
                f"0:{video.video_stream_index}",
                "-vf",
                f"select='{selection}',{scale}",
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(len(indices)),
                "-q:v",
                "2",
                "-start_number",
                "1",
                str(directory / "frame-%03d.jpg"),
            ],
            stage="frames",
        )
    except MediaStageError as error:
        raise MediaStageError(
            "frames", f"Extraction failed; partial frames may remain at {directory}. {error}"
        ) from error

    evidence = [
        FrameEvidence(
            id=f"frame-{number:03d}",
            kind="frame",
            timestamp_seconds=timestamps[index],
            path=str(Path("frames") / f"frame-{number:03d}.jpg"),
        )
        for number, index in enumerate(indices, start=1)
    ]
    try:
        expected = {directory / Path(item.path).name for item in evidence}
        if set(directory.iterdir()) != expected or any(
            path.stat().st_size == 0 for path in expected
        ):
            raise MediaStageError(
                "frames", f"Extracted images do not match selected frames; inspect {directory}."
            )
    except OSError as error:
        raise MediaStageError(
            "frames", f"Cannot inspect extracted images at {directory}."
        ) from error
    return evidence


def _nearest_index(timestamps: list[float], target: float, start: float, end: float) -> int | None:
    first = bisect_left(timestamps, start)
    after_last = bisect_right(timestamps, end)
    if first >= after_last:
        return None
    candidates = {first, after_last - 1}
    position = bisect_left(timestamps, target, first, after_last)
    if position < after_last:
        candidates.add(position)
    if position > first:
        candidates.add(position - 1)
    return min(candidates, key=lambda index: (abs(timestamps[index] - target), index))


def capture_targeted_frames(
    video: ProbedVideo,
    output_directory: str | Path,
    cues: list[TargetedFrameCue],
    *,
    tools: MediaTools | None = None,
    settings: TargetedFrameSettings | None = None,
) -> TargetedFrameCollection:
    """Capture only decoded frames near supplied timed cues; never sample the full timeline."""
    settings = settings if settings is not None else TargetedFrameSettings()
    if not cues:
        return TargetedFrameCollection(evidence=[], mappings=[])
    if len(cues) > settings.max_cues:
        raise MediaStageError("frames", "Targeted cue count exceeds the configured limit.")
    if len({cue.candidate_id or cue.evidence_id for cue in cues}) != len(cues):
        raise MediaStageError("frames", "Targeted cues must have distinct candidate identifiers.")
    if any(cue.end_seconds > video.duration_seconds for cue in cues):
        raise MediaStageError("frames", "Targeted cue lies outside the video timeline.")

    windows = []
    for cue in cues:
        lead, lag = settings.lead_seconds, settings.lag_seconds
        limit = settings.name_window_seconds if cue.name_lookup else settings.max_window_seconds
        if cue.name_lookup and lead + lag > 0:
            slack = max(0.0, limit - (cue.end_seconds - cue.start_seconds))
            scale = min(1.0, slack / (lead + lag))
            lead *= scale
            lag *= scale
        start = max(0.0, cue.start_seconds - lead)
        end = min(video.duration_seconds, cue.end_seconds + lag)
        span = end - start
        if span > limit and not math.isclose(span, limit):
            raise MediaStageError("frames", "Targeted frame window exceeds its configured limit.")
        windows.append((cue, start, end))

    tools = tools if tools is not None else MediaTools()
    deadline = time.monotonic() + settings.deadline_seconds

    def bounded_tools() -> MediaTools:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MediaStageError("frames", "Targeted capture exceeded its deadline.")
        return MediaTools(
            ffmpeg=tools.ffmpeg,
            ffprobe=tools.ffprobe,
            timeout_seconds=min(tools.timeout_seconds, remaining),
        )

    timestamps = _timestamps(video, bounded_tools())
    requests: list[tuple[str, str | None, float, float, float]] = []
    selected: dict[int, None] = {}
    for cue, start, end in windows:
        targets = {cue.start_seconds, cue.end_seconds, *cue.interior_samples}
        for target in sorted(targets):
            index = _nearest_index(timestamps, target, start, end)
            if index is None:
                raise MediaStageError("frames", "No decoded frame exists inside a targeted window.")
            requests.append((cue.evidence_id, cue.candidate_id, target, start, end))
            selected[index] = None
    if len(selected) > settings.max_frames:
        raise MediaStageError("frames", "Targeted frames exceed the configured frame limit.")

    indices = sorted(selected)
    evidence = _write_selected_frames(
        video,
        timestamps,
        indices,
        output_directory,
        directory_name="targeted-frames",
        id_prefix="targeted-frame",
        max_edge=settings.max_edge,
        tools=bounded_tools(),
    )
    frame_ids = {index: item.id for index, item in zip(indices, evidence, strict=True)}
    mappings = [
        TargetedFrameMapping(
            frame_id=frame_ids[index],
            cue_id=cue_id,
            candidate_id=candidate_id,
            requested_timestamp_seconds=requested,
            actual_timestamp_seconds=timestamps[index],
            window_start_seconds=start,
            window_end_seconds=end,
        )
        for cue_id, candidate_id, requested, start, end in requests
        for index in [_nearest_index(timestamps, requested, start, end)]
        if index is not None
    ]
    return TargetedFrameCollection(evidence=evidence, mappings=mappings)


def capture_label_scan(
    video: ProbedVideo,
    output_directory: str | Path,
    *,
    tools: MediaTools | None = None,
    settings: TargetedFrameSettings | None = None,
) -> TargetedFrameCollection:
    """Capture a bounded timeline for local OCR label detection only."""
    settings = settings if settings is not None else TargetedFrameSettings()
    tools = tools if tools is not None else MediaTools()
    deadline = time.monotonic() + settings.deadline_seconds

    def bounded_tools() -> MediaTools:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MediaStageError("frames", "Label scan exceeded its deadline.")
        return MediaTools(
            ffmpeg=tools.ffmpeg,
            ffprobe=tools.ffprobe,
            timeout_seconds=min(tools.timeout_seconds, remaining),
        )

    timestamps = _timestamps(video, bounded_tools())
    end = timestamps[-1]
    count = min(
        TARGETED_LABEL_SCAN_LIMIT,
        max(1, math.floor(end / settings.label_scan_interval_seconds) + 1),
    )
    step = end / (count - 1) if count > 1 else 0.0
    indices = sorted(
        {
            index
            for number in range(count)
            for index in [_nearest_index(timestamps, number * step, 0.0, end)]
            if index is not None
        }
    )
    evidence = _write_selected_frames(
        video,
        timestamps,
        indices,
        output_directory,
        directory_name="label-scan-frames",
        id_prefix="label-scan-frame",
        max_edge=settings.max_edge,
        tools=bounded_tools(),
    )
    mappings = [
        TargetedFrameMapping(
            frame_id=item.id,
            cue_id=LABEL_SCAN_CUE_ID,
            requested_timestamp_seconds=item.timestamp_seconds,
            actual_timestamp_seconds=item.timestamp_seconds,
            window_start_seconds=0.0,
            window_end_seconds=end,
        )
        for item in evidence
    ]
    return TargetedFrameCollection(evidence=evidence, mappings=mappings)


def _write_selected_frames(
    video: ProbedVideo,
    timestamps: list[float],
    indices: list[int],
    output_directory: str | Path,
    *,
    directory_name: str,
    id_prefix: str,
    max_edge: int,
    tools: MediaTools,
) -> list[FrameEvidence]:
    selection = "+".join(f"eq(n\\,{index})" for index in indices)
    scale = (
        f"scale=w='min(iw,{max_edge})':h='min(ih,{max_edge})':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    try:
        directory = Path(output_directory).resolve() / directory_name
        directory.parent.mkdir(parents=True, exist_ok=True)
        directory.mkdir()
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "frames", f"Cannot create a new {directory_name} directory."
        ) from error
    try:
        tools.run(
            "ffmpeg",
            [
                "-nostdin",
                "-n",
                "-v",
                "error",
                "-xerror",
                "-abort_on",
                "empty_output",
                "-err_detect",
                "explode",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(video.path),
                "-map",
                f"0:{video.video_stream_index}",
                "-vf",
                f"select='{selection}',{scale}",
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(len(indices)),
                "-q:v",
                "2",
                "-start_number",
                "1",
                str(directory / "frame-%03d.jpg"),
            ],
            stage="frames",
        )
    except MediaStageError as error:
        raise MediaStageError(
            "frames",
            f"Extraction failed; partial frames may remain at {directory}. {error}",
        ) from error

    evidence = [
        FrameEvidence(
            id=f"{id_prefix}-{number:03d}",
            kind="frame",
            timestamp_seconds=timestamps[index],
            path=str(Path(directory_name) / f"frame-{number:03d}.jpg"),
        )
        for number, index in enumerate(indices, start=1)
    ]
    try:
        expected = {directory / Path(item.path).name for item in evidence}
        if set(directory.iterdir()) != expected or any(
            path.stat().st_size == 0 for path in expected
        ):
            raise MediaStageError(
                "frames", f"Extracted images do not match selected frames; inspect {directory}."
            )
    except OSError as error:
        raise MediaStageError(
            "frames", f"Cannot inspect extracted images at {directory}."
        ) from error
    return evidence
