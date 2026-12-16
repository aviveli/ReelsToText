"""Interpret retained evidence without re-running collection or opening original inputs."""

from pathlib import Path

from reels_to_text.agent_state import recovery_agent_state
from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import load_manifest
from reels_to_text.cleanup import cleanup_media, cleanup_owned_media
from reels_to_text.copilot_adapter import CopilotInterpreter, CopilotSettings
from reels_to_text.profiles import ExtractionProfile


async def reinterpret_bundle(
    run_directory: str | Path,
    *,
    settings: CopilotSettings,
    profile: ExtractionProfile | None = None,
) -> SavedRecommendationReply:
    manifest = load_manifest(run_directory)
    run = Path(run_directory).resolve()
    state = recovery_agent_state(run, manifest)
    adapter = (
        CopilotInterpreter(settings, run / "attempts", evidence_mode=state.effective_scope)
        if state is not None
        else CopilotInterpreter(settings, run / "attempts")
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
