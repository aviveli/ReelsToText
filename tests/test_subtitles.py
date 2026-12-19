import hashlib
import json
from unittest.mock import Mock

import pytest

from reels_to_text.media import MediaStageError, MediaStream, ProbedVideo, probe_video
from reels_to_text.subtitles import collect_subtitles

SRT = "1\n00:00:00,250 --> 00:00:00,750\n\u05e9\u05dc\u05d5\u05dd Bangkok\n"


@pytest.fixture
def video(tmp_path):
    return ProbedVideo(
        tmp_path / "source.mp4",
        2.0,
        0,
        (MediaStream(index=0, codec_type="video", codec_name="h264"),),
    )


def test_absent_tracks_are_not_guessed_from_visible_captions(video):
    tools = Mock()
    result = collect_subtitles(video, tools=tools)
    assert result.embedded.status == "absent"
    assert result.supplied.status == "absent"
    assert result.embedded.evidence == []
    tools.run.assert_not_called()


@pytest.mark.parametrize("extension", [".srt", ".vtt", ".webvtt"])
def test_supplied_utf8_bom_multiline_text_timing_and_identity(extension, video, tmp_path):
    if extension == ".srt":
        content = (SRT + "\n\n \n2\n00:00:01,000 --> 00:00:01,500\nsecond cue").replace(
            "\n", "\r\n"
        )
    else:
        content = (
            "WEBVTT\nKind: captions\n\nNOTE comment\nnot evidence\n\n"
            "STYLE\n::cue { color: lime; }\n\nREGION\nid:main\n\n"
            "cue-id\n00:00.250 --> 00:00.750 align:start position:10%\n"
            "\u05e9\u05dc\u05d5\u05dd Bangkok\nsecond line\n\n"
            "00:00:01.000 --> 00:00:01.500\nAnother cue\n"
        )
    path = tmp_path / f"supplied \u05db\u05ea\u05d5\u05d1\u05d9\u05d5\u05ea{extension}"
    original = b"\xef\xbb\xbf" + content.encode("utf-8")
    path.write_bytes(original)
    result = collect_subtitles(video, supplied_path=path)
    track = result.supplied
    assert track.status == "collected"
    assert track.stream_index is None
    assert track.source.path == str(path.resolve())
    assert track.source.sha256 == hashlib.sha256(original).hexdigest()
    assert track.timestamp_origin_seconds == 0
    first = track.evidence[0]
    assert first.kind == "supplied_subtitle"
    assert first.id == "supplied-subtitle-001"
    assert first.start_seconds == 0.25
    assert first.end_seconds == 0.75
    assert first.text.startswith("\u05e9\u05dc\u05d5\u05dd Bangkok")
    if extension != ".srt":
        assert "\nsecond line" in first.text
    assert len(track.evidence) == 2
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "extension,content",
    [
        (".srt", ""),
        (".srt", "not a subtitle"),
        (".srt", SRT.replace("00:00:00,750", "9" * 400 + ":00:00,000")),
        (".srt", SRT + "\n2\nbad timing\nmust not disappear"),
        (".srt", SRT + "2\n00:00:01,000 --> 00:00:01,500\nmissing cue separator"),
        (".srt", SRT.replace("00:00:00,250", "00:61:00,250")),
        (".srt", SRT.replace("00:00:00,250", "00:00:01,000")),
        (".srt", SRT.replace("00:00:00,750", "00:00:03,000")),
        (".vtt", "00:00.000 --> 00:01.000\nmissing header"),
        (".vtt", "WEBVTT\n00:00.000 --> 00:01.000\nmissing separator"),
        (".vtt", "WEBVTT\n\n00:00.000 --> 00:01.000\ntext\n\nid\nbroken\nnot silently skipped"),
        (".vtt", "WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:900000\n"),
        (".vtt", "WEBVTT\n\n00:00.000 --> 00:01.000 bad-settings\ntext"),
        (".ass", SRT),
    ],
)
def test_explicit_malformed_or_unsupported_supplied_track_fails(
    extension, content, video, tmp_path
):
    path = tmp_path / f"bad{extension}"
    original = content.encode("utf-8")
    path.write_bytes(original)
    tools = Mock()
    with pytest.raises(MediaStageError) as exc:
        collect_subtitles(video, supplied_path=path, tools=tools)
    assert exc.value.stage == "subtitles"
    tools.run.assert_not_called()
    assert path.read_bytes() == original


@pytest.mark.parametrize("kind", ["missing", "directory", "encoding", "unreadable"])
def test_supplied_track_read_errors_are_explicit(kind, video, tmp_path, monkeypatch):
    path = tmp_path / "supplied.srt"
    if kind == "directory":
        path.mkdir()
    elif kind == "encoding":
        path.write_bytes(b"\xff\xfe")
    elif kind == "unreadable":
        path.write_text(SRT, encoding="utf-8")
        monkeypatch.setattr(type(path), "read_bytes", Mock(side_effect=PermissionError("Denied")))
    with pytest.raises(MediaStageError) as exc:
        collect_subtitles(video, supplied_path=path)
    assert exc.value.stage == "subtitles"


def embedded_video(video):
    return ProbedVideo(
        video.path,
        video.duration_seconds,
        video.video_stream_index,
        video.streams
        + (
            MediaStream(index=1, codec_type="subtitle", codec_name="hdmv_pgs_subtitle"),
            MediaStream(index=2, codec_type="subtitle", codec_name="subrip"),
            MediaStream(index=3, codec_type="subtitle", codec_name="ass"),
        ),
    )


def test_first_supported_embedded_track_with_nonzero_clock_and_supplied_kept_separate(
    video, tmp_path
):
    video = embedded_video(video)
    tools = Mock()
    tools.run.side_effect = [
        json.dumps({"frames": [{"best_effort_timestamp_time": "5.0"}]}),
        '{"packets": [{"pts_time": "5.25"}]}',
        SRT,
    ]
    path = tmp_path / "supplied.srt"
    path.write_text(SRT, encoding="utf-8")
    result = collect_subtitles(video, supplied_path=path, tools=tools)
    embedded = result.embedded
    assert embedded.status == "collected"
    assert embedded.stream_index == 2
    assert embedded.codec == "subrip"
    assert embedded.unsupported_stream_indices == [1]
    assert embedded.timestamp_origin_seconds == 5.0
    assert embedded.evidence[0].start_seconds == 0.25
    assert embedded.evidence[0].end_seconds == 0.75
    assert embedded.evidence[0].id == "embedded-subtitle-001"
    assert embedded.evidence[0].kind == "embedded_subtitle"
    assert result.supplied.evidence[0].kind == "supplied_subtitle"
    command = tools.run.call_args.args[1]
    assert command[command.index("-map") + 1] == "0:2"
    assert "-copyts" in command
    assert command[command.index("-itsoffset") + 1] == "-5.0"


def test_bitmap_only_tracks_are_recorded_as_unsupported(video):
    video = ProbedVideo(
        video.path,
        2.0,
        0,
        video.streams + (MediaStream(index=1, codec_type="subtitle", codec_name="dvd_subtitle"),),
    )
    tools = Mock()
    result = collect_subtitles(video, tools=tools)
    assert result.embedded.status == "unsupported"
    assert result.embedded.unsupported_stream_indices == [1]
    tools.run.assert_not_called()


def test_supported_but_empty_embedded_track_is_not_a_failure(video):
    tools = Mock()
    tools.run.side_effect = [
        '{"frames": [{"best_effort_timestamp_time": "0.0"}]}',
        '{"packets": []}',
        "",
    ]
    result = collect_subtitles(embedded_video(video), tools=tools)
    assert result.embedded.status == "empty"
    assert result.embedded.stream_index == 2


def test_embedded_extraction_failure_is_recorded_as_unusable(video):
    tools = Mock()
    tools.run.side_effect = MediaStageError("subtitles", "Cannot decode track")
    result = collect_subtitles(embedded_video(video), tools=tools)
    assert result.embedded.status == "unusable"
    assert result.embedded.failure_reason == "Cannot decode track"
    assert result.supplied.status == "absent"


@pytest.mark.parametrize(
    "packets",
    [
        '{"packets": [{"pts_time": "4.25"}]}',
        '{"packets": [{"pts_time": "nan"}]}',
        '{"packets": [{"pts_time": "unknown"}]}',
        "{}",
    ],
)
def test_invalid_or_pre_video_embedded_track_is_unusable_not_absent(packets, video):
    tools = Mock()
    tools.run.side_effect = [
        '{"frames": [{"best_effort_timestamp_time": "5.0"}]}',
        packets,
    ]
    result = collect_subtitles(embedded_video(video), tools=tools)
    assert result.embedded.status == "unusable"
    assert result.embedded.failure_reason
    assert tools.run.call_count == 2
    assert all(call.args[0] == "ffprobe" for call in tools.run.call_args_list)


@pytest.mark.parametrize(
    "codec,container", [("srt", "mkv"), ("ass", "mkv"), ("mov_text", "mp4"), ("webvtt", "mkv")]
)
def test_real_embedded_tracks_preserve_timing_and_first_track_provenance(
    codec, container, real_tools, tmp_path
):
    first = tmp_path / "first.srt"
    second = tmp_path / "second.srt"
    first.write_text(SRT, encoding="utf-8")
    second.write_text(SRT.replace("Bangkok", "not the selected track"), encoding="utf-8")
    source = tmp_path / f"embedded source.{container}"
    real_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=32x32:rate=10:duration=2",
            "-i",
            str(first),
            "-i",
            str(second),
            "-map",
            "0:v",
            "-map",
            "1:s",
            "-map",
            "2:s",
            "-c:v",
            "mpeg4",
            "-c:s",
            codec,
            str(source),
        ],
        stage="subtitles",
    )
    original = source.read_bytes()
    result = collect_subtitles(probe_video(source, tools=real_tools), tools=real_tools)
    assert result.embedded.stream_index == 1
    assert result.embedded.status == "collected"
    cue = result.embedded.evidence[0]
    assert cue.text == "\u05e9\u05dc\u05d5\u05dd Bangkok"
    assert cue.start_seconds == 0.25
    assert cue.end_seconds == 0.75
    assert source.read_bytes() == original
    assert first.read_text(encoding="utf-8") == SRT


@pytest.mark.parametrize("offset", [5.0, -0.5])
def test_real_nonzero_embedded_origin_and_burned_in_only(offset, real_tools, tmp_path):
    captions = tmp_path / "captions.srt"
    cue_start, cue_end = (0.25, 0.75) if offset >= 0 else (0.75, 1.25)
    caption_text = (
        SRT
        if offset >= 0
        else SRT.replace("00:00:00,250 --> 00:00:00,750", "00:00:00,750 --> 00:00:01,250")
    )
    captions.write_text(caption_text, encoding="utf-8")
    source = tmp_path / "offset captions.mkv"
    real_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=64x64:rate=10:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=mono:sample_rate=8000:duration=3",
            "-i",
            str(captions),
            "-c:v",
            "ffv1",
            "-c:a",
            "pcm_s16le",
            "-c:s",
            "srt",
            "-output_ts_offset",
            str(offset),
            "-avoid_negative_ts",
            "disabled",
            str(source),
        ],
        stage="subtitles",
    )
    result = collect_subtitles(probe_video(source, tools=real_tools), tools=real_tools)
    assert result.embedded.timestamp_origin_seconds == offset
    assert result.embedded.evidence[0].start_seconds == cue_start
    assert result.embedded.evidence[0].end_seconds == cue_end
    burned = tmp_path / "burned-in only.mkv"
    real_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=64x64:rate=10:duration=1",
            "-vf",
            "drawtext=text='MAP':fontcolor=white:fontsize=12",
            "-c:v",
            "ffv1",
            str(burned),
        ],
        stage="subtitles",
    )
    result = collect_subtitles(probe_video(burned, tools=real_tools), tools=real_tools)
    assert result.embedded.status == "absent"
