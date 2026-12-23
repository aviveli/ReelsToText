"""Extract recommendations from a supported public social-video link with `extract` defaults."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from reels_to_text.attempts import SavedRecommendationReply
from reels_to_text.bundles import collect_evidence
from reels_to_text.copilot_adapter import DEFAULT_COPILOT_MODEL, CopilotSettings
from reels_to_text.extraction import extract_bundle
from reels_to_text.frames import FrameSamplingSettings
from reels_to_text.interpretation import InterpretationError
from reels_to_text.media import MediaStageError, MediaTools
from reels_to_text.profiles import load_profile
from reels_to_text.soclip import (
    PrivateContentError,
    download_social_video,
    parse_social_video_url,
    resolve_social_video_url,
)
from reels_to_text.speech import TranscriptionSettings

DEFAULT_OUTPUT = Path(".tools") / "runs"
DEFAULT_COPILOT_HOME = Path(".tools") / "copilot-home"
DEFAULT_SPEECH_MODEL = Path(".tools") / "speech-models" / "ivrit-turbo"
PORTABLE_FFMPEG_BIN = Path(".tools") / "ffmpeg" / "ffmpeg-9.0.2-essentials_build" / "bin"

LinkStage = Literal["downloading", "extracting"]


class LinkAcquisitionError(RuntimeError):
    """The video could not be retrieved; extraction did not start."""

    def __init__(self, message: str, *, private: bool = False) -> None:
        super().__init__(message)
        self.private = private


class LinkExtractionError(RuntimeError):
    """The video was retrieved, but evidence collection or interpretation failed."""


def default_media_tools() -> MediaTools:
    ffmpeg = PORTABLE_FFMPEG_BIN / "ffmpeg.exe"
    ffprobe = PORTABLE_FFMPEG_BIN / "ffprobe.exe"
    if ffmpeg.is_file() and ffprobe.is_file():
        return MediaTools(ffmpeg=ffmpeg, ffprobe=ffprobe)
    return MediaTools()


@dataclass(frozen=True)
class LinkExtractionSettings:
    output: Path = DEFAULT_OUTPUT
    copilot_home: Path = DEFAULT_COPILOT_HOME
    copilot_model: str = DEFAULT_COPILOT_MODEL
    speech_model: Path = DEFAULT_SPEECH_MODEL
    profile: str = "travel"
    tools: MediaTools = field(default_factory=default_media_tools)


def extract_social_link(
    url: str,
    settings: LinkExtractionSettings,
    on_stage: Callable[[LinkStage], None],
) -> SavedRecommendationReply:
    """Download and extract like `extract` with default targeted scope; blocks until done."""
    link = parse_social_video_url(url)
    on_stage("downloading")
    try:
        resolved = resolve_social_video_url(link.url)
        video, description = download_social_video(
            resolved, settings.output, use_provider_description=True
        )
    except PrivateContentError as error:
        raise LinkAcquisitionError(str(error), private=True) from None
    except (MediaStageError, OSError) as error:
        raise LinkAcquisitionError(str(error)) from None
    on_stage("extracting")
    try:
        run = collect_evidence(
            video,
            settings.output,
            speech_settings=TranscriptionSettings(model=str(settings.speech_model)),
            frame_settings=FrameSamplingSettings(),
            tools=settings.tools,
            description_file=description,
            description_origin="soclip" if description is not None else "user_supplied",
            source_url=resolved,
            frame_mode="none",
        )
        return asyncio.run(
            extract_bundle(
                run,
                video,
                settings=CopilotSettings(
                    home=str(settings.copilot_home), model=settings.copilot_model
                ),
                profile=load_profile(settings.profile),
                evidence_scope="targeted",
                tools=settings.tools,
            )
        )
    except (MediaStageError, InterpretationError, OSError) as error:
        raise LinkExtractionError(str(error)) from None
