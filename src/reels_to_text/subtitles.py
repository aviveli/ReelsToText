"""Embedded text tracks and explicitly supplied UTF-8 SRT/WebVTT cues."""

import hashlib
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from reels_to_text.media import (
    MediaStageError,
    MediaTools,
    ProbedVideo,
    decoded_video_timestamps,
)
from reels_to_text.models import Contract, SourceIdentity, TextEvidence

SUPPORTED_TEXT_CODECS = frozenset({"subrip", "srt", "webvtt", "mov_text", "ass", "ssa", "text"})
_SRT_TIME = r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}"
_VTT_TIME = r"(?:\d{2,}:)?[0-5]\d:[0-5]\d\.\d{3}"


class SubtitleTrackResult(Contract):
    status: Literal["absent", "unsupported", "empty", "unusable", "collected"]
    evidence: list[TextEvidence] = Field(default_factory=list)
    stream_index: int | None = None
    codec: str | None = None
    source: SourceIdentity | None = None
    failure_reason: str | None = None
    timestamp_origin_seconds: float = Field(default=0.0, allow_inf_nan=False)
    unsupported_stream_indices: list[int] = Field(default_factory=list)


class SubtitleCollection(Contract):
    embedded: SubtitleTrackResult
    supplied: SubtitleTrackResult


class _Packet(BaseModel):
    model_config = ConfigDict(strict=True)
    pts_time: str


class _Packets(BaseModel):
    packets: list[_Packet]


def _check_packet_starts(video: ProbedVideo, index: int, origin: float, tools: MediaTools) -> None:
    raw = tools.run(
        "ffprobe",
        [
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-select_streams",
            str(index),
            "-show_packets",
            "-show_entries",
            "packet=pts_time",
            "-of",
            "json",
            str(video.path),
        ],
        stage="subtitles",
    )
    try:
        packets = _Packets.model_validate_json(raw)
        starts = [float(packet.pts_time) for packet in packets.packets]
    except (ValueError, ValidationError) as error:
        raise MediaStageError("subtitles", "Cannot read embedded subtitle timestamps.") from error
    # SRT cannot represent negative times: reject pre-video cues before its muxer can clip them.
    if any(not math.isfinite(start) or round(start - origin, 3) < 0 for start in starts):
        raise MediaStageError(
            "subtitles", "Embedded subtitle cue starts outside the video timeline."
        )


def _seconds(value: str) -> float:
    parts = value.replace(",", ".").split(":")
    if len(parts) == 2:
        parts.insert(0, "0")
    hours, minutes, seconds = parts
    result = float(hours) * 3600 + int(minutes) * 60 + float(seconds)
    if not math.isfinite(result):
        raise MediaStageError("subtitles", "Subtitle timestamp must be finite.")
    return result


def _parse_cues(text: str, *, webvtt: bool) -> list[tuple[float, float, str]]:
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise MediaStageError("subtitles", "Supplied subtitle text is empty.")
    blocks = re.split(r"\n(?:[ \t]*\n)+", text)
    if webvtt:
        header = blocks.pop(0).splitlines()
        if not re.fullmatch(r"WEBVTT(?:[ \t].*)?", header[0]) or "-->" in header[0]:
            raise MediaStageError("subtitles", "WebVTT must start with a WEBVTT header.")
        if any("X-TIMESTAMP-MAP" in line for line in header):
            raise MediaStageError("subtitles", "WebVTT X-TIMESTAMP-MAP is not supported.")
        if any("-->" in line for line in header[1:]):
            raise MediaStageError("subtitles", "WebVTT header and cues need a blank separator.")
    timestamp = _VTT_TIME if webvtt else _SRT_TIME
    timing = re.compile(rf"({timestamp})[ \t]+-->[ \t]+({timestamp})([ \t]+.*)?")
    cues = []
    for number, block in enumerate(blocks, start=1):
        lines = block.splitlines()
        if webvtt and re.fullmatch(r"NOTE(?:[ \t].*)?", lines[0]):
            continue
        if webvtt and lines[0] in ("STYLE", "REGION"):
            if cues:
                raise MediaStageError("subtitles", "WebVTT STYLE/REGION must precede cues.")
            continue
        if webvtt:
            if "-->" not in lines[0]:
                lines = lines[1:]
        else:
            if not re.fullmatch(r"\d+", lines[0]):
                raise MediaStageError("subtitles", f"Invalid SRT cue number in block {number}.")
            lines = lines[1:]
        match = timing.fullmatch(lines[0]) if lines else None
        if match is None or len(lines) < 2 or not "\n".join(lines[1:]).strip():
            raise MediaStageError("subtitles", f"Invalid subtitle cue in block {number}.")
        if any(timing.fullmatch(line) for line in lines[1:]):
            raise MediaStageError("subtitles", "Subtitle cues require a blank separator.")
        tail = (match[3] or "").strip()
        if tail:
            if webvtt:
                settings = tail.split()
                if any(
                    not re.fullmatch(r"(?:vertical|line|position|size|align|region):\S+", item)
                    for item in settings
                ):
                    raise MediaStageError("subtitles", f"Unsupported WebVTT cue settings: {tail}")
            elif not re.fullmatch(r"X1:\d+ X2:\d+ Y1:\d+ Y2:\d+", tail):
                raise MediaStageError("subtitles", f"Unsupported SRT cue settings: {tail}")
        start, end = _seconds(match[1]), _seconds(match[2])
        if end < start:
            raise MediaStageError("subtitles", f"Subtitle cue {number} ends before it starts.")
        cues.append((start, end, "\n".join(lines[1:])))
    return cues


def _evidence(
    cues: list[tuple[float, float, str]],
    video: ProbedVideo,
    *,
    kind: Literal["embedded_subtitle", "supplied_subtitle"],
) -> list[TextEvidence]:
    result = []
    prefix = "embedded-subtitle" if kind == "embedded_subtitle" else "supplied-subtitle"
    for number, (start, end, text) in enumerate(cues, start=1):
        # FFmpeg's SRT bridge carries millisecond precision, including for nonzero origins.
        start, end = round(start, 3), round(end, 3)
        if start < 0 or end > video.duration_seconds:
            raise MediaStageError(
                "subtitles",
                f"{kind} cue {number} lies outside the video timeline; not dropped or truncated.",
            )
        result.append(
            TextEvidence(
                id=f"{prefix}-{number:03d}",
                kind=kind,
                start_seconds=max(0.0, start),
                end_seconds=max(0.0, end),
                text=text,
            )
        )
    return result


def _embedded(video: ProbedVideo, tools: MediaTools) -> SubtitleTrackResult:
    tracks = [stream for stream in video.streams if stream.codec_type == "subtitle"]
    unsupported = [track.index for track in tracks if track.codec_name not in SUPPORTED_TEXT_CODECS]
    track = next((track for track in tracks if track.codec_name in SUPPORTED_TEXT_CODECS), None)
    if track is None:
        return SubtitleTrackResult(
            status="unsupported" if tracks else "absent",
            unsupported_stream_indices=unsupported,
        )
    origin = decoded_video_timestamps(video, tools, stage="subtitles")[0]
    _check_packet_starts(video, track.index, origin, tools)
    raw = tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-copyts",
            "-itsoffset",
            str(-origin),
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(video.path),
            "-map",
            f"0:{track.index}",
            "-c:s",
            "srt",
            "-f",
            "srt",
            "pipe:1",
        ],
        stage="subtitles",
    )
    cues = _parse_cues(raw, webvtt=False) if raw.strip() else []
    evidence = _evidence(cues, video, kind="embedded_subtitle")
    return SubtitleTrackResult(
        status="collected" if evidence else "empty",
        evidence=evidence,
        stream_index=track.index,
        codec=track.codec_name,
        timestamp_origin_seconds=origin,
        unsupported_stream_indices=unsupported,
    )


def collect_supplied_subtitles(
    video: ProbedVideo, source: str | Path | None
) -> SubtitleTrackResult:
    if source is None:
        return SubtitleTrackResult(status="absent")
    try:
        path = Path(source).resolve(strict=True)
        extension = path.suffix.lower()
        if extension not in (".srt", ".vtt", ".webvtt"):
            raise MediaStageError("subtitles", "Supplied subtitle format must be SRT or WebVTT.")
        if not path.is_file():
            raise MediaStageError("subtitles", f"Supplied subtitle is not a regular file: {path}")
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except (OSError, ValueError, UnicodeError) as error:
        raise MediaStageError(
            "subtitles", f"Cannot read supplied UTF-8 subtitles: {error}"
        ) from error
    cues = _parse_cues(text, webvtt=extension != ".srt")
    evidence = _evidence(cues, video, kind="supplied_subtitle")
    return SubtitleTrackResult(
        status="collected" if evidence else "empty",
        evidence=evidence,
        codec="webvtt" if extension != ".srt" else "subrip",
        source=SourceIdentity(path=str(path), sha256=hashlib.sha256(raw).hexdigest()),
    )


def collect_subtitles(
    video: ProbedVideo,
    *,
    supplied_path: str | Path | None = None,
    tools: MediaTools | None = None,
) -> SubtitleCollection:
    """Keep first-supported embedded and supplied tracks separate; never infer burned-in cues."""
    supplied = collect_supplied_subtitles(video, supplied_path)
    try:
        embedded = _embedded(video, tools if tools is not None else MediaTools())
    except MediaStageError as error:
        embedded = SubtitleTrackResult(
            status="unusable",
            failure_reason=error.message,
        )
    return SubtitleCollection(embedded=embedded, supplied=supplied)
