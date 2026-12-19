import json
import subprocess
import sys
import wave
from array import array
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reels_to_text.media import MediaStageError, MediaStream, ProbedVideo, probe_video
from reels_to_text.models import TextEvidence
from reels_to_text.speech import (
    SpeechWorkerOutput,
    SpeechWorkerRequest,
    TranscriptionSettings,
    _recognize,
    transcribe_video,
)
from reels_to_text.speech_worker import recognize


@pytest.fixture
def settings():
    return TranscriptionSettings(model="local multilingual model", language="he")


@pytest.fixture
def video(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"unchanged source")
    return ProbedVideo(
        source,
        10.0,
        0,
        (
            MediaStream(index=0, codec_type="video", codec_name="h264"),
            MediaStream(index=1, codec_type="audio", codec_name="aac"),
            MediaStream(index=2, codec_type="subtitle", codec_name="subrip"),
        ),
    )


def recognized(*, text="original-language speech", start=1.0, end=3.0):
    return SpeechWorkerOutput(
        evidence=[
            TextEvidence(
                id="speech-001",
                kind="speech",
                text=text,
                start_seconds=start,
                end_seconds=end,
            )
        ],
        language="he",
        engine_version="test",
    )


def test_no_audio_creates_no_workspace_and_never_invokes_tools(
    video, settings, tmp_path, monkeypatch
):
    silent = ProbedVideo(video.path, 10.0, 0, ())
    extract = Mock(side_effect=AssertionError("Audio must not be extracted."))
    worker = Mock(side_effect=AssertionError("Recognizer must not run."))
    monkeypatch.setattr("reels_to_text.speech._extract_audio", extract)
    monkeypatch.setattr("reels_to_text.speech._recognize", worker)
    output = tmp_path / "unused output"
    result = transcribe_video(silent, output, settings=settings)
    assert result.status == "no_audio"
    assert result.evidence == []
    assert result.temporary_audio_path is None
    assert not output.exists()


@pytest.mark.parametrize("speech", [True, False])
def test_original_language_and_distinct_no_speech_status(
    speech, video, settings, tmp_path, monkeypatch
):
    def extract(probed, directory, tools):
        assert probed is video
        path = directory / "audio.wav"
        path.write_bytes(b"owned audio")
        return path

    output = recognized(text="\u05d1\u05e0\u05d2\u05e7\u05d5\u05e7 River Cafe")
    if not speech:
        output = SpeechWorkerOutput(evidence=[], language="he", engine_version="test")
    monkeypatch.setattr("reels_to_text.speech._extract_audio", extract)
    monkeypatch.setattr("reels_to_text.speech._recognize", Mock(return_value=output))
    result = transcribe_video(video, tmp_path / "run", settings=settings)
    assert result.status == ("transcribed" if speech else "no_speech")
    assert result.evidence == output.evidence
    assert result.language == ("he" if speech else None)
    assert result.temporary_audio_path.read_bytes() == b"owned audio"
    assert video.path.read_bytes() == b"unchanged source"


def test_existing_temporary_media_is_never_overwritten(video, settings, tmp_path, monkeypatch):
    directory = tmp_path / "temporary-media"
    directory.mkdir()
    existing = directory / "audio.wav"
    existing.write_bytes(b"user-owned existing audio")
    worker = Mock()
    monkeypatch.setattr("reels_to_text.speech._recognize", worker)
    with pytest.raises(MediaStageError, match="existing files preserved"):
        transcribe_video(video, tmp_path, settings=settings)
    assert existing.read_bytes() == b"user-owned existing audio"
    worker.assert_not_called()


def test_zakira_workspace_can_be_shared_with_speech(video, settings, tmp_path, monkeypatch):
    directory = tmp_path / "temporary-media"
    zakira_input = directory / "zakira-input"
    zakira_input.mkdir(parents=True)
    staged_video = zakira_input / "source.mkv"
    staged_video.write_bytes(b"owned staged video")

    def extract(_video, audio_directory, _tools):
        assert audio_directory == directory
        audio = audio_directory / "audio.wav"
        audio.write_bytes(b"owned audio")
        return audio

    monkeypatch.setattr("reels_to_text.speech._extract_audio", extract)
    monkeypatch.setattr("reels_to_text.speech._recognize", Mock(return_value=recognized()))

    result = transcribe_video(video, tmp_path, settings=settings)

    assert result.status == "transcribed"
    assert result.temporary_audio_path.read_bytes() == b"owned audio"
    assert staged_video.read_bytes() == b"owned staged video"


@pytest.mark.parametrize("kind", ["audio", "recognizer", "invalid_time", "invalid_kind"])
def test_stage_failures_never_become_silence(kind, video, settings, tmp_path, monkeypatch):
    extract = Mock(return_value=tmp_path / "audio.wav")
    worker = Mock(return_value=recognized())
    if kind == "audio":
        extract.side_effect = MediaStageError("audio", "Decoding failed")
    elif kind == "recognizer":
        worker.side_effect = MediaStageError("transcription", "Recognizer failed")
    elif kind == "invalid_time":
        worker.return_value = recognized(end=11.0)
    else:
        invalid = recognized()
        invalid.evidence[0].kind = "supplied_subtitle"
        worker.return_value = invalid
    monkeypatch.setattr("reels_to_text.speech._extract_audio", extract)
    monkeypatch.setattr("reels_to_text.speech._recognize", worker)
    with pytest.raises(MediaStageError, match="Temporary media remains") as exc:
        transcribe_video(video, tmp_path, settings=settings)
    assert exc.value.stage == ("audio" if kind == "audio" else "transcription")
    if kind == "audio":
        worker.assert_not_called()


@pytest.mark.parametrize("failure", ["timeout", "exit", "launch", "invalid_output"])
def test_worker_is_bounded_and_reports_failures(failure, settings, tmp_path, monkeypatch):
    runner = Mock(return_value=subprocess.CompletedProcess([], 0))
    if failure == "timeout":
        runner.side_effect = subprocess.TimeoutExpired("recognizer", 3)
    elif failure == "exit":
        runner.side_effect = subprocess.CalledProcessError(
            1, "recognizer", stderr="Model load failed"
        )
    elif failure == "launch":
        runner.side_effect = OSError("Unavailable Python")
    else:
        (tmp_path / "speech-response.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("reels_to_text.speech.subprocess.run", runner)
    with pytest.raises(MediaStageError) as exc:
        _recognize(tmp_path / "audio.wav", tmp_path, settings)
    assert exc.value.stage == "transcription"
    assert runner.call_args.kwargs["timeout"] == 1200
    assert runner.call_args.kwargs["check"] is True
    assert runner.call_args.kwargs["shell"] is False
    assert runner.call_args.kwargs["stdin"] == subprocess.DEVNULL
    assert runner.call_args.kwargs["env"]["OMP_NUM_THREADS"] == "4"
    assert runner.call_args.args[0][:3] == [sys.executable, "-m", "reels_to_text.speech_worker"]
    if failure == "timeout":
        assert "terminated" in str(exc.value)
    elif failure == "exit":
        assert "Model load failed" in str(exc.value)


def test_worker_response_is_validated_and_unicode_retained(settings, tmp_path, monkeypatch):
    output = recognized(text="\u05e9\u05dc\u05d5\u05dd Bangkok")

    def run(*args, **kwargs):
        request = json.loads((tmp_path / "speech-request.json").read_text(encoding="utf-8"))
        assert request["settings"]["language"] == "he"
        (tmp_path / "speech-response.json").write_text(output.model_dump_json(), encoding="utf-8")

    monkeypatch.setattr("reels_to_text.speech.subprocess.run", run)
    assert _recognize(tmp_path / "audio.wav", tmp_path, settings) == output


def aligned_segment(text, start, end, words=None):
    if words is None:
        words = [(text, start, end)]
    return SimpleNamespace(
        text=text,
        start=start,
        end=end,
        words=[SimpleNamespace(word=text, start=start, end=end) for text, start, end in words],
    )


def fake_engine(monkeypatch, *, multilingual=True, segments=None):
    if segments is None:
        segments = [aligned_segment(" \u05e9\u05dc\u05d5\u05dd Bangkok ", 0.5, 2.0)]
    model = Mock()
    model.model.is_multilingual = multilingual
    model.transcribe.return_value = (segments, SimpleNamespace(language="he"))
    factory = Mock(return_value=model)
    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=factory, __version__="test")
    )
    return factory, model


def test_inference_preserves_language_uses_cpu_and_local_files_only(settings, monkeypatch):
    factory, model = fake_engine(monkeypatch)
    result = recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))
    assert result.evidence[0].text == "\u05e9\u05dc\u05d5\u05dd Bangkok"
    assert result.evidence[0].start_seconds == 0.5
    assert result.evidence[0].end_seconds == 2.0
    factory.assert_called_once_with(
        settings.model,
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        num_workers=1,
        local_files_only=True,
    )
    assert model.transcribe.call_args.kwargs["task"] == "transcribe"
    assert model.transcribe.call_args.kwargs["language"] == "he"
    assert model.transcribe.call_args.kwargs["vad_filter"] is True


def test_no_english_only_model_fallback(settings, monkeypatch):
    _, model = fake_engine(monkeypatch, multilingual=False)
    with pytest.raises(ValueError, match="English-only"):
        recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))
    model.transcribe.assert_not_called()


def test_word_alignment_prevents_short_clip_endpoint_overshoot(
    video, settings, tmp_path, monkeypatch
):
    _, model = fake_engine(monkeypatch)

    def transcribe(_path, **options):
        end = 9.8 if options.get("word_timestamps") else 10.4
        return [aligned_segment("last phrase", 8.0, end)], SimpleNamespace(language="he")

    def worker(audio, _directory, settings):
        return recognize(SpeechWorkerRequest(audio_path=str(audio), settings=settings))

    model.transcribe.side_effect = transcribe
    monkeypatch.setattr(
        "reels_to_text.speech._extract_audio", Mock(return_value=tmp_path / "audio.wav")
    )
    monkeypatch.setattr("reels_to_text.speech._recognize", worker)
    result = transcribe_video(video, tmp_path / "run", settings=settings)
    assert result.status == "transcribed"
    assert result.evidence[0].text == "last phrase"
    assert result.evidence[0].start_seconds == 8.0
    assert result.evidence[0].end_seconds == 9.8


@pytest.mark.parametrize(
    "words,expected",
    [
        (
            [(" Harbor Cafe.", 0.2, 1.0), (" Cedar Coffee", 1.0, 2.0)],
            [(0.2, 1.0, "Harbor Cafe."), (1.0, 2.0, "Cedar Coffee")],
        ),
        (
            [
                (" \u05e9\u05dc\u05d5\u05dd", 0.2, 1.0),
                (" River Cafe", 1.0, 4.0),
                (" next", 4.0, 4.5),
            ],
            [(0.2, 4.0, "\u05e9\u05dc\u05d5\u05dd River Cafe"), (4.0, 4.5, "next")],
        ),
        (
            [(" First cafe", 0.2, 1.0), (" Next cafe", 2.0, 3.0)],
            [(0.2, 1.0, "First cafe"), (2.0, 3.0, "Next cafe")],
        ),
        (
            [(" Longword", 0.2, 5.2)],
            [(0.2, 5.2, "Longword")],
        ),
    ],
)
def test_speech_passages_preserve_words_and_use_real_word_boundaries(
    words, expected, settings, monkeypatch
):
    settings.evidence_matching = True
    text = "".join(word[0] for word in words)
    segments = [
        aligned_segment(text, 0.0, 6.0, words),
        aligned_segment(" Last cafe", 7.0, 8.0),
    ]
    fake_engine(monkeypatch, segments=segments)
    result = recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))
    expected = [*expected, (7.0, 8.0, "Last cafe")]
    assert [
        (item.start_seconds, item.end_seconds, item.text) for item in result.evidence
    ] == expected
    assert [item.id for item in result.evidence] == [
        f"speech-{number:03d}" for number in range(1, len(expected) + 1)
    ]
    assert " ".join(item.text for item in result.evidence).split() == (text + " Last cafe").split()


@pytest.mark.parametrize(
    "words,message",
    [
        ([], "no aligned words"),
        ([(" Different text", 0.0, 1.0)], "preserve"),
        ([(" First", 2.0, 3.0), (" second", 1.0, 2.0)], "unordered"),
        ([(" First second", 0.0, 7.0)], "outside"),
    ],
)
def test_incomplete_or_invalid_word_alignment_is_an_explicit_failure(
    words, message, settings, monkeypatch
):
    settings.evidence_matching = True
    fake_engine(monkeypatch, segments=[aligned_segment(" First second", 0.0, 6.0, words)])
    with pytest.raises(ValueError, match=message):
        recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))


def test_default_transcription_keeps_coarse_segments_without_word_payload(settings, monkeypatch):
    fake_engine(monkeypatch, segments=[aligned_segment(" First cafe. Second cafe.", 0.0, 10.0, [])])
    result = recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))
    assert [(item.text, item.start_seconds, item.end_seconds) for item in result.evidence] == [
        ("First cafe. Second cafe.", 0.0, 10.0)
    ]


def test_lazy_recognizer_failure_cannot_return_partial_success(settings, monkeypatch):
    def segments():
        yield aligned_segment("speech", 0.0, 1.0)
        raise RuntimeError("Decoder crashed")

    fake_engine(monkeypatch, segments=segments())
    with pytest.raises(RuntimeError, match="Decoder crashed"):
        recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))


def test_missing_speech_dependency_has_setup_diagnostic(settings, monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(RuntimeError, match="optional speech extra"):
        recognize(SpeechWorkerRequest(audio_path="owned audio.wav", settings=settings))


@pytest.mark.parametrize(
    "video_offset,audio_offset,expected_duration", [(0, 0.5, 1.5), (0.5, 0, 0.5)]
)
def test_real_audio_offsets_align_to_first_video_frame(
    video_offset, audio_offset, expected_duration, settings, real_tools, tmp_path, monkeypatch
):
    source = tmp_path / "offset source \u05e1\u05e8\u05d8.mkv"
    real_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-itsoffset",
            str(video_offset),
            "-f",
            "lavfi",
            "-i",
            "color=black:size=16x16:rate=10:duration=2",
            "-itsoffset",
            str(audio_offset),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000:duration=1",
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            "-output_ts_offset",
            "5",
            str(source),
        ],
        stage="audio",
    )
    original = source.read_bytes()
    video = probe_video(source, tools=real_tools)
    monkeypatch.setattr(
        "reels_to_text.speech._recognize",
        Mock(return_value=SpeechWorkerOutput(evidence=[], language="en", engine_version="test")),
    )
    result = transcribe_video(video, tmp_path / "run", settings=settings, tools=real_tools)
    with wave.open(str(result.temporary_audio_path), "rb") as audio:
        assert audio.getnframes() / audio.getframerate() == pytest.approx(
            expected_duration, abs=0.01
        )
        samples = array("h", audio.readframes(audio.getnframes()))
    if audio_offset > video_offset:
        assert not any(samples[: int(0.45 * 16000)])
        assert any(samples[int(0.6 * 16000) :])
    else:
        assert any(samples[: int(0.2 * 16000)])
    assert result.status == "no_speech"
    assert source.read_bytes() == original
