import json
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.frames import (
    FrameSamplingSettings,
    TargetedFrameCue,
    TargetedFrameSettings,
    capture_label_scan,
    capture_targeted_frames,
    sample_frames,
)
from reels_to_text.media import MediaStageError, MediaTools, ProbedVideo, probe_video


def timeline(*timestamps):
    return json.dumps(
        {"frames": [{"best_effort_timestamp_time": str(value)} for value in timestamps]}
    )


@pytest.fixture
def fake_sampling(monkeypatch, tmp_path):
    def setup(raw, *, write_images=True):
        def run(tool, arguments, *, stage):
            assert stage == "frames"
            if tool == "ffprobe":
                return raw
            if write_images:
                count = int(arguments[arguments.index("-frames:v") + 1])
                for number in range(1, count + 1):
                    path = Path(arguments[-1].replace("%03d", f"{number:03d}"))
                    path.write_bytes(b"synthetic mocked image")
            return ""

        runner = Mock(side_effect=run)
        monkeypatch.setattr(MediaTools, "run", runner)
        video = ProbedVideo(tmp_path / "source.mp4", 180.0, 2, ())
        return video, tmp_path / "output", runner

    return setup


def test_actual_timestamps_and_duplicate_targets(fake_sampling):
    video, output, runner = fake_sampling(timeline(7, 8.5, 10, 11.5, 13, 14.5, 16, 17.5))
    frames = sample_frames(video, output)
    assert [frame.timestamp_seconds for frame in frames] == [0, 6, 10.5]
    assert [frame.id for frame in frames] == ["frame-001", "frame-002", "frame-003"]
    assert all((output / frame.path).is_file() for frame in frames)
    arguments = runner.call_args.args[1]
    assert arguments[arguments.index("-map") + 1] == "0:2"
    assert arguments[arguments.index("-fps_mode") + 1] == "passthrough"


def test_cap_redistributes_over_whole_timeline(fake_sampling):
    video, output, _ = fake_sampling(timeline(*range(180)))
    frames = sample_frames(video, output, settings=FrameSamplingSettings(interval_seconds=0.01))
    timestamps = [frame.timestamp_seconds for frame in frames]
    assert len(frames) == 40
    assert timestamps[0] == 0
    assert timestamps[-1] == 179
    assert max(b - a for a, b in pairwise(timestamps)) <= 5


@pytest.mark.parametrize(
    "raw",
    [
        "invalid JSON",
        "{}",
        '{"frames": []}',
        '{"frames": [{}]}',
        timeline("N/A"),
        timeline("nan"),
        timeline("inf"),
        timeline(0, 2, 1),
        timeline(0, 181),
    ],
)
def test_bad_timeline_never_creates_images(raw, fake_sampling):
    video, output, runner = fake_sampling(raw)
    with pytest.raises(MediaStageError) as exc:
        sample_frames(video, output)
    assert exc.value.stage == "frames"
    assert runner.call_count == 1
    assert not output.exists()


def test_targeted_capture_uses_actual_frames_near_the_cue(fake_sampling):
    video, output, runner = fake_sampling(timeline(7, 8, 10, 11))
    result = capture_targeted_frames(
        video,
        output,
        [TargetedFrameCue(evidence_id="speech-001", start_seconds=1.8, end_seconds=2.2)],
    )
    assert [frame.timestamp_seconds for frame in result.evidence] == [1, 3]
    assert [
        (item.requested_timestamp_seconds, item.actual_timestamp_seconds)
        for item in result.mappings
    ] == [(1.8, 1), (2.2, 3)]
    assert all(0.8 <= item.actual_timestamp_seconds <= 3.2 for item in result.mappings)
    assert len(list((output / "targeted-frames").iterdir())) == 2
    assert runner.call_count == 2
    arguments = runner.call_args.args[1]
    assert arguments[arguments.index("-map") + 1] == "0:2"
    assert "eq(n\\,1)" in arguments[arguments.index("-vf") + 1]
    assert "eq(n\\,2)" in arguments[arguments.index("-vf") + 1]


def test_targeted_name_capture_samples_nine_frames_across_eight_seconds(fake_sampling):
    video, output, _ = fake_sampling(timeline(*range(12)))
    result = capture_targeted_frames(
        video,
        output,
        [
            TargetedFrameCue(
                evidence_id="speech-001",
                candidate_id="name-001",
                start_seconds=0,
                end_seconds=8,
                interior_samples=list(range(1, 8)),
                name_lookup=True,
            )
        ],
    )
    assert [frame.timestamp_seconds for frame in result.evidence] == list(range(9))
    assert len(result.mappings) == 9


def test_targeted_cue_rejects_interior_samples_outside_its_window():
    with pytest.raises(ValueError, match="inside their cue"):
        TargetedFrameCue(
            evidence_id="speech-001",
            start_seconds=1,
            end_seconds=2,
            interior_samples=[3],
        )


def test_label_scan_samples_whole_timeline_with_a_120_frame_cap(fake_sampling):
    video, output, _ = fake_sampling(timeline(*range(180)))
    result = capture_label_scan(video, output)
    assert len(result.evidence) == 120
    assert result.evidence[0].timestamp_seconds == 0
    assert result.evidence[-1].timestamp_seconds == 179
    assert all(mapping.cue_id == "label-scan" for mapping in result.mappings)
    assert all(mapping.candidate_id is None for mapping in result.mappings)


def test_targeted_capture_maps_frames_to_distinct_gap_candidates(fake_sampling):
    video, output, runner = fake_sampling(timeline(0, 1, 2))
    result = capture_targeted_frames(
        video,
        output,
        [
            TargetedFrameCue(
                evidence_id="speech-001",
                candidate_id="gap-001",
                start_seconds=1,
                end_seconds=1,
            ),
            TargetedFrameCue(
                evidence_id="speech-001",
                candidate_id="gap-002",
                start_seconds=1,
                end_seconds=1,
            ),
        ],
    )
    assert len(result.evidence) == 1
    assert {mapping.candidate_id for mapping in result.mappings} == {"gap-001", "gap-002"}
    assert all(mapping.cue_id == "speech-001" for mapping in result.mappings)
    assert runner.call_count == 2


def test_no_targeted_cues_collects_no_frames_or_timeline(fake_sampling):
    video, output, runner = fake_sampling(timeline(0, 5))
    result = capture_targeted_frames(video, output, [])
    assert result.evidence == []
    assert result.mappings == []
    runner.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize(
    ("cue", "expected_timeline_calls"),
    [
        (TargetedFrameCue(evidence_id="long", start_seconds=1, end_seconds=4.5), 0),
        (TargetedFrameCue(evidence_id="outside", start_seconds=179, end_seconds=181), 0),
    ],
)
def test_invalid_or_unbounded_targeted_windows_fail_before_frame_output(
    cue, expected_timeline_calls, fake_sampling
):
    video, output, runner = fake_sampling(timeline(0, 5, 10))
    with pytest.raises(MediaStageError):
        capture_targeted_frames(video, output, [cue])
    assert runner.call_count == expected_timeline_calls
    assert not (output / "targeted-frames").exists()


def test_targeted_capture_rejects_cues_without_decoded_frames_inside_the_window(fake_sampling):
    video, output, runner = fake_sampling(timeline(0, 10))
    with pytest.raises(MediaStageError, match="No decoded frame"):
        capture_targeted_frames(
            video,
            output,
            [TargetedFrameCue(evidence_id="speech-001", start_seconds=4, end_seconds=5)],
        )
    assert runner.call_count == 1
    assert not (output / "targeted-frames").exists()


def test_targeted_capture_enforces_cue_and_frame_caps(fake_sampling):
    video, output, runner = fake_sampling(timeline(*range(10)))
    too_many_cues = [
        TargetedFrameCue(
            evidence_id=f"speech-{index}", start_seconds=float(index), end_seconds=float(index)
        )
        for index in range(9)
    ]
    with pytest.raises(MediaStageError, match="cue count"):
        capture_targeted_frames(video, output, too_many_cues)
    runner.assert_not_called()
    with pytest.raises(MediaStageError, match="frame limit"):
        capture_targeted_frames(
            video,
            output,
            [TargetedFrameCue(evidence_id="speech-001", start_seconds=1, end_seconds=2)],
            settings=TargetedFrameSettings(max_frames=1),
        )
    assert runner.call_count == 1
    assert not (output / "targeted-frames").exists()


@pytest.mark.parametrize(
    "override",
    [
        {"lead_seconds": 2},
        {"lag_seconds": 2},
        {"max_window_seconds": 6},
        {"name_window_seconds": 9},
        {"max_cues": 9},
        {"max_frames": 73},
        {"label_scan_interval_seconds": 0.1},
        {"max_edge": 1281},
        {"deadline_seconds": 121},
    ],
)
def test_targeted_settings_cannot_raise_host_budgets(override):
    with pytest.raises(ValueError):
        TargetedFrameSettings(**override)


def test_existing_frames_are_never_overwritten(fake_sampling):
    video, output, runner = fake_sampling(timeline(0, 5))
    existing = output / "frames"
    existing.mkdir(parents=True)
    image = existing / "frame-001.jpg"
    image.write_bytes(b"prior retained image")
    with pytest.raises(MediaStageError, match="existing content is preserved"):
        sample_frames(video, output)
    assert image.read_bytes() == b"prior retained image"
    assert runner.call_count == 1


@pytest.mark.parametrize("failure", ["missing", "empty", "ffmpeg", "permission"])
def test_output_failures_are_explicit(failure, fake_sampling, monkeypatch):
    video, output, runner = fake_sampling(timeline(0, 5), write_images=False)
    if failure == "empty":

        def run(tool, arguments, *, stage):
            if tool == "ffprobe":
                return timeline(0)
            Path(arguments[-1].replace("%03d", "001")).touch()
            return ""

        runner.side_effect = run
    elif failure == "ffmpeg":
        runner.side_effect = [timeline(0, 5), MediaStageError("frames", "ffmpeg timed out")]
    elif failure == "permission":
        monkeypatch.setattr(Path, "mkdir", Mock(side_effect=PermissionError("Access denied")))
    with pytest.raises(MediaStageError) as exc:
        sample_frames(video, output)
    assert exc.value.stage == "frames"
    if failure == "ffmpeg":
        assert str(output / "frames") in str(exc.value)
        assert "timed out" in str(exc.value)


@pytest.fixture
def make_sampling_clip(real_tools, tmp_path):
    def make(*, duration=12, rate="2/3", audio=False, video_filter=None):
        path = tmp_path / "local clip \u05e1\u05e8\u05d8.mkv"
        arguments = [
            str(real_tools.ffmpeg),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=black:size=96x48:rate={rate}:duration={duration}",
        ]
        if audio:
            arguments.extend(
                ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=8000:duration={duration}"]
            )
        if video_filter:
            arguments.extend(["-vf", video_filter])
        arguments.extend(["-fps_mode", "passthrough", "-c:v", "ffv1"])
        if audio:
            arguments.extend(["-c:a", "pcm_s16le"])
        subprocess.run(
            [*arguments, str(path)],
            check=True,
            capture_output=True,
            timeout=120,
            stdin=subprocess.DEVNULL,
        )
        return path

    return make


@pytest.fixture
def project_media_tools():
    root = Path(__file__).resolve().parents[1]
    media = root / ".tools" / "ffmpeg" / "ffmpeg-9.0.2-essentials_build" / "bin"
    ffmpeg, ffprobe = media / "ffmpeg.exe", media / "ffprobe.exe"
    if not ffmpeg.is_file() or not ffprobe.is_file():
        pytest.skip("Project-local FFmpeg tools are unavailable.")
    return MediaTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


@pytest.mark.parametrize("audio", [False, True])
def test_real_sampling_is_audio_independent_and_matches_frames(
    audio, make_sampling_clip, real_tools, tmp_path
):
    source = make_sampling_clip(
        audio=audio,
        video_filter=(
            "drawbox=color=red:t=fill:enable='eq(n,0)',"
            "drawbox=color=green:t=fill:enable='eq(n,4)',"
            "drawbox=color=blue:t=fill:enable='eq(n,7)'"
        ),
    )
    original = source.read_bytes()
    video = probe_video(source, tools=real_tools)
    assert video.has_audio is audio
    output = tmp_path / "sample output \u05ea\u05de\u05d5\u05e0\u05d5\u05ea"
    frames = sample_frames(
        video, output, tools=real_tools, settings=FrameSamplingSettings(max_edge=32)
    )
    assert [frame.timestamp_seconds for frame in frames] == [0, 6, 10.5]
    assert len(list((output / "frames").iterdir())) == len(frames)
    for frame, dominant_channel in zip(frames, [0, 1, 2], strict=True):
        decoded = subprocess.run(
            [
                str(real_tools.ffmpeg),
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(output / frame.path),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=120,
        ).stdout
        assert len(decoded) == 32 * 16 * 3
        pixel = decoded[len(decoded) // 2 : len(decoded) // 2 + 3]
        assert pixel[dominant_channel] > 100
        assert all(pixel[channel] < 10 for channel in range(3) if channel != dominant_channel)
    assert source.read_bytes() == original


def test_real_variable_rate_and_nonzero_start(make_sampling_clip, real_tools, tmp_path):
    source = make_sampling_clip(
        rate="2",
        video_filter=("select='eq(n,0)+eq(n,1)+eq(n,11)+eq(n,15)+eq(n,21)',setpts=PTS+7/TB"),
    )
    frames = sample_frames(
        probe_video(source, tools=real_tools), tmp_path / "output", tools=real_tools
    )
    assert [frame.timestamp_seconds for frame in frames] == [0, 5.5, 10.5]


def test_real_targeted_capture_respects_variable_rate_nonzero_start_and_window(
    project_media_tools, tmp_path
):
    source = tmp_path / "targeted vfr source.mkv"
    project_media_tools.run(
        "ffmpeg",
        [
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:size=96x48:rate=2:duration=12",
            "-vf",
            "select='eq(n,0)+eq(n,1)+eq(n,11)+eq(n,15)+eq(n,21)',setpts=PTS+7/TB",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "ffv1",
            str(source),
        ],
        stage="frames",
    )
    video = probe_video(source, tools=project_media_tools)
    result = capture_targeted_frames(
        video,
        tmp_path / "targeted",
        [TargetedFrameCue(evidence_id="speech-001", start_seconds=5, end_seconds=7)],
        tools=project_media_tools,
    )
    assert [frame.timestamp_seconds for frame in result.evidence] == [5.5, 7.5]
    assert [
        (item.requested_timestamp_seconds, item.actual_timestamp_seconds)
        for item in result.mappings
    ] == [(5, 5.5), (7, 7.5)]
    assert all(4 <= item.actual_timestamp_seconds <= 8 for item in result.mappings)
    assert len(list((tmp_path / "targeted" / "targeted-frames").iterdir())) == 2


def test_real_default_coverage_and_configured_cap(make_sampling_clip, real_tools, tmp_path):
    source = make_sampling_clip(duration=180, rate="1")
    video = probe_video(source, tools=real_tools)
    default = sample_frames(video, tmp_path / "default", tools=real_tools)
    assert [frame.timestamp_seconds for frame in default] == [*range(0, 180, 5), 179]
    capped = sample_frames(
        video,
        tmp_path / "capped",
        tools=real_tools,
        settings=FrameSamplingSettings(interval_seconds=1),
    )
    times = [frame.timestamp_seconds for frame in capped]
    assert len(capped) == 40
    assert times[0] == 0 and times[-1] == 179
    assert max(b - a for a, b in pairwise(times)) <= 5


def test_real_single_frame_clip(make_sampling_clip, real_tools, tmp_path):
    source = make_sampling_clip(duration=0.1, rate="10")
    frames = sample_frames(
        probe_video(source, tools=real_tools), tmp_path / "output", tools=real_tools
    )
    assert len(frames) == 1
    assert frames[0].timestamp_seconds == 0


def test_real_sampling_cli(make_sampling_clip, real_tools, tmp_path):
    source = make_sampling_clip(duration=2, rate="2")
    output = tmp_path / "CLI output"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "reels_to_text",
            "sample-frames",
            str(source),
            "--output",
            str(output),
            "--ffmpeg",
            str(real_tools.ffmpeg),
            "--ffprobe",
            str(real_tools.ffprobe),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert "Saved 2 frames" in completed.stdout
    assert "frame-002: 1.500000s" in completed.stdout
    assert "can miss brief visual content" in completed.stdout
    assert len(list((output / "frames").glob("*.jpg"))) == 2
    assert not completed.stderr
