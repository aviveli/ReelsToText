"""Local speech collection with owned audio and a killable inference subprocess."""

import os
import subprocess
import sys
import time
import wave
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, ValidationError

from reels_to_text.media import (
    MediaStageError,
    MediaTools,
    ProbedVideo,
    decoded_video_timestamps,
)
from reels_to_text.models import Contract, Text, TextEvidence


class TranscriptionSettings(Contract):
    # Require an explicit model until the English/Hebrew quality comparison selects a default.
    model: Text
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")] | None = None
    cpu_threads: int = Field(default=4, ge=1, le=32)
    timeout_seconds: float = Field(default=1200.0, gt=0, allow_inf_nan=False)
    evidence_matching: bool = False


class SpeechWorkerRequest(Contract):
    audio_path: str
    settings: TranscriptionSettings


class SpeechWorkerOutput(Contract):
    evidence: list[TextEvidence]
    language: Text
    engine_version: Text


class TranscriptionResult(Contract):
    status: Literal["no_audio", "no_speech", "transcribed"]
    evidence: list[TextEvidence]
    settings: TranscriptionSettings
    language: str | None = None
    engine_version: str | None = None
    elapsed_seconds: float = Field(ge=0, allow_inf_nan=False)
    temporary_audio_path: Path | None = None


def _extract_audio(video: ProbedVideo, directory: Path, tools: MediaTools) -> Path:
    origin = decoded_video_timestamps(video, tools, stage="audio")[0]
    audio = next(stream for stream in video.streams if stream.codec_type == "audio")
    path = directory / "audio.wav"
    tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-n",
            "-v",
            "error",
            "-xerror",
            "-abort_on",
            "empty_output",
            "-err_detect",
            "explode",
            "-copyts",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(video.path),
            "-map",
            f"0:{audio.index}",
            "-vn",
            "-af",
            f"asetpts=PTS-({origin:.9f})/TB,aresample=16000:async=1:first_pts=0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        stage="audio",
    )
    try:
        with wave.open(str(path), "rb") as extracted:
            if (
                extracted.getnchannels() != 1
                or extracted.getframerate() != 16000
                or extracted.getsampwidth() != 2
                or extracted.getnframes() == 0
                or extracted.getnframes() / 16000 > video.duration_seconds + 0.1
            ):
                raise MediaStageError("audio", "Extracted audio is empty or has invalid bounds.")
    except (OSError, EOFError, wave.Error) as error:
        raise MediaStageError("audio", "Cannot read extracted PCM audio.") from error
    return path


def _recognize(audio: Path, directory: Path, settings: TranscriptionSettings) -> SpeechWorkerOutput:
    request_path = directory / "speech-request.json"
    response_path = directory / "speech-response.json"
    request_path.write_text(
        SpeechWorkerRequest(audio_path=str(audio), settings=settings).model_dump_json(indent=2),
        encoding="utf-8",
    )
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "reels_to_text.speech_worker",
                str(request_path),
                str(response_path),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=settings.timeout_seconds,
            shell=False,
            env={
                **os.environ,
                "PYTHONUTF8": "1",
                "OMP_NUM_THREADS": str(settings.cpu_threads),
                "TOKENIZERS_PARALLELISM": "false",
            },
        )
    except subprocess.TimeoutExpired as error:
        raise MediaStageError(
            "transcription",
            f"Recognizer exceeded {settings.timeout_seconds:g} seconds and was terminated.",
        ) from error
    except subprocess.CalledProcessError as error:
        diagnostic = error.stderr.strip()[-2000:] if error.stderr else "No diagnostic output."
        raise MediaStageError(
            "transcription", f"Local recognizer failed (exit {error.returncode}): {diagnostic}"
        ) from error
    except OSError as error:
        raise MediaStageError(
            "transcription", f"Cannot launch local recognizer: {error}"
        ) from error
    try:
        return SpeechWorkerOutput.model_validate_json(response_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValidationError) as error:
        raise MediaStageError(
            "transcription", "Recognizer returned missing or invalid output."
        ) from error


def transcribe_video(
    video: ProbedVideo,
    output_directory: str | Path,
    *,
    settings: TranscriptionSettings,
    tools: MediaTools | None = None,
) -> TranscriptionResult:
    """Return original-language speech; no audio never loads or invokes a recognizer."""
    started = time.perf_counter()
    if not video.has_audio:
        return TranscriptionResult(
            status="no_audio",
            evidence=[],
            settings=settings,
            elapsed_seconds=time.perf_counter() - started,
        )
    tools = tools if tools is not None else MediaTools()
    try:
        directory = Path(output_directory).resolve() / "temporary-media"
        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir()
        except FileExistsError:
            zakira_input = directory / "zakira-input"
            staged_video = zakira_input / "source.mkv"
            speech_artifacts = [
                directory / "audio.wav",
                directory / "speech-request.json",
                directory / "speech-response.json",
            ]
            if (
                directory.is_symlink()
                or not directory.is_dir()
                or zakira_input.is_symlink()
                or not zakira_input.is_dir()
                or staged_video.is_symlink()
                or not staged_video.is_file()
                or any(path.exists() or path.is_symlink() for path in speech_artifacts)
            ):
                raise
    except (OSError, ValueError) as error:
        raise MediaStageError(
            "audio",
            f"Cannot create new temporary-media directory; existing files preserved: {error}",
        ) from error
    try:
        audio = _extract_audio(video, directory, tools)
        recognized = _recognize(audio, directory, settings)
        for number, item in enumerate(recognized.evidence, start=1):
            if (
                item.kind != "speech"
                or item.id != f"speech-{number:03d}"
                or item.end_seconds > video.duration_seconds
            ):
                raise MediaStageError(
                    "transcription", "Recognizer returned invalid speech evidence."
                )
        if any(
            later.start_seconds < earlier.start_seconds
            for earlier, later in pairwise(recognized.evidence)
        ):
            raise MediaStageError("transcription", "Recognizer timestamps are unordered.")
    except MediaStageError as error:
        raise MediaStageError(
            error.stage, f"{error.message} Temporary media remains at {directory}."
        ) from error
    except OSError as error:
        raise MediaStageError(
            "transcription",
            f"Cannot write recognition files; temporary media remains at {directory}: {error}",
        ) from error
    return TranscriptionResult(
        status="transcribed" if recognized.evidence else "no_speech",
        evidence=recognized.evidence,
        settings=settings,
        language=recognized.language if recognized.evidence else None,
        engine_version=recognized.engine_version,
        elapsed_seconds=time.perf_counter() - started,
        temporary_audio_path=audio,
    )
