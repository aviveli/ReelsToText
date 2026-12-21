"""Interpret retained evidence without re-running collection or opening original inputs."""

from pathlib import Path

from reels_to_text.agent_state import AgentRunRecord, AgentRunRecordV2, recovery_agent_state
from reels_to_text.attempts import SavedRecommendationReply, TargetedLookupRecord
from reels_to_text.bundles import (
    RunManifest,
    append_targeted_frames,
    load_manifest,
    record_analysis_metadata,
)
from reels_to_text.cleanup import cleanup_media, cleanup_owned_media
from reels_to_text.copilot_adapter import CopilotInterpreter, CopilotSettings
from reels_to_text.frames import (
    TargetedFrameCue,
    TargetedFrameSettings,
    capture_targeted_frames,
)
from reels_to_text.interpretation import EvidenceScope, InterpretationError, TargetedVisualGap
from reels_to_text.media import MediaStageError, MediaTools, probe_video
from reels_to_text.models import FrameEvidence, TextEvidence, VisualLookupStatus
from reels_to_text.ocr import LocalOcrResult, recognize_frame_text, select_named_frames
from reels_to_text.profiles import ExtractionProfile


def _effective_reinterpret_scope(
    manifest: RunManifest,
    state: AgentRunRecord | AgentRunRecordV2 | None,
    evidence_scope: EvidenceScope | None,
) -> EvidenceScope | None:
    if evidence_scope is not None:
        return evidence_scope
    if state is not None:
        return state.effective_scope
    return manifest.evidence_scope


def resolve_reinterpret_scope(
    run_directory: str | Path,
    evidence_scope: EvidenceScope | None = None,
) -> EvidenceScope | None:
    """Resolve the scope that reinterpretation will use for a retained run."""
    run = Path(run_directory).resolve()
    manifest = load_manifest(run)
    state = recovery_agent_state(run, manifest)
    return _effective_reinterpret_scope(manifest, state, evidence_scope)


async def reinterpret_bundle(
    run_directory: str | Path,
    *,
    settings: CopilotSettings,
    profile: ExtractionProfile | None = None,
    evidence_scope: EvidenceScope | None = None,
) -> SavedRecommendationReply:
    manifest = load_manifest(run_directory)
    run = Path(run_directory).resolve()
    state = recovery_agent_state(run, manifest)
    adapter = CopilotInterpreter(
        settings,
        run / "attempts",
        evidence_mode=_effective_reinterpret_scope(manifest, state, evidence_scope),
    )
    output = await adapter.extract_recommendations(manifest.bundle, frame_root=run, profile=profile)
    errors = (
        cleanup_owned_media(
            run,
            manifest,
            [item.path for item in state.owned_media],
            protected_inputs=state.protected_inputs,
        )
        if state is not None
        else cleanup_media(run, manifest)
    )
    return output.model_copy(update={"cleanup_errors": [*output.cleanup_errors, *errors]})


def _targeted_frame_cues(
    candidates: list[TargetedVisualGap],
    text_by_id: dict[str, TextEvidence],
    frame_settings: TargetedFrameSettings,
    duration: float,
) -> list[TargetedFrameCue]:
    samples: list[list[float]] = []
    for candidate in candidates:
        ref = candidate.cue_refs[0]
        text = text_by_id.get(ref.evidence_id)
        if text is None:
            raise InterpretationError("A validated visual candidate lost its timed text cue.")
        anchor = ref.timestamp_seconds
        if candidate.gap_kind == "name":
            # A title can precede the narration or appear briefly after it starts.
            step = min(1.0, frame_settings.max_window_seconds / 5)
            times = [min(duration, max(0.0, anchor + n * step)) for n in (0, -1, 2, -2, 3)]
        else:
            times = [anchor]
            if text.end_seconds > anchor + frame_settings.lag_seconds:
                window_start = max(0.0, anchor - frame_settings.lead_seconds)
                latest = (
                    window_start + frame_settings.max_window_seconds - frame_settings.lag_seconds
                )
                times.append(max(anchor, min(text.end_seconds, latest, duration)))
        samples.append(list(dict.fromkeys(times)))

    # Give every cue a frame before spending the remaining budget on more samples.
    selected = [[times[0]] for times in samples]
    remaining = frame_settings.max_frames - len(candidates)
    for depth in range(1, max(map(len, samples), default=0)):
        for times, chosen in zip(samples, selected, strict=True):
            if remaining > 0 and len(times) > depth:
                chosen.append(times[depth])
                remaining -= 1
    cues = []
    for candidate, times in zip(candidates, selected, strict=True):
        ordered = sorted(times)
        cues.append(
            TargetedFrameCue(
                evidence_id=candidate.cue_refs[0].evidence_id,
                candidate_id=candidate.candidate_id,
                start_seconds=ordered[0],
                end_seconds=ordered[-1],
                interior_samples=ordered[1:-1],
                limit_padding=candidate.gap_kind == "name",
            )
        )
    return cues


async def extract_bundle(
    run_directory: str | Path,
    source_video: str | Path,
    *,
    settings: CopilotSettings,
    profile: ExtractionProfile | None = None,
    evidence_scope: EvidenceScope,
    tools: MediaTools,
    targeted_settings: TargetedFrameSettings | None = None,
) -> SavedRecommendationReply:
    """Interpret a new collection; targeted scope permits one bounded visual follow-up."""
    run = Path(run_directory).resolve()
    manifest = load_manifest(run)
    if evidence_scope != "targeted":
        manifest = record_analysis_metadata(
            run,
            evidence_scope=evidence_scope,
            visual_lookup_status="not_applicable",
        )
    else:
        manifest = record_analysis_metadata(
            run,
            evidence_scope="targeted",
            visual_lookup_status="not_searched",
        )
    if evidence_scope != "targeted":
        adapter = CopilotInterpreter(settings, run / "attempts", evidence_mode=evidence_scope)
        output = await adapter.extract_recommendations(
            manifest.bundle, frame_root=run, profile=profile
        )
        errors = cleanup_media(run, manifest)
        return output.model_copy(update={"cleanup_errors": [*output.cleanup_errors, *errors]})

    frame_settings = targeted_settings or TargetedFrameSettings()
    adapter = CopilotInterpreter(
        settings,
        run / "attempts",
        evidence_mode="targeted",
        transport_retries=0,
    )
    validated, attempt = await adapter.request_targeted_draft(
        manifest.bundle, frame_root=run, profile=profile
    )
    candidates = validated.gap_candidates[: min(frame_settings.max_cues, frame_settings.max_frames)]
    if candidates:
        manifest = record_analysis_metadata(
            run,
            evidence_scope="targeted",
            visual_lookup_status="in_progress",
        )
    output: SavedRecommendationReply
    if not candidates:
        output = adapter.finish_targeted_draft(
            manifest.bundle,
            validated.draft,
            candidates,
            attempt,
            status="not_searched",
            rejected_candidate_count=validated.rejected_candidate_count,
        )
    else:
        captured_frames: list[FrameEvidence] = []
        submitted_frames: list[FrameEvidence] = []
        submitted_mappings = []
        captured_mappings = []
        ocr_record = None
        lookup_status: VisualLookupStatus = "failed"
        failure_reason: str | None = None
        visual_output: SavedRecommendationReply | None = None
        try:
            video = probe_video(source_video, tools=tools)
            text_by_id = {
                item.id: item for item in manifest.bundle.evidence if isinstance(item, TextEvidence)
            }
            cues = _targeted_frame_cues(
                candidates, text_by_id, frame_settings, video.duration_seconds
            )
            capture = capture_targeted_frames(
                video,
                run,
                cues,
                tools=tools,
                settings=frame_settings,
            )
            if not capture.evidence:
                raise MediaStageError("frames", "Targeted capture produced no frames.")
            updated_manifest = append_targeted_frames(run, capture.evidence)
            captured_frames = capture.evidence
            captured_mappings = capture.mappings
            local_ocr = (
                recognize_frame_text(captured_frames, run)
                if any(candidate.gap_kind == "name" for candidate in candidates)
                else LocalOcrResult(status="completed")
            )
            frame_selection = select_named_frames(
                captured_frames, captured_mappings, candidates, local_ocr
            )
            ocr_record = frame_selection.record
            submitted_frames = frame_selection.frames
            submitted_mappings = frame_selection.mappings
            visual_output = await adapter.request_targeted_visual_result(
                updated_manifest.bundle,
                validated.draft,
                candidates,
                submitted_frames,
                submitted_mappings,
                frame_root=run,
                profile=profile,
                rejected_candidate_count=validated.rejected_candidate_count,
                captured_frames=captured_frames,
                captured_mappings=captured_mappings,
                ocr_record=ocr_record,
            )
            lookup = TargetedLookupRecord.model_validate_json(
                (visual_output.attempt_directory / "targeted-lookup.json").read_text(
                    encoding="utf-8"
                )
            )
            lookup_status = lookup.status
        except (MediaStageError, InterpretationError, OSError, ValueError) as error:
            failure_reason = str(error)
            normalized = failure_reason.casefold()
            lookup_status = (
                "limited"
                if "deadline" in normalized
                or "timed out" in normalized
                or "timeout" in normalized
                or "exceeded" in normalized
                else "failed"
            )
        if visual_output is None:
            output = adapter.finish_targeted_draft(
                manifest.bundle,
                validated.draft,
                candidates,
                attempt,
                status=lookup_status,
                rejected_candidate_count=validated.rejected_candidate_count,
                frames=submitted_frames,
                mappings=submitted_mappings,
                captured_frames=captured_frames,
                captured_mappings=captured_mappings,
                ocr_record=ocr_record,
                failure_reason=failure_reason,
            )
        else:
            adapter.finish_targeted_draft(
                manifest.bundle,
                validated.draft,
                candidates,
                attempt,
                status=lookup_status,
                rejected_candidate_count=validated.rejected_candidate_count,
                frames=submitted_frames,
                mappings=submitted_mappings,
                captured_frames=captured_frames,
                captured_mappings=captured_mappings,
                ocr_record=ocr_record,
            )
            output = visual_output

    record_analysis_metadata(
        run,
        evidence_scope="targeted",
        visual_lookup_status=("not_searched" if not candidates else lookup_status),
    )
    manifest = load_manifest(run)
    errors = cleanup_media(run, manifest)
    return output.model_copy(update={"cleanup_errors": [*output.cleanup_errors, *errors]})
