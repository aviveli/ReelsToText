"""Retained evidence storage and local-only collection/inspection."""

import json
import os
import shutil
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Annotated, Literal

from pydantic import Field

from reels_to_text.descriptions import collect_description
from reels_to_text.frames import FrameSamplingSettings, sample_frames
from reels_to_text.media import MediaStageError, MediaTools, Stage, probe_video
from reels_to_text.models import (
    Contract,
    DescriptionOrigin,
    EvidenceBundle,
    EvidenceScope,
    FrameEvidence,
    SourceIdentity,
    Text,
    VisualLookupStatus,
)
from reels_to_text.speech import TranscriptionSettings, transcribe_video
from reels_to_text.subtitles import SubtitleCollection, collect_subtitles
from reels_to_text.workspace import new_run, source_identity
from reels_to_text.zakira import (
    STAGED_VIDEO,
    VisualProvenance,
    ZakiraSettings,
    collect_zakira_frames,
    preflight_zakira,
)

Elapsed = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class SpeechMetadata(Contract):
    status: Literal["no_audio", "no_speech", "transcribed"]
    settings: TranscriptionSettings
    language: str | None = None
    engine_version: str | None = None
    elapsed_seconds: Elapsed
    temporary_audio_path: str | None = None
    routing_reason: Literal[
        "no_audio",
        "captions_absent",
        "captions_unusable",
        "supplement_unverified_coverage",
        "legacy_unknown",
    ] = "legacy_unknown"
    caption_availability: Literal["absent", "unusable", "available", "legacy_unknown"] = (
        "legacy_unknown"
    )
    caption_coverage: Literal["unknown", "legacy_unknown"] = "legacy_unknown"


class SubtitleMetadata(Contract):
    status: Literal["absent", "unsupported", "empty", "unusable", "collected"]
    stream_index: int | None = None
    codec: str | None = None
    source: SourceIdentity | None = None
    failure_reason: str | None = None
    timestamp_origin_seconds: float = Field(default=0.0, allow_inf_nan=False)
    unsupported_stream_indices: list[int] = Field(default_factory=list)


class SubtitleLookupLimits(Contract):
    max_attempts: int = Field(default=1, ge=1, le=1)
    timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    max_response_bytes: int = Field(default=1_048_576, ge=1)


class SubtitleLookupMetadata(Contract):
    status: Literal["not_requested", "found", "absent", "unsupported", "failed", "legacy_unknown"]
    route: str | None = None
    reason: str | None = None
    limits: SubtitleLookupLimits = Field(default_factory=SubtitleLookupLimits)


class TemporaryMedia(Contract):
    kind: Literal["audio", "video"]
    path: Text


class CollectionMetadata(Contract):
    frame_settings: FrameSamplingSettings
    frame_mode: Literal["none", "interval", "multimodal", "legacy_unknown"] = "legacy_unknown"
    visual_provenance: VisualProvenance | None = None
    speech: SpeechMetadata
    embedded_subtitles: SubtitleMetadata
    supplied_subtitles: SubtitleMetadata
    subtitle_lookup: SubtitleLookupMetadata = Field(
        default_factory=lambda: SubtitleLookupMetadata(
            status="legacy_unknown",
            reason="This collection predates recorded subtitle-lookup outcomes.",
        )
    )
    description_status: Literal["absent", "collected"]
    media_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    stage_seconds: dict[Stage, Elapsed]
    temporary_media: list[TemporaryMedia] = Field(default_factory=list)


class RunManifest(Contract):
    manifest_version: int = Field(default=1, ge=1, le=1)
    bundle: EvidenceBundle
    collection: CollectionMetadata | None = None
    evidence_scope: EvidenceScope | None = None
    visual_lookup_status: VisualLookupStatus | None = None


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


def write_manifest(run: Path, manifest: RunManifest) -> None:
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


def _replace_manifest(run: Path, manifest: RunManifest) -> None:
    target = run / "manifest.json"
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=".manifest.",
            suffix=".pending",
            dir=run,
            delete=False,
        ) as stream:
            stream.write(manifest.model_dump_json(indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        Path(stream.name).replace(target)
    except OSError as error:
        raise MediaStageError(
            "storage", f"Cannot update retained evidence manifest at {target}."
        ) from error


def record_analysis_metadata(
    run_directory: str | Path,
    *,
    evidence_scope: EvidenceScope,
    visual_lookup_status: VisualLookupStatus,
) -> RunManifest:
    run = Path(run_directory).resolve(strict=True)
    manifest = load_manifest(run)
    updated = manifest.model_copy(
        update={
            "evidence_scope": evidence_scope,
            "visual_lookup_status": visual_lookup_status,
        }
    )
    _replace_manifest(run, updated)
    return updated


def save_bundle(
    bundle: EvidenceBundle,
    output_directory: str | Path,
    *,
    frame_root: str | Path,
    collection: CollectionMetadata | None = None,
) -> Path:
    """Copy retained frames into a unique run; never move or modify supplied files."""
    run = new_run(output_directory)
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
        write_manifest(run, RunManifest(bundle=bundle, collection=collection))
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


def append_targeted_frames(run_directory: str | Path, frames: list[FrameEvidence]) -> RunManifest:
    """Atomically retain one bounded visual batch without replacing prior evidence."""
    run = Path(run_directory).resolve(strict=True)
    if not frames:
        return load_manifest(run)
    manifest = load_manifest(run)
    existing_ids = {item.id for item in manifest.bundle.evidence}
    if any(item.id in existing_ids for item in frames):
        raise MediaStageError(
            "storage", "Targeted frame identifiers collide with retained evidence."
        )
    bundle = manifest.bundle.model_copy(
        deep=True, update={"evidence": [*manifest.bundle.evidence, *frames]}
    )
    updated = manifest.model_copy(update={"bundle": bundle})
    _check_frames(run, bundle)
    _replace_manifest(run, updated)
    return updated


def _speech_routing(subtitles: SubtitleCollection, speech_status: str) -> tuple[str, str]:
    tracks = (subtitles.embedded, subtitles.supplied)
    if any(track.status == "collected" and track.evidence for track in tracks):
        availability = "available"
    elif any(track.status in {"unsupported", "empty", "unusable"} for track in tracks):
        availability = "unusable"
    else:
        availability = "absent"
    if speech_status == "no_audio":
        reason = "no_audio"
    elif availability == "available":
        reason = "supplement_unverified_coverage"
    elif availability == "unusable":
        reason = "captions_unusable"
    else:
        reason = "captions_absent"
    return availability, reason


def collect_evidence(
    source: str | Path,
    output_directory: str | Path,
    *,
    speech_settings: TranscriptionSettings,
    frame_settings: FrameSamplingSettings | None = None,
    tools: MediaTools | None = None,
    supplied_subtitles: str | Path | None = None,
    description_file: str | Path | None = None,
    description_origin: DescriptionOrigin = "user_supplied",
    source_url: str | None = None,
    request_subtitle_lookup: bool = False,
    frame_mode: Literal["none", "interval", "multimodal"] = "interval",
    zakira_settings: ZakiraSettings | None = None,
) -> Path:
    """Collect all evidence before committing a manifest; no interpretation or cleanup."""
    if request_subtitle_lookup and not source_url:
        raise MediaStageError(
            "subtitle_lookup",
            "An explicit subtitle lookup request requires the intended source URL.",
        )
    tools = tools if tools is not None else MediaTools()
    frame_settings = frame_settings if frame_settings is not None else FrameSamplingSettings()
    timings: dict[Stage, float] = {}
    started = time.perf_counter()
    video = probe_video(source, tools=tools)
    timings["probe"] = time.perf_counter() - started
    started = time.perf_counter()
    identity = source_identity(video.path, source_url)
    timings["input"] = time.perf_counter() - started
    run = new_run(output_directory)
    try:
        started = time.perf_counter()
        description = collect_description(
            description_file, source_url=source_url, origin=description_origin
        )
        timings["description"] = time.perf_counter() - started
        started = time.perf_counter()
        subtitles = collect_subtitles(video, supplied_path=supplied_subtitles, tools=tools)
        timings["subtitles"] = time.perf_counter() - started
        started = time.perf_counter()
        visual_provenance = None
        if frame_mode == "multimodal":
            settings = zakira_settings or ZakiraSettings.project_local(Path.cwd()).model_copy(
                update={
                    "max_frames": frame_settings.max_frames,
                    "max_edge": frame_settings.max_edge,
                }
            )
            binding = preflight_zakira(settings, timeout=tools.timeout_seconds)
            visual = collect_zakira_frames(video, run, binding, timeout=tools.timeout_seconds)
            frames = visual.evidence
            visual_provenance = visual.provenance
        elif frame_mode == "interval":
            if zakira_settings is not None:
                raise MediaStageError(
                    "configuration", "Zakira settings require frame_mode='multimodal'."
                )
            frames = sample_frames(video, run, tools=tools, settings=frame_settings)
        else:
            if zakira_settings is not None:
                raise MediaStageError(
                    "configuration", "Zakira settings require frame_mode='multimodal'."
                )
            frames = []
        timings["frames"] = time.perf_counter() - started
        started = time.perf_counter()
        speech = transcribe_video(video, run, settings=speech_settings, tools=tools)
        timings["transcription"] = time.perf_counter() - started
        caption_availability, routing_reason = _speech_routing(subtitles, speech.status)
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
            frame_mode=frame_mode,
            visual_provenance=visual_provenance,
            speech=SpeechMetadata(
                **speech.model_dump(exclude={"evidence", "temporary_audio_path"}),
                temporary_audio_path=str(audio.relative_to(run)) if audio is not None else None,
                routing_reason=routing_reason,
                caption_availability=caption_availability,
                caption_coverage="unknown",
            ),
            embedded_subtitles=SubtitleMetadata(
                **subtitles.embedded.model_dump(exclude={"evidence"})
            ),
            supplied_subtitles=SubtitleMetadata(
                **subtitles.supplied.model_dump(exclude={"evidence"})
            ),
            subtitle_lookup=SubtitleLookupMetadata(
                status="unsupported" if request_subtitle_lookup else "not_requested",
                reason=(
                    "No permitted route currently returns genuine timed subtitle cues; "
                    "local supplied and embedded discovery still ran."
                    if request_subtitle_lookup
                    else "Remote subtitle lookup was not requested."
                ),
                limits=SubtitleLookupLimits(),
            ),
            description_status=description.status,
            media_timeout_seconds=tools.timeout_seconds,
            stage_seconds=timings,
            temporary_media=[
                *(
                    [TemporaryMedia(kind="video", path=STAGED_VIDEO)]
                    if frame_mode == "multimodal"
                    else []
                ),
                *(
                    [TemporaryMedia(kind="audio", path=str(audio.relative_to(run)))]
                    if audio is not None
                    else []
                ),
            ],
        )
        write_manifest(run, RunManifest(bundle=bundle, collection=metadata))
    except MediaStageError as error:
        raise MediaStageError(error.stage, f"{error.message} Run remains at {run}.") from error
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "storage", f"Cannot assemble retained evidence; run remains at {run}: {error}"
        ) from error
    return run
