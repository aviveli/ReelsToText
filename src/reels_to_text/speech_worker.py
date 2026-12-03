"""One local inference process; failures propagate to the bounded parent stage."""

import sys
from pathlib import Path

from reels_to_text.models import TextEvidence
from reels_to_text.speech import SpeechWorkerOutput, SpeechWorkerRequest


def recognize(request: SpeechWorkerRequest) -> SpeechWorkerOutput:
    try:
        import faster_whisper
    except ImportError as error:
        raise RuntimeError(
            "Install the optional speech extra: pip install -e '.[speech]'"
        ) from error

    settings = request.settings
    model = faster_whisper.WhisperModel(
        settings.model,
        device="cpu",
        compute_type="int8",
        cpu_threads=settings.cpu_threads,
        num_workers=1,
        local_files_only=True,
    )
    if not model.model.is_multilingual:
        raise ValueError("An English-only model cannot provide multilingual speech evidence.")
    segments, info = model.transcribe(
        request.audio_path,
        task="transcribe",
        language=settings.language,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    evidence: list[TextEvidence] = []
    for segment in segments:
        if segment.text.strip():
            evidence.append(
                TextEvidence(
                    id=f"speech-{len(evidence) + 1:03d}",
                    kind="speech",
                    start_seconds=float(segment.start),
                    end_seconds=float(segment.end),
                    text=segment.text,
                )
            )
    return SpeechWorkerOutput(
        evidence=evidence, language=info.language, engine_version=faster_whisper.__version__
    )


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 2:
        raise ValueError("Expected a request file and a new response file.")
    request = SpeechWorkerRequest.model_validate_json(
        Path(arguments[0]).read_text(encoding="utf-8")
    )
    response = recognize(request)
    with Path(arguments[1]).open("x", encoding="utf-8") as stream:
        stream.write(response.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
