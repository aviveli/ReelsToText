import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reels_to_text.bundles import RunManifest
from reels_to_text.cli import _extract_run, main
from reels_to_text.media import MediaStageError, MediaTools, ProbedVideo
from reels_to_text.models import EvidenceBundle, FrameEvidence
from reels_to_text.speech import TranscriptionResult
from reels_to_text.subtitles import SubtitleCollection, SubtitleTrackResult


def test_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])

    assert exc.value.code == 0
    assert "local short videos" in capsys.readouterr().out


def test_no_arguments_displays_usage(capsys):
    assert main([]) == 0
    assert "usage: reels-to-text" in capsys.readouterr().out


def test_probe_command(monkeypatch, tmp_path, capsys):
    source = tmp_path / "local video.mp4"

    def probe(path, *, tools):
        assert path == source
        assert str(tools.ffmpeg) == "custom-ffmpeg"
        assert str(tools.ffprobe) == "custom-ffprobe"
        assert tools.timeout_seconds == 5
        return ProbedVideo(source, 180, 0, ())

    monkeypatch.setattr("reels_to_text.cli.probe_video", probe)
    assert (
        main(
            [
                "probe",
                str(source),
                "--ffmpeg",
                "custom-ffmpeg",
                "--ffprobe",
                "custom-ffprobe",
                "--media-timeout",
                "5",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "duration=180s; audio=absent" in output
    assert "no evidence or recommendations have been extracted" in output


def test_probe_failure_is_not_reported_as_success(monkeypatch, capsys):
    def probe(*args, **kwargs):
        raise MediaStageError("probe", "Video exceeds the 180-second limit.")

    monkeypatch.setattr("reels_to_text.cli.probe_video", probe)
    assert main(["probe", "video.mp4"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failed at probe:" in output.err


@pytest.mark.parametrize("timeout", ["0", "-1", "nan", "inf", "invalid"])
def test_probe_rejects_invalid_timeout(timeout, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["probe", "video.mp4", "--media-timeout", timeout])
    assert exc.value.code == 2
    assert "finite and positive" in capsys.readouterr().err


def test_sample_frames_command_passes_settings(monkeypatch, tmp_path, capsys):
    video = ProbedVideo(tmp_path / "source.mp4", 10, 0, ())
    monkeypatch.setattr("reels_to_text.cli.probe_video", lambda *args, **kwargs: video)

    def sample(probed, output, *, tools, settings):
        assert probed is video
        assert output == tmp_path
        assert settings.interval_seconds == 2
        assert settings.max_frames == 10
        assert settings.max_edge == 640
        return [
            FrameEvidence(
                id="frame-001", kind="frame", timestamp_seconds=0.0, path=r"frames\frame-001.jpg"
            )
        ]

    monkeypatch.setattr("reels_to_text.cli.sample_frames", sample)
    assert (
        main(
            [
                "sample-frames",
                str(video.path),
                "--output",
                str(tmp_path),
                "--interval",
                "2",
                "--max-frames",
                "10",
                "--max-edge",
                "640",
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "Saved 1 frames" in output
    assert "frame-001: 0.000000s" in output
    assert "can miss brief visual content" in output


@pytest.mark.parametrize(
    "arguments",
    [
        ["--interval", "0"],
        ["--interval", "nan"],
        ["--interval", "inf"],
        ["--max-frames", "1"],
        ["--max-frames", "41"],
        ["--max-edge", "1"],
    ],
)
def test_invalid_sampling_settings_fail_before_probe(arguments, monkeypatch, tmp_path):
    def probe(*args, **kwargs):
        pytest.fail("Invalid settings must be rejected before media processing.")

    monkeypatch.setattr("reels_to_text.cli.probe_video", probe)
    with pytest.raises(SystemExit) as exc:
        main(["sample-frames", "video.mp4", "--output", str(tmp_path), *arguments])
    assert exc.value.code == 2


def test_sample_frames_failure_has_nonzero_status(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: ProbedVideo(tmp_path, 10, 0, ())
    )

    def sample(*args, **kwargs):
        raise MediaStageError("frames", "Cannot read decoded frame timestamps.")

    monkeypatch.setattr("reels_to_text.cli.sample_frames", sample)
    assert main(["sample-frames", "video.mp4", "--output", str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failed at frames:" in output.err


def test_transcribe_command_json_and_settings(monkeypatch, tmp_path, capsys):
    video = ProbedVideo(tmp_path / "source.mp4", 10, 0, ())
    monkeypatch.setattr("reels_to_text.cli.probe_video", lambda *args, **kwargs: video)

    def transcribe(probed, output, *, settings, tools):
        assert probed is video
        assert output == tmp_path
        assert settings.model == "local model"
        assert settings.language == "he"
        assert settings.timeout_seconds == 12
        assert settings.cpu_threads == 2
        return TranscriptionResult(
            status="no_audio", evidence=[], settings=settings, elapsed_seconds=0.0
        )

    monkeypatch.setattr("reels_to_text.cli.transcribe_video", transcribe)
    assert (
        main(
            [
                "transcribe",
                str(video.path),
                "--output",
                str(tmp_path),
                "--model",
                "local model",
                "--language",
                "he",
                "--cpu-threads",
                "2",
                "--transcription-timeout",
                "12",
                "--json",
            ]
        )
        == 0
    )
    assert '"status": "no_audio"' in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments",
    [
        ["--language", "invalid"],
        ["--cpu-threads", "0"],
        ["--transcription-timeout", "nan"],
    ],
)
def test_invalid_transcription_settings_fail_before_probe(arguments, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: pytest.fail("Must not probe.")
    )
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "transcribe",
                "source.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local model",
                *arguments,
            ]
        )
    assert exc.value.code == 2


def test_transcription_failure_is_nonzero_and_never_no_speech(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: ProbedVideo(tmp_path, 10, 0, ())
    )

    def transcribe(*args, **kwargs):
        raise MediaStageError("transcription", "Recognizer failed; temporary media remains.")

    monkeypatch.setattr("reels_to_text.cli.transcribe_video", transcribe)
    assert (
        main(
            [
                "transcribe",
                "source.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local model",
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert not output.out
    assert "failed at transcription:" in output.err


@pytest.mark.parametrize("as_json", [True, False])
def test_collect_subtitles_command_preserves_separate_sources(
    as_json, monkeypatch, tmp_path, capsys
):
    video = ProbedVideo(tmp_path / "source.mp4", 10, 0, ())
    monkeypatch.setattr("reels_to_text.cli.probe_video", lambda *args, **kwargs: video)
    supplied = tmp_path / "subtitles.srt"

    def collect(probed, *, supplied_path, tools):
        assert probed is video
        assert supplied_path == supplied
        return SubtitleCollection(
            embedded=SubtitleTrackResult(status="absent"),
            supplied=SubtitleTrackResult(status="empty"),
        )

    monkeypatch.setattr("reels_to_text.cli.collect_subtitles", collect)
    assert (
        main(
            [
                "collect-subtitles",
                str(video.path),
                "--subtitles",
                str(supplied),
                *(["--json"] if as_json else []),
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert ('"status": "absent"' if as_json else "Embedded subtitles: absent") in output
    assert ('"status": "empty"' if as_json else "Supplied subtitles: empty") in output


def test_invalid_supplied_subtitles_have_nonzero_status(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: ProbedVideo(tmp_path, 10, 0, ())
    )

    def collect(*args, **kwargs):
        raise MediaStageError("subtitles", "Invalid subtitle cue.")

    monkeypatch.setattr("reels_to_text.cli.collect_subtitles", collect)
    assert main(["collect-subtitles", "source.mp4", "--subtitles", "bad.srt"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failed at subtitles:" in output.err


def test_deterministic_multimodal_cli_binds_explicit_zakira_pair(monkeypatch, tmp_path, capsys):
    captured = {}

    def collect(*args, **kwargs):
        captured.update(kwargs)
        return tmp_path / "run"

    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    assert (
        main(
            [
                "collect-evidence",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--frame-mode",
                "multimodal",
                "--max-frames",
                "30",
                "--max-edge",
                "640",
                "--zakira-executable",
                "zakira.exe",
                "--zakira-ffmpeg",
                "ffmpeg8.exe",
                "--zakira-ffprobe",
                "ffprobe8.exe",
            ]
        )
        == 0
    )
    assert captured["frame_mode"] == "multimodal"
    assert captured["zakira_settings"].executable == "zakira.exe"
    assert captured["zakira_settings"].ffmpeg == "ffmpeg8.exe"
    assert captured["zakira_settings"].ffprobe == "ffprobe8.exe"
    assert captured["zakira_settings"].max_frames == 30
    assert captured["zakira_settings"].max_edge == 640
    assert "Evidence bundle saved at" in capsys.readouterr().out


def test_targeted_extract_uses_no_full_frame_sampling(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    captured = {}
    monkeypatch.setattr(
        "reels_to_text.cli.collect_evidence",
        lambda *args, **kwargs: captured.update(kwargs) or tmp_path / "run",
    )
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", lambda *args, **kwargs: 0)
    assert (
        main(
            [
                "extract",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(home),
                "--evidence-scope",
                "targeted",
            ]
        )
        == 0
    )
    assert captured["frame_mode"] == "none"


def test_extract_defaults_to_targeted_text_first_collection(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    captured = {}
    monkeypatch.setattr(
        "reels_to_text.cli.collect_evidence",
        lambda *args, **kwargs: captured.update(kwargs) or tmp_path / "run",
    )
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", lambda *args, **kwargs: 0)
    assert (
        main(
            [
                "extract",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(home),
            ]
        )
        == 0
    )
    assert captured["frame_mode"] == "none"


def test_extract_defaults_use_project_paths_and_portable_ffmpeg(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    portable = Path(".tools/ffmpeg/ffmpeg-9.0.2-essentials_build/bin")
    portable.mkdir(parents=True)
    (portable / "ffmpeg.exe").touch()
    (portable / "ffprobe.exe").touch()
    collector = Mock(return_value=tmp_path / "run")
    interpreter = Mock(return_value=0)
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collector)
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", interpreter)

    assert main(["extract", "local video.mp4"]) == 0

    assert collector.call_args.args == (Path("local video.mp4"), Path(".tools/runs"))
    assert Path(collector.call_args.kwargs["speech_settings"].model) == Path(
        ".tools/speech-models/ivrit-turbo"
    )
    assert collector.call_args.kwargs["tools"].ffmpeg == portable / "ffmpeg.exe"
    assert collector.call_args.kwargs["tools"].ffprobe == portable / "ffprobe.exe"
    assert Path(interpreter.call_args.args[2].home) == Path(".tools/copilot-home")


@pytest.mark.parametrize(
    ("source", "canonical", "platform", "share", "provider_description"),
    [
        (
            "https://instagram.com/reel/ABC_123/?igsh=x",
            "https://www.instagram.com/reel/ABC_123/",
            "Instagram",
            None,
            True,
        ),
        (
            "https://vt.tiktok.com/Demo123/?utm_source=app",
            "https://www.tiktok.com/@demo/video/1234567890123456789",
            "TikTok",
            "https://vt.tiktok.com/Demo123/",
            True,
        ),
        (
            "https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true&ref=app",
            "https://www.facebook.com/reel/1234567890/",
            "Facebook",
            "https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true",
            False,
        ),
    ],
)
def test_extract_routes_supported_social_links(
    source,
    canonical,
    platform,
    share,
    provider_description,
    monkeypatch,
    tmp_path,
    capsys,
):
    video = tmp_path / "video.mp4"
    title = tmp_path / "video.description"
    resolve = Mock(return_value=canonical)
    download = Mock(return_value=(video, title if provider_description else None))
    collect = Mock(return_value=tmp_path / "run")
    interpret = Mock(return_value=0)
    if share is not None:
        monkeypatch.setattr("reels_to_text.cli.resolve_social_video_url", resolve)
    monkeypatch.setattr("reels_to_text.cli.download_social_video", download)
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", interpret)
    args = [
        "extract",
        source,
        "--output",
        str(tmp_path),
        "--model",
        "local-model",
        "--copilot-home",
        str(tmp_path),
    ]

    assert main(args) == 0

    if share is not None:
        resolve.assert_called_once_with(share)
    download.assert_called_once_with(canonical, tmp_path, use_provider_description=True)
    assert collect.call_args.args == (video, tmp_path)
    assert collect.call_args.kwargs["source_url"] == canonical
    assert collect.call_args.kwargs["description_origin"] == (
        "soclip" if provider_description else "user_supplied"
    )
    assert collect.call_args.kwargs["description_file"] == (title if provider_description else None)
    assert interpret.call_args.kwargs["downloaded_platform"] == platform
    assert "sending its direct video URL to SoClip" in capsys.readouterr().err


def test_local_extract_with_source_url_does_not_acquire(monkeypatch, tmp_path, capsys):
    video = tmp_path / "local.mp4"
    download = Mock(side_effect=AssertionError("Local input must not use SoClip."))
    resolve = Mock(side_effect=AssertionError("Provenance is not permission to fetch."))
    collect = Mock(return_value=tmp_path / "run")
    monkeypatch.setattr("reels_to_text.cli.download_social_video", download)
    monkeypatch.setattr("reels_to_text.cli.resolve_social_video_url", resolve)
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", lambda *_args, **_kwargs: 0)

    assert (
        main(
            [
                "extract",
                str(video),
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(tmp_path),
                "--source-url",
                "https://example.invalid/reel/provenance",
            ]
        )
        == 0
    )

    assert collect.call_args.args == (video, tmp_path)
    assert collect.call_args.kwargs["source_url"] == "https://example.invalid/reel/provenance"
    assert collect.call_args.kwargs["description_origin"] == "user_supplied"
    assert "Remote download:" not in capsys.readouterr().err
    download.assert_not_called()
    resolve.assert_not_called()


def test_extract_user_description_overrides_provider_title(monkeypatch, tmp_path):
    description = tmp_path / "supplied.txt"
    video = tmp_path / "video.mp4"
    download = Mock(return_value=(video, None))
    collect = Mock(return_value=tmp_path / "run")
    monkeypatch.setattr("reels_to_text.cli.download_social_video", download)
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=None)
    )
    monkeypatch.setattr("reels_to_text.cli._extract_run", lambda *_args, **_kwargs: 0)

    assert (
        main(
            [
                "extract",
                "https://instagram.com/reel/ABC_123/",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(tmp_path),
                "--description-file",
                str(description),
            ]
        )
        == 0
    )

    download.assert_called_once_with(
        "https://www.instagram.com/reel/ABC_123/",
        tmp_path,
        use_provider_description=False,
    )
    assert collect.call_args.kwargs["description_file"] == description
    assert collect.call_args.kwargs["description_origin"] == "user_supplied"


def test_extract_rejects_unsupported_social_url_before_download(monkeypatch, tmp_path):
    download = Mock(side_effect=AssertionError("Unsupported URLs cannot start acquisition."))
    monkeypatch.setattr("reels_to_text.cli.download_social_video", download)
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "extract",
                "https://example.com/video/1",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(tmp_path),
            ]
        )
    assert exc.value.code == 2
    download.assert_not_called()


def test_failed_share_resolution_does_not_call_soclip(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.resolve_social_video_url",
        Mock(side_effect=MediaStageError("download", "Share link could not be resolved.")),
    )
    download = Mock(side_effect=AssertionError("Unresolved shares cannot use SoClip."))
    monkeypatch.setattr("reels_to_text.cli.download_social_video", download)
    assert (
        main(
            [
                "extract",
                "https://vt.tiktok.com/Demo123/",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(tmp_path),
            ]
        )
        == 1
    )
    assert "Share link could not be resolved." in capsys.readouterr().err
    download.assert_not_called()


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("Instagram", "The input Instagram URL was sent to SoClip for download"),
        ("TikTok", "The input TikTok URL was sent to SoClip for download"),
        ("Facebook", "The input Facebook URL was sent to SoClip for download"),
        (None, "Source URLs and links are not fetched."),
    ],
)
def test_extract_discloses_source_url_access(platform, expected, monkeypatch, tmp_path, capsys):
    async def extract(*_args, **_kwargs):
        return SimpleNamespace(
            reply_he="",
            attempt_directory=tmp_path,
            cleanup_errors=[],
            operational_errors=[],
        )

    monkeypatch.setattr("reels_to_text.cli.extract_bundle", extract)
    assert (
        _extract_run(
            tmp_path,
            tmp_path / "video.mp4",
            None,
            None,
            "targeted",
            MediaTools(),
            downloaded_platform=platform,
        )
        == 0
    )
    assert expected in capsys.readouterr().err


def test_targeted_extract_rejects_interval_sampling(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "reels_to_text.cli.collect_evidence",
        lambda *_args, **_kwargs: pytest.fail("No frame collection should start."),
    )
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "extract",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--copilot-home",
                str(tmp_path),
                "--evidence-scope",
                "targeted",
                "--frame-mode",
                "interval",
            ]
        )
    assert exc.value.code == 2


def test_zakira_executable_overrides_require_multimodal_mode(tmp_path):
    with pytest.raises(SystemExit):
        main(
            [
                "collect-evidence",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
                "--zakira-executable",
                "zakira.exe",
            ]
        )


def test_collection_cli_reports_embedded_subtitle_failure_and_fallback(
    monkeypatch, tmp_path, capsys
):
    collection = SimpleNamespace(
        embedded_subtitles=SimpleNamespace(
            status="unusable", failure_reason="Cannot decode track."
        ),
        speech=SimpleNamespace(routing_reason="captions_unusable"),
    )
    monkeypatch.setattr("reels_to_text.cli.collect_evidence", Mock(return_value=tmp_path / "run"))
    monkeypatch.setattr(
        "reels_to_text.cli.load_manifest", lambda _run: SimpleNamespace(collection=collection)
    )
    assert (
        main(
            [
                "collect-evidence",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-model",
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert "Evidence bundle saved at" in output.out
    assert "Embedded subtitles were unusable" in output.err
    assert "speech routing=captions_unusable" in output.err


@pytest.mark.parametrize("as_json", [True, False])
def test_collect_description_command_preserves_untimed_text_and_url(
    as_json, monkeypatch, tmp_path, capsys
):
    video = ProbedVideo(tmp_path / "source.mp4", 10, 0, ())
    monkeypatch.setattr("reels_to_text.cli.probe_video", lambda *args, **kwargs: video)
    source = tmp_path / "post.txt"
    text = "\u05de\u05e7\u05d5\u05dd \u05de\u05d5\u05de\u05dc\u05e5 Bangkok"
    source.write_text(text, encoding="utf-8")
    assert (
        main(
            [
                "collect-description",
                str(video.path),
                "--description-file",
                str(source),
                "--source-url",
                "https://example.invalid/reel/source",
                *(["--json"] if as_json else []),
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    if as_json:
        data = json.loads(output)
        assert data["status"] == "collected"
        item = data["evidence"][0]
        assert item["text"] == text
        assert item["source"]["url"] == "https://example.invalid/reel/source"
        assert not any("timestamp" in key or "seconds" in key for key in item)
    else:
        assert "Post description: collected" in output
        assert "untimed user-supplied text" in output
        assert "not verified against a live post" in output
        assert text in output
    assert source.read_text(encoding="utf-8") == text


def test_omitted_description_is_valid_cli_input(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: ProbedVideo(tmp_path, 10, 0, ())
    )
    assert (
        main(
            [
                "collect-description",
                "source.mp4",
                "--source-url",
                "https://example.invalid/",
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {"status": "absent", "evidence": []}


def test_invalid_description_is_nonzero_and_never_reported_as_absent(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "reels_to_text.cli.probe_video", lambda *args, **kwargs: ProbedVideo(tmp_path, 10, 0, ())
    )
    source = tmp_path / "invalid.txt"
    source.write_bytes(b"\xff")
    assert main(["collect-description", "source.mp4", "--description-file", str(source)]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failed at description:" in output.err
    assert source.read_bytes() == b"\xff"


def test_extract_rejects_bad_profile_before_collection(monkeypatch, tmp_path, capsys):
    def never_collect(*args, **kwargs):
        pytest.fail("Invalid profiles must not start media processing.")

    monkeypatch.setattr("reels_to_text.cli.collect_evidence", never_collect)
    assert (
        main(
            [
                "extract",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-speech-model",
                "--copilot-home",
                str(tmp_path),
                "--profile",
                str(tmp_path / "missing-profile.json"),
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert not output.out
    assert "Profile selection failed" in output.err


def test_reinterpret_load_failure_is_nonzero_without_starting_provider(
    monkeypatch, tmp_path, capsys
):
    def never_start(*args, **kwargs):
        pytest.fail("An invalid retained bundle must not start Copilot.")

    monkeypatch.setattr("reels_to_text.extraction.CopilotInterpreter", never_start)
    assert main(["reinterpret", str(tmp_path), "--copilot-home", str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "Evidence loading failed at storage:" in output.err
    assert "Result and replies saved" not in output.err


@pytest.mark.parametrize(
    ("arguments", "expected_scope"),
    [
        ([], None),
        (["--evidence-scope", "targeted"], "targeted"),
        (["--evidence-scope", "text-only"], "text-only"),
        (["--evidence-scope", "multimodal"], "multimodal"),
    ],
)
def test_reinterpret_cli_passes_selected_evidence_scope(
    arguments, expected_scope, monkeypatch, tmp_path
):
    home = tmp_path / "home"
    home.mkdir()
    captured = {}

    def report(run, settings, profile, evidence_scope=None):
        captured.update(run=run, settings=settings, profile=profile, scope=evidence_scope)
        return 0

    monkeypatch.setattr("reels_to_text.cli._interpret_run", report)
    assert (
        main(
            [
                "reinterpret",
                str(tmp_path / "bundle"),
                "--copilot-home",
                str(home),
                *arguments,
            ]
        )
        == 0
    )
    assert captured["scope"] == expected_scope


@pytest.mark.parametrize(
    ("stored_scope", "override", "expected_scope", "images_disclosed"),
    [
        ("targeted", None, "targeted", False),
        ("text-only", None, "text-only", False),
        ("text-supported", None, "text-supported", False),
        ("multimodal", None, "multimodal", True),
        ("multimodal", "targeted", "targeted", False),
        (None, None, None, True),
    ],
)
def test_reinterpret_disclosure_matches_effective_scope(
    stored_scope, override, expected_scope, images_disclosed, tmp_path, capsys, monkeypatch
):
    run = tmp_path / "run"
    run.mkdir()
    bundle = EvidenceBundle(
        schema_version=2,
        source={"path": "local.mp4", "sha256": "a" * 64},
        duration_seconds=1,
        evidence=[],
    )
    manifest = RunManifest(bundle=bundle, evidence_scope=stored_scope)
    (run / "manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    actual_scopes = []

    async def reinterpret(_run, *, evidence_scope, **_kwargs):
        actual_scopes.append(evidence_scope)
        return SimpleNamespace()

    monkeypatch.setattr("reels_to_text.cli.reinterpret_bundle", reinterpret)
    monkeypatch.setattr("reels_to_text.cli._report_saved_reply", lambda _output: 0)
    arguments = ["--evidence-scope", override] if override else []

    assert (
        main(
            [
                "reinterpret",
                str(run),
                "--copilot-home",
                str(home),
                *arguments,
            ]
        )
        == 0
    )
    assert actual_scopes == [expected_scope]
    disclosure = capsys.readouterr().err
    assert ("can send contact sheets of retained" in disclosure) is images_disclosed


def test_extract_collection_failure_does_not_start_interpretation(monkeypatch, tmp_path, capsys):
    def fail_collection(*args, **kwargs):
        raise MediaStageError("transcription", f"Failed; run remains at {tmp_path}.")

    async def never_interpret(*args, **kwargs):
        pytest.fail("Failed evidence collection must not start interpretation.")

    monkeypatch.setattr("reels_to_text.cli.collect_evidence", fail_collection)
    monkeypatch.setattr("reels_to_text.cli.reinterpret_bundle", never_interpret)
    assert (
        main(
            [
                "extract",
                "video.mp4",
                "--output",
                str(tmp_path),
                "--model",
                "local-speech-model",
                "--copilot-home",
                str(tmp_path),
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert not output.out
    assert "failed at transcription:" in output.err
    assert str(tmp_path) in output.err
