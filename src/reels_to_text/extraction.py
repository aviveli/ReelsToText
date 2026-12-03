"""Interpret retained evidence without re-running collection or opening original inputs."""

from pathlib import Path

from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import load_bundle
from reels_to_text.copilot_adapter import CopilotInterpreter, CopilotSettings
from reels_to_text.profiles import ExtractionProfile


async def reinterpret_bundle(
    run_directory: str | Path,
    *,
    settings: CopilotSettings,
    profile: ExtractionProfile | None = None,
) -> SavedRecommendationReply:
    bundle = load_bundle(run_directory)
    run = Path(run_directory).resolve()
    adapter = CopilotInterpreter(settings, run / "attempts")
    return await adapter.extract_recommendations(bundle, frame_root=run, profile=profile)
