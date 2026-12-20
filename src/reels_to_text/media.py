"""Bounded local media intake, independent of recognition and interpretation."""

import math
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_DURATION_SECONDS = 180
Stage = Literal[
    "input",
    "download",
    "probe",
    "decode",
    "frames",
    "audio",
    "transcription",
    "subtitles",
    "description",
    "storage",
]


class MediaStageError(RuntimeError):
    """A local media stage failed; no successful evidence is implied."""

    def __init__(self, stage: Stage, message: str) -> None:
        self.stage = stage
        self.message = message
        super().__init__(f"{stage}: {message}")


@dataclass(frozen=True)
class MediaTools:
    ffmpeg: str | Path = "ffmpeg"
    ffprobe: str | Path = "ffprobe"
    timeout_seconds: float = 120

    def __post_init__(self) -> None:
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("Media timeout must be finite and positive.")

    def run(
        self, tool: Literal["ffmpeg", "ffprobe"], arguments: Sequence[str], *, stage: Stage
    ) -> str:
        executable = str(self.ffmpeg if tool == "ffmpeg" else self.ffprobe)
        try:
            completed = subprocess.run(
                [executable, *arguments],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
                timeout=self.timeout_seconds,
                shell=False,
            )
        except subprocess.TimeoutExpired as error:
            raise MediaStageError(
                stage, f"{tool} exceeded the {self.timeout_seconds:g}-second timeout."
            ) from error
        except subprocess.CalledProcessError as error:
            diagnostic = error.stderr.strip()[-2000:] if error.stderr else "No diagnostic output."
            raise MediaStageError(
                stage, f"{tool} exited with code {error.returncode}: {diagnostic}"
            ) from error
        except OSError as error:
            raise MediaStageError(
                stage, f"Cannot execute {tool} ({executable}): {error}"
            ) from error
        return completed.stdout


class _Disposition(BaseModel):
    model_config = ConfigDict(strict=True)
    attached_pic: int = 0


class MediaStream(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)
    index: int = Field(ge=0)
    codec_type: str
    codec_name: str | None = None
    duration: str | None = None
    disposition: _Disposition = Field(default_factory=_Disposition)


class _Format(BaseModel):
    model_config = ConfigDict(strict=True)
    duration: str | None = None


class _ProbeOutput(BaseModel):
    model_config = ConfigDict(strict=True)
    streams: list[MediaStream]
    format: _Format


@dataclass(frozen=True)
class ProbedVideo:
    path: Path
    duration_seconds: float
    video_stream_index: int
    streams: tuple[MediaStream, ...]

    @property
    def has_audio(self) -> bool:
        return any(stream.codec_type == "audio" for stream in self.streams)


class _DecodedFrame(BaseModel):
    model_config = ConfigDict(strict=True)
    best_effort_timestamp_time: str


class _Timeline(BaseModel):
    frames: list[_DecodedFrame] = Field(min_length=1)


def decoded_video_timestamps(video: ProbedVideo, tools: MediaTools, *, stage: Stage) -> list[float]:
    """Keep speech, subtitles, and frames on the same first-decoded-video-frame clock."""
    raw = tools.run(
        "ffprobe",
        [
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-select_streams",
            str(video.video_stream_index),
            "-show_frames",
            "-show_entries",
            "frame=best_effort_timestamp_time",
            "-of",
            "json",
            str(video.path),
        ],
        stage=stage,
    )
    try:
        timeline = _Timeline.model_validate_json(raw)
        timestamps = [float(frame.best_effort_timestamp_time) for frame in timeline.frames]
    except (ValidationError, ValueError) as error:
        raise MediaStageError(stage, "Cannot read decoded frame timestamps.") from error
    if any(not math.isfinite(value) for value in timestamps) or any(
        later < earlier for earlier, later in pairwise(timestamps)
    ):
        raise MediaStageError(stage, "Decoded frame timestamps are nonfinite or unordered.")
    if timestamps[-1] - timestamps[0] > video.duration_seconds:
        raise MediaStageError(stage, "Decoded frame timeline exceeds the probed duration.")
    return timestamps


def _duration(value: str) -> float:
    try:
        duration = float(value)
    except ValueError as error:
        raise MediaStageError("probe", "Video duration is invalid.") from error
    if not math.isfinite(duration) or duration <= 0:
        raise MediaStageError("probe", "Video duration must be finite and positive.")
    if duration > MAX_DURATION_SECONDS:
        raise MediaStageError(
            "probe", f"Video duration {duration:g}s exceeds the 180-second limit; not truncated."
        )
    return duration


def probe_video(source: str | Path, *, tools: MediaTools | None = None) -> ProbedVideo:
    """Validate metadata and decode the accepted local input before any model work."""
    tools = tools if tools is not None else MediaTools()
    try:
        path = Path(source).resolve(strict=True)
        if not path.is_file():
            raise MediaStageError("input", f"Source is not a regular file: {path}")
        with path.open("rb") as stream:
            if not stream.read(1):
                raise MediaStageError("input", f"Source is empty: {path}")
    except (OSError, ValueError) as error:
        raise MediaStageError("input", f"Cannot read source {source}: {error}") from error

    raw = tools.run(
        "ffprobe",
        [
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-show_entries",
            "format=duration:stream=index,codec_type,codec_name,duration:"
            "stream_disposition=attached_pic",
            "-of",
            "json",
            str(path),
        ],
        stage="probe",
    )
    try:
        metadata = _ProbeOutput.model_validate_json(raw)
    except ValidationError as error:
        raise MediaStageError("probe", "ffprobe returned invalid media metadata.") from error
    video = next(
        (
            stream
            for stream in metadata.streams
            if stream.codec_type == "video" and not stream.disposition.attached_pic
        ),
        None,
    )
    if video is None or video.codec_name in (None, "unknown"):
        raise MediaStageError("probe", "Source has no decodable video stream.")
    durations = [
        _duration(value)
        for value in (metadata.format.duration, video.duration)
        if value is not None
    ]
    if not durations:
        raise MediaStageError("probe", "Video has no known positive duration.")
    duration = max(durations)

    # Header metadata alone can pass for media with corrupt or missing packet data.
    mappings = ["-map", f"0:{video.index}"]
    audio = next((stream for stream in metadata.streams if stream.codec_type == "audio"), None)
    if audio is not None:
        mappings.extend(["-map", f"0:{audio.index}"])
    tools.run(
        "ffmpeg",
        [
            "-nostdin",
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
            str(path),
            *mappings,
            "-f",
            "null",
            "-",
        ],
        stage="decode",
    )
    return ProbedVideo(path, duration, video.index, tuple(metadata.streams))
