import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.media import MediaStageError, MediaTools, probe_video


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "my \u05e1\u05e8\u05d8.mp4"
    path.write_bytes(b"synthetic mocked input")
    return path


def metadata(duration="10.0", *, streams=None):
    return json.dumps(
        {
            "format": {} if duration is None else {"duration": duration},
            "streams": (
                [{"index": 0, "codec_type": "video", "codec_name": "h264"}]
                if streams is None
                else streams
            ),
        }
    )


def mock_process(monkeypatch, output):
    runner = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=output, stderr=""))
    monkeypatch.setattr("reels_to_text.media.subprocess.run", runner)
    return runner


@pytest.mark.parametrize("kind", ["missing", "directory", "empty", "unreadable"])
def test_invalid_local_input_stops_before_subprocess(kind, tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    if kind == "directory":
        source.mkdir()
    elif kind in ("empty", "unreadable"):
        source.write_bytes(b"" if kind == "empty" else b"video")
    if kind == "unreadable":
        monkeypatch.setattr(Path, "open", Mock(side_effect=PermissionError("Access denied")))
    runner = mock_process(monkeypatch, metadata())
    with pytest.raises(MediaStageError) as exc:
        probe_video(source)
    assert exc.value.stage == "input"
    runner.assert_not_called()


def test_invalid_path_is_an_input_error():
    with pytest.raises(MediaStageError) as exc:
        probe_video("invalid\x00path.mp4")
    assert exc.value.stage == "input"


@pytest.mark.parametrize("duration", ["0", "-1", "nan", "inf", "-inf", "N/A", "180.001", None])
def test_invalid_duration_stops_before_decode_or_models(duration, source, monkeypatch):
    runner = mock_process(monkeypatch, metadata(duration))
    with pytest.raises(MediaStageError) as exc:
        probe_video(source)
    assert exc.value.stage == "probe"
    assert runner.call_count == 1
    assert runner.call_args.args[0][0] == "ffprobe"


def test_boundary_and_unicode_path_use_checked_bounded_commands(source, monkeypatch):
    runner = mock_process(monkeypatch, metadata("180"))
    tools = MediaTools(ffmpeg="custom ffmpeg", ffprobe="custom ffprobe", timeout_seconds=7)
    video = probe_video(source, tools=tools)
    assert video.duration_seconds == 180
    assert video.path == source.resolve()
    assert not video.has_audio
    assert runner.call_count == 2
    for call, executable in zip(
        runner.call_args_list, ("custom ffprobe", "custom ffmpeg"), strict=True
    ):
        command = call.args[0]
        assert command[0] == executable
        assert str(source.resolve()) in command
        assert call.kwargs["check"] is True
        assert call.kwargs["timeout"] == 7
        assert call.kwargs["shell"] is False
        assert call.kwargs["stdin"] == subprocess.DEVNULL
    assert "-xerror" in runner.call_args.args[0]
    assert "-t" not in runner.call_args.args[0]


@pytest.mark.parametrize(
    "output",
    ["not json", "{}", '{"format": {}, "streams": null}', metadata(streams=[])],
)
def test_bad_probe_metadata_is_an_explicit_failure(output, source, monkeypatch):
    runner = mock_process(monkeypatch, output)
    with pytest.raises(MediaStageError) as exc:
        probe_video(source)
    assert exc.value.stage == "probe"
    assert runner.call_count == 1


def test_attached_cover_is_not_a_video(source, monkeypatch):
    mock_process(
        monkeypatch,
        metadata(
            streams=[
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "mjpeg",
                    "disposition": {"attached_pic": 1},
                },
                {"index": 1, "codec_type": "audio", "codec_name": "aac"},
            ]
        ),
    )
    with pytest.raises(MediaStageError, match="no decodable video"):
        probe_video(source)


def test_stream_duration_fallback_and_audio_mapping(source, monkeypatch):
    runner = mock_process(
        monkeypatch,
        metadata(
            None,
            streams=[
                {"index": 2, "codec_type": "video", "codec_name": "h264", "duration": "4.5"},
                {"index": 3, "codec_type": "audio", "codec_name": "aac"},
                {"index": 4, "codec_type": "subtitle", "codec_name": "subrip"},
            ],
        ),
    )
    video = probe_video(source)
    assert video.duration_seconds == 4.5
    assert video.has_audio
    assert video.video_stream_index == 2
    assert video.streams[-1].codec_type == "subtitle"
    command = runner.call_args.args[0]
    assert command[command.index("-map") :] == ["-map", "0:2", "-map", "0:3", "-f", "null", "-"]


def test_long_video_stream_cannot_hide_behind_short_format_duration(source, monkeypatch):
    runner = mock_process(
        monkeypatch,
        metadata(
            "10",
            streams=[{"index": 0, "codec_type": "video", "codec_name": "h264", "duration": "181"}],
        ),
    )
    with pytest.raises(MediaStageError, match="180-second limit"):
        probe_video(source)
    assert runner.call_count == 1


@pytest.mark.parametrize("stage", ["probe", "decode"])
@pytest.mark.parametrize("failure", ["missing", "permission", "timeout", "exit"])
def test_subprocess_failures_preserve_stage(stage, failure, source, monkeypatch):
    errors = {
        "missing": FileNotFoundError("Tool missing"),
        "permission": PermissionError("Cannot execute"),
        "timeout": subprocess.TimeoutExpired("tool", 2),
        "exit": subprocess.CalledProcessError(1, "tool", stderr="Corrupt input"),
    }
    runner = mock_process(monkeypatch, metadata())
    runner.side_effect = (
        [errors[failure]]
        if stage == "probe"
        else [subprocess.CompletedProcess([], 0, stdout=metadata()), errors[failure]]
    )
    with pytest.raises(MediaStageError) as exc:
        probe_video(source)
    assert exc.value.stage == stage
    if failure == "exit":
        assert "Corrupt input" in str(exc.value)
    if failure == "timeout":
        assert "timeout" in str(exc.value)


def make_clip(path, tools, duration, *, audio=False):
    command = [
        str(tools.ffmpeg),
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=black:size=16x16:rate=10",
    ]
    if audio:
        command.extend(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000"])
    command.extend(["-t", str(duration), "-c:v", "ffv1"])
    if audio:
        command.extend(["-c:a", "pcm_s16le"])
    subprocess.run(
        [*command, str(path)],
        check=True,
        capture_output=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )


@pytest.mark.parametrize("duration,audio", [(1, False), (1, True), (180, False), (180.1, False)])
def test_real_local_clips(duration, audio, real_tools, tmp_path):
    path = tmp_path / "clip with spaces \u05e1\u05e8\u05d8.mkv"
    make_clip(path, real_tools, duration, audio=audio)
    original = path.read_bytes()
    if duration > 180:
        with pytest.raises(MediaStageError, match="180-second limit"):
            probe_video(path, tools=real_tools)
    else:
        video = probe_video(path, tools=real_tools)
        assert video.duration_seconds == duration
        assert video.has_audio is audio
    assert path.read_bytes() == original


def test_real_invalid_file(real_tools, tmp_path):
    path = tmp_path / "not a video.mp4"
    path.write_text("invalid media", encoding="utf-8")
    with pytest.raises(MediaStageError) as exc:
        probe_video(path, tools=real_tools)
    assert exc.value.stage == "probe"


def test_real_corrupt_packets_fail_decoding(real_tools, tmp_path):
    path = tmp_path / "corrupt.mp4"
    subprocess.run(
        [
            str(real_tools.ffmpeg),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=32x32:rate=10",
            "-t",
            "1",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    data = path.read_bytes()
    marker = data.index(b"mdat")
    payload_end = marker - 4 + int.from_bytes(data[marker - 4 : marker], "big")
    path.write_bytes(data[: marker + 4] + bytes(payload_end - marker - 4) + data[payload_end:])
    with pytest.raises(MediaStageError) as exc:
        probe_video(path, tools=real_tools)
    assert exc.value.stage == "decode"
