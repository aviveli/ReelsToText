"""Audio-independent sampling of actual decoded video frames."""

import math
from bisect import bisect_left
from pathlib import Path

from pydantic import Field

from reels_to_text.media import (
    MediaStageError,
    MediaTools,
    ProbedVideo,
    decoded_video_timestamps,
)
from reels_to_text.models import Contract, FrameEvidence


class FrameSamplingSettings(Contract):
    interval_seconds: float = Field(default=5.0, gt=0, allow_inf_nan=False)
    max_frames: int = Field(default=40, ge=2, le=40)
    max_edge: int = Field(default=1280, ge=2)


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
