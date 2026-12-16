"""Strict import of the supported Zakira scene-window interchange format."""

import json
import math
import warnings
from bisect import bisect_left
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from reels_to_text.models import FrameEvidence
from reels_to_text.zakira import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_JSON_BYTES,
    FrameMapping,
    ZakiraSettings,
    contained_file,
)


class _External(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Request(_External):
    mode: Literal["range"]
    timestamps: None = None
    rangeStart: str
    rangeEnd: str
    rangeCount: int
    rangeStrategy: Literal["scene"]
    maxLongEdgePixels: int
    jpegQuality: int
    computePerceptualHash: Literal[False]


class _Frame(_External):
    id: str = Field(pattern=r"^scene-[0-9]{4}$")
    path: str
    timestampSeconds: float = Field(allow_inf_nan=False)
    timestampLabel: str
    perceptualHash: str | None = None
    sharpnessScore: float | None = None
    requestedTimestampSeconds: float | None = None
    originalPath: str | None = None
    crop: dict | None = None


class _Warning(_External):
    code: str
    message: str
    source: str | None = None
    severity: str = "warning"


class _Capture(_External):
    schemaVersion: Literal["0.1"]
    kind: Literal["frame-capture"]
    source: str
    runId: Literal["scenes"]
    createdAt: str
    request: _Request
    frames: list[_Frame] = Field(max_length=41)
    warnings: list[_Warning] = Field(max_length=32)


def _label(seconds: float) -> str:
    value = int(seconds)
    hours, remainder = divmod(value, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def validate_image(root: Path, relative: str) -> None:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as error:
        raise ValueError("Frame validation requires the existing Pillow/copilot extra.") from error
    path = contained_file(root, relative, limit=MAX_IMAGE_BYTES)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if image.format != "JPEG" or not 0 < image.width * image.height <= MAX_IMAGE_PIXELS:
                    raise ValueError("Frame is not a bounded JPEG image.")
                image.verify()
            with Image.open(path) as image:
                image.load()
    except (
        OSError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ValueError("Unreadable or oversized frame image.") from error


def _unique_pairs(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON fields are not supported.")
        result[key] = value
    return result


def import_scene_frames(
    workspace: Path,
    staged: Path,
    staged_times: list[float],
    relative_times: list[float],
    stream_origin: float,
    duration: float,
    settings: ZakiraSettings,
    *,
    range_end: float | None = None,
) -> tuple[list[FrameEvidence], list[FrameMapping], list[str]]:
    try:
        artifact = contained_file(workspace, "runs/scenes/frame-capture.json", limit=MAX_JSON_BYTES)
        capture = _Capture.model_validate(
            json.loads(artifact.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        )
    except (ValidationError, json.JSONDecodeError) as error:
        raise ValueError("Malformed or unsupported Zakira scene artifact.") from error
    request = capture.request
    if (
        capture.source != str(staged)
        or request.rangeStart != "00:00"
        or request.rangeEnd != _label(duration if range_end is None else range_end)
        or request.rangeCount != settings.max_frames + 1
        or request.maxLongEdgePixels != settings.max_edge
        or request.jpegQuality != settings.jpeg_quality
    ):
        raise ValueError(
            "Scene source or effective settings do not match the authorized operation."
        )
    if len(capture.frames) >= settings.max_frames + 1 or any(
        warning.code != "FRAME_CAPTURE_NO_FRAMES" or warning.severity == "error"
        for warning in capture.warnings
    ):
        raise ValueError("Scene operation reported a cap, partial result, or unsupported warning.")
    if bool(capture.frames) == any(
        warning.code == "FRAME_CAPTURE_NO_FRAMES" for warning in capture.warnings
    ):
        raise ValueError("Scene absence/result is inconsistent with its completion warnings.")
    evidence = []
    mappings = []
    seen_ids: set[str] = set()
    seen_indices: set[int] = set()
    seen_paths: set[str] = set()
    previous = -math.inf
    run = workspace.parent
    for frame in capture.frames:
        if (
            frame.id in seen_ids
            or frame.path.casefold() in seen_paths
            or frame.timestampSeconds < previous
            or frame.requestedTimestampSeconds is not None
            or frame.sharpnessScore is not None
            or frame.originalPath is not None
            or frame.crop is not None
        ):
            raise ValueError("Duplicate, unordered, or unexpected scene capture metadata.")
        expected = f"frames/range-{frame.id}.jpg"
        if frame.path != expected:
            raise ValueError("Scene image path does not match its external identity.")
        # FFmpeg's input clock subtracts format.start_time; the application's clock
        # subtracts its first decoded video PTS, which need not equal that format time.
        actual = frame.timestampSeconds + stream_origin
        index = bisect_left(staged_times, actual)
        candidates = [i for i in (index - 1, index) if 0 <= i < len(staged_times)]
        index = min(candidates, key=lambda i: abs(staged_times[i] - actual))
        # showinfo prints six significant decimal digits; never accept an arbitrary seek.
        if abs(staged_times[index] - actual) > 0.00051 or index in seen_indices:
            raise ValueError("Scene timestamp does not identify a unique decoded frame.")
        if (index and staged_times[index - 1] == staged_times[index]) or (
            index + 1 < len(staged_times) and staged_times[index + 1] == staged_times[index]
        ):
            raise ValueError("Scene timestamp is ambiguous between distinct decoded frames.")
        timestamp = relative_times[index]
        if not math.isfinite(timestamp) or not 0 <= timestamp <= duration:
            raise ValueError("Scene timestamp is outside the authorized decoded timeline.")
        relative = f"zakira/runs/scenes/{frame.path}"
        validate_image(run, relative)
        item = FrameEvidence(
            id=f"frame-{index + 1:06d}",
            kind="frame",
            timestamp_seconds=timestamp,
            path=relative,
        )
        evidence.append(item)
        mappings.append(
            FrameMapping(
                application_id=item.id,
                external_id=frame.id,
                role="scene",
                decoded_index=index,
                timestamp_seconds=timestamp,
                external_timestamp_seconds=frame.timestampSeconds,
                path=relative,
            )
        )
        seen_ids.add(frame.id)
        seen_paths.add(frame.path.casefold())
        seen_indices.add(index)
        previous = frame.timestampSeconds
    return evidence, mappings, [warning.code for warning in capture.warnings]
