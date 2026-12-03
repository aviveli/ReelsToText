"""Retained evidence storage and local-only collection/inspection."""

import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from reels_to_text.descriptions import collect_description
from reels_to_text.frames import FrameSamplingSettings, sample_frames
from reels_to_text.media import MediaStageError, MediaTools, Stage, probe_video
from reels_to_text.models import Contract, EvidenceBundle, FrameEvidence, SourceIdentity, Text
from reels_to_text.speech import TranscriptionSettings, transcribe_video
from reels_to_text.subtitles import collect_subtitles

Elapsed = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class SpeechMetadata(Contract):
    status: Literal["no_audio", "no_speech", "transcribed"]
    settings: TranscriptionSettings
    language: str | None = None
    engine_version: str | None = None
    elapsed_seconds: Elapsed
    temporary_audio_path: str | None = None


class SubtitleMetadata(Contract):
    status: Literal["absent", "unsupported", "empty", "collected"]
    stream_index: int | None = None
    codec: str | None = None
    source: SourceIdentity | None = None
    timestamp_origin_seconds: float = Field(default=0.0, allow_inf_nan=False)
    unsupported_stream_indices: list[int] = Field(default_factory=list)


class TemporaryMedia(Contract):
    kind: Literal["audio", "video"]
    path: Text


class CollectionMetadata(Contract):
    frame_settings: FrameSamplingSettings
    speech: SpeechMetadata
    embedded_subtitles: SubtitleMetadata
    supplied_subtitles: SubtitleMetadata
    description_status: Literal["absent", "collected"]
    media_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    stage_seconds: dict[Stage, Elapsed]
    temporary_media: list[TemporaryMedia] = Field(default_factory=list)


class RunManifest(Contract):
    manifest_version: int = Field(default=1, ge=1, le=1)
    bundle: EvidenceBundle
    collection: CollectionMetadata | None = None


def _new_run(output_directory: str | Path) -> Path:
    try:
        parent = Path(output_directory).resolve()
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError("storage", f"Cannot create unique run directory: {error}") from error


def _frame_path(root: Path, relative: str) -> Path:
    try:
        path = (root / Path(*PureWindowsPath(relative).parts)).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size == 0:
            raise MediaStageError(
                "storage", f"Retained frame must be a nonempty file inside {root}: {relative}"
            )
        return path
    except MediaStageError:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "storage", f"Cannot read retained frame {relative}: {error}"
        ) from error


def _check_frames(run: Path, bundle: EvidenceBundle) -> None:
    for item in bundle.evidence:
        if isinstance(item, FrameEvidence):
            _frame_path(run, item.path)


def _write_manifest(run: Path, manifest: RunManifest) -> None:
    pending = run / "manifest.pending.json"
    target = run / "manifest.json"
    try:
        if target.exists():
            raise MediaStageError("storage", f"Existing manifest is preserved at {target}.")
        _check_frames(run, manifest.bundle)
        with pending.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(manifest.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(target)
    except OSError as error:
        raise MediaStageError(
            "storage", f"Cannot commit evidence manifest; partial run remains at {run}: {error}"
        ) from error


def save_bundle(
    bundle: EvidenceBundle,
    output_directory: str | Path,
    *,
    frame_root: str | Path,
    collection: CollectionMetadata | None = None,
) -> Path:
    """Copy retained frames into a unique run; never move or modify supplied files."""
    run = _new_run(output_directory)
    try:
        root = Path(frame_root).resolve(strict=True)
        copied: set[Path] = set()
        for item in bundle.evidence:
            if not isinstance(item, FrameEvidence):
                continue
            source = _frame_path(root, item.path)
            destination = run / Path(*PureWindowsPath(item.path).parts)
            if destination.name in {"manifest.json", "manifest.pending.json"}:
                raise MediaStageError("storage", "A frame path collides with a manifest filename.")
            if destination in copied:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as reader, destination.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())
            copied.add(destination)
        _write_manifest(run, RunManifest(bundle=bundle, collection=collection))
    except MediaStageError as error:
        raise MediaStageError(error.stage, f"{error.message} Run remains at {run}.") from error
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "storage", f"Cannot retain evidence; partial run remains at {run}: {error}"
        ) from error
    return run


def load_manifest(run_directory: str | Path) -> RunManifest:
    """Read retained data only; source identities are never opened or fetched."""
    try:
        run = Path(run_directory).resolve(strict=True)
        path = (run / "manifest.json").resolve(strict=True)
        if not path.is_relative_to(run):
            raise MediaStageError("storage", "Manifest must remain inside its run directory.")
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, dict) and "manifest_version" in data:
            manifest = RunManifest.model_validate_json(raw)
        else:
            manifest = RunManifest(bundle=EvidenceBundle.model_validate_json(raw))
        _check_frames(run, manifest.bundle)
        return manifest
    except MediaStageError:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise MediaStageError(
            "storage", f"Cannot load evidence manifest at {run_directory}: {error}"
        ) from error


def load_bundle(run_directory: str | Path) -> EvidenceBundle:
    return load_manifest(run_directory).bundle


def _source_identity(path: Path, url: str | None) -> SourceIdentity:
    try:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return SourceIdentity(path=str(path), sha256=digest, url=url)
    except (OSError, ValidationError) as error:
        raise MediaStageError("input", f"Cannot record source identity: {error}") from error


def collect_evidence(
    source: str | Path,
    output_directory: str | Path,
    *,
    speech_settings: TranscriptionSettings,
    frame_settings: FrameSamplingSettings | None = None,
    tools: MediaTools | None = None,
    supplied_subtitles: str | Path | None = None,
    description_file: str | Path | None = None,
    source_url: str | None = None,
) -> Path:
    """Collect all evidence before committing a manifest; no interpretation or cleanup."""
    tools = tools if tools is not None else MediaTools()
    frame_settings = frame_settings if frame_settings is not None else FrameSamplingSettings()
    timings: dict[Stage, float] = {}
    started = time.perf_counter()
    video = probe_video(source, tools=tools)
    timings["probe"] = time.perf_counter() - started
    started = time.perf_counter()
    identity = _source_identity(video.path, source_url)
    timings["input"] = time.perf_counter() - started
    run = _new_run(output_directory)
    try:
        started = time.perf_counter()
        description = collect_description(description_file, source_url=source_url)
        timings["description"] = time.perf_counter() - started
        started = time.perf_counter()
        subtitles = collect_subtitles(video, supplied_path=supplied_subtitles, tools=tools)
        timings["subtitles"] = time.perf_counter() - started
        started = time.perf_counter()
        frames = sample_frames(video, run, tools=tools, settings=frame_settings)
        timings["frames"] = time.perf_counter() - started
        started = time.perf_counter()
        speech = transcribe_video(video, run, settings=speech_settings, tools=tools)
        timings["transcription"] = time.perf_counter() - started
        bundle = EvidenceBundle(
            schema_version=2,
            source=identity,
            duration_seconds=video.duration_seconds,
            evidence=[
                *speech.evidence,
                *subtitles.embedded.evidence,
                *subtitles.supplied.evidence,
                *frames,
                *description.evidence,
            ],
        )
        audio = speech.temporary_audio_path
        metadata = CollectionMetadata(
            frame_settings=frame_settings,
            speech=SpeechMetadata(
                **speech.model_dump(exclude={"evidence", "temporary_audio_path"}),
                temporary_audio_path=str(audio.relative_to(run)) if audio is not None else None,
            ),
            embedded_subtitles=SubtitleMetadata(
                **subtitles.embedded.model_dump(exclude={"evidence"})
            ),
            supplied_subtitles=SubtitleMetadata(
                **subtitles.supplied.model_dump(exclude={"evidence"})
            ),
            description_status=description.status,
            media_timeout_seconds=tools.timeout_seconds,
            stage_seconds=timings,
            temporary_media=(
                [TemporaryMedia(kind="audio", path=str(audio.relative_to(run)))]
                if audio is not None
                else []
            ),
        )
        _write_manifest(run, RunManifest(bundle=bundle, collection=metadata))
    except MediaStageError as error:
        raise MediaStageError(error.stage, f"{error.message} Run remains at {run}.") from error
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "storage", f"Cannot assemble retained evidence; run remains at {run}: {error}"
        ) from error
    return run
