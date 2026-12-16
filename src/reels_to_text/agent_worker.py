"""Private subprocess entry point delegating to the existing local collectors."""

import sys
from pathlib import Path
from typing import Literal

from pydantic import Field

from reels_to_text.media import MediaStageError, MediaStream, MediaTools, ProbedVideo
from reels_to_text.models import Contract, Duration
from reels_to_text.speech import TranscriptionSettings, transcribe_video
from reels_to_text.subtitles import collect_subtitles
from reels_to_text.worker_ownership import protect_worker_tree
from reels_to_text.zakira import ZakiraBinding, collect_zakira_frames


class CollectionRequest(Contract):
    operation: Literal["extract_subtitles", "speech_to_text", "sample_frames"]
    source: str
    duration_seconds: Duration
    video_stream_index: int = Field(ge=0)
    streams: list[MediaStream]
    run_directory: str
    ffmpeg: str
    ffprobe: str
    media_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    speech_settings: TranscriptionSettings
    zakira: ZakiraBinding | None = None
    operation_timeout_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)


def collect(request: CollectionRequest) -> Contract:
    video = ProbedVideo(
        Path(request.source),
        request.duration_seconds,
        request.video_stream_index,
        tuple(request.streams),
    )
    tools = MediaTools(request.ffmpeg, request.ffprobe, request.media_timeout_seconds)
    match request.operation:
        case "extract_subtitles":
            return collect_subtitles(video, tools=tools)
        case "speech_to_text":
            return transcribe_video(
                video, request.run_directory, settings=request.speech_settings, tools=tools
            )
        case "sample_frames":
            if request.zakira is None:
                raise MediaStageError("frames", "Multimodal frames require a bound Zakira backend.")
            return collect_zakira_frames(
                video,
                Path(request.run_directory),
                request.zakira,
                timeout=request.media_timeout_seconds,
            )


def main() -> None:
    protect_worker_tree()
    request_path, result_path = map(Path, sys.argv[1:])
    request = CollectionRequest.model_validate_json(request_path.read_text(encoding="utf-8"))
    result = collect(request)
    with result_path.open("x", encoding="utf-8") as stream:
        stream.write(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
