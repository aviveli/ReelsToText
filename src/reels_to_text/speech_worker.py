"""One local inference process; failures propagate to the bounded parent stage."""

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from reels_to_text.models import TextEvidence
from reels_to_text.speech import SpeechWorkerOutput, SpeechWorkerRequest

if TYPE_CHECKING:
    from faster_whisper.transcribe import Segment


def _speech_passages(segment: "Segment") -> list[tuple[float, float, str]]:
    source = TextEvidence(
        id="segment",
        kind="speech",
        start_seconds=float(segment.start),
        end_seconds=float(segment.end),
        text=segment.text,
    )
    words = segment.words
    if not words:
        raise ValueError("Speech segment has no aligned words.")
    if "".join(word.word for word in words).split() != source.text.split():
        raise ValueError("Aligned words do not preserve the speech segment text.")

    passages: list[tuple[float, float, str]] = []
    pending: list[str] = []
    start = previous_start = end = source.start_seconds
    for word in words:
        aligned = TextEvidence(
            id="word",
            kind="speech",
            start_seconds=float(word.start),
            end_seconds=float(word.end),
            text=word.word,
        )
        if (
            aligned.start_seconds < previous_start
            or aligned.end_seconds < end
            or aligned.end_seconds > source.end_seconds
        ):
            raise ValueError("Aligned word timestamps are unordered or outside their segment.")
        if pending and (
            aligned.end_seconds - start > 4.0
            or aligned.start_seconds - end >= 0.6
            or pending[-1].rstrip().endswith((".", "!", "?"))
        ):
            passages.append((start, end, "".join(pending)))
            pending = []
        if not pending:
            start = aligned.start_seconds
        pending.append(word.word)
        previous_start, end = aligned.start_seconds, aligned.end_seconds
    passages.append((start, end, "".join(pending)))
    return passages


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
        word_timestamps=True,
    )
    evidence: list[TextEvidence] = []
    for segment in segments:
        if segment.text.strip():
            passages = (
                _speech_passages(segment)
                if settings.evidence_matching
                else [(float(segment.start), float(segment.end), segment.text)]
            )
            for start, end, text in passages:
                evidence.append(
                    TextEvidence(
                        id=f"speech-{len(evidence) + 1:03d}",
                        kind="speech",
                        start_seconds=start,
                        end_seconds=end,
                        text=text,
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
