import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from reels_to_text.media import MediaStageError
from reels_to_text.zakira import (
    MAX_JSON_BYTES,
    ZakiraSettings,
    _environment,
    contained_file,
    preflight_zakira,
    run_local,
    verify_binding,
)
from reels_to_text.zakira_import import import_scene_frames


@pytest.fixture
def scene_artifacts(tmp_path, fake_zakira_binding):
    from PIL import Image

    run = tmp_path / "run"
    directory = run / "zakira" / "runs" / "scenes"
    (directory / "frames").mkdir(parents=True)
    staged = run / "temporary-media" / "zakira-input" / "source.mkv"
    request = {
        "mode": "range",
        "rangeStart": "00:00",
        "rangeEnd": "00:03",
        "rangeCount": 41,
        "rangeStrategy": "scene",
        "maxLongEdgePixels": 1280,
        "jpegQuality": 90,
        "computePerceptualHash": False,
    }
    data = {
        "schemaVersion": "0.1",
        "kind": "frame-capture",
        "source": str(staged),
        "runId": "scenes",
        "createdAt": "2026-01-01T00:00:00Z",
        "request": request,
        "frames": [
            {
                "id": f"scene-{number:04d}",
                "path": f"frames/range-scene-{number:04d}.jpg",
                "timestampSeconds": timestamp,
                "timestampLabel": "00:01",
                "perceptualHash": "0000000000000000",
            }
            for number, timestamp in enumerate((0.3, 1.7), start=1)
        ],
        "warnings": [],
    }
    for frame in data["frames"]:
        Image.new("RGB", (32, 32), "red").save(directory / frame["path"], format="JPEG")

    def load():
        (directory / "frame-capture.json").write_text(json.dumps(data), encoding="utf-8")
        return import_scene_frames(
            run / "zakira",
            staged,
            [7.0, 7.3, 8.7, 9.8],
            [0.0, 0.3, 1.7, 2.8],
            7.0,
            3.0,
            fake_zakira_binding.settings,
        )

    return data, directory, load


def test_scene_import_uses_decoded_identity_not_perceptual_similarity(scene_artifacts):
    _, _, load = scene_artifacts
    frames, mappings, warnings = load()
    assert [frame.timestamp_seconds for frame in frames] == [0.3, 1.7]
    assert [mapping.decoded_index for mapping in mappings] == [1, 2]
    assert len({mapping.application_id for mapping in mappings}) == 2
    assert warnings == []


@pytest.mark.parametrize(
    "failure",
    [
        "schema",
        "source",
        "settings",
        "duplicate-id",
        "duplicate-time",
        "unordered",
        "nan",
        "off-timeline",
        "requested-time",
        "absolute",
        "traversal",
        "missing",
        "corrupt",
        "cap-warning",
        "partial",
        "too-many",
        "oversized-json",
        "unknown-field",
    ],
)
def test_import_rejects_bad_or_partial_artifacts(scene_artifacts, failure):
    data, directory, load = scene_artifacts
    if failure == "schema":
        data["schemaVersion"] = "99"
    elif failure == "source":
        data["source"] = "https://example.invalid/reel"
    elif failure == "settings":
        data["request"]["rangeStrategy"] = "interval"
    elif failure == "duplicate-id":
        data["frames"][1]["id"] = data["frames"][0]["id"]
    elif failure == "duplicate-time":
        data["frames"][1]["timestampSeconds"] = 0.3
    elif failure == "unordered":
        data["frames"].reverse()
    elif failure == "nan":
        data["frames"][0]["timestampSeconds"] = float("nan")
    elif failure == "off-timeline":
        data["frames"][0]["timestampSeconds"] = 0.1
    elif failure == "requested-time":
        data["frames"][0]["requestedTimestampSeconds"] = 0.3
    elif failure in {"absolute", "traversal"}:
        data["frames"][0]["path"] = "C:\\outside.jpg" if failure == "absolute" else "../outside.jpg"
    elif failure in {"missing", "corrupt"}:
        image = directory / data["frames"][1]["path"]
        if failure == "missing":
            image.unlink()
        else:
            image.write_bytes(b"not a JPEG")
    elif failure in {"cap-warning", "partial"}:
        data["warnings"] = [
            {
                "code": "FRAME_CAPTURE_SCENE_CAP_REACHED" if failure == "cap-warning" else "ERROR",
                "message": "Private backend diagnostic",
                "severity": "warning",
            }
        ]
    elif failure == "too-many":
        data["frames"] *= 21
    elif failure == "oversized-json":
        data["createdAt"] = "x" * MAX_JSON_BYTES
    else:
        data["unrecognized"] = True
    with pytest.raises((ValueError, OSError)):
        load()


def test_zero_scenes_requires_explicit_absence_and_never_uses_interval(scene_artifacts):
    data, _, load = scene_artifacts
    data["frames"] = []
    with pytest.raises(ValueError, match="absence"):
        load()
    data["warnings"] = [{"code": "FRAME_CAPTURE_NO_FRAMES", "message": "No scene cuts."}]
    assert load()[0] == []


@pytest.mark.parametrize(
    "relative",
    [
        "../outside.jpg",
        "C:\\outside.jpg",
        "\\outside.jpg",
        "frames\\x.jpg:stream",
        "frames\\..\\x.jpg",
        "frames\\x.jpg.",
        "frames\\x.jpg ",
        "frames//x.jpg",
    ],
)
def test_artifact_paths_cannot_escape_or_use_windows_aliases(tmp_path, relative):
    with pytest.raises(ValueError):
        contained_file(tmp_path, relative, limit=100)


def test_linked_artifacts_are_rejected_before_reading(tmp_path):
    original = tmp_path / "image.jpg"
    original.write_bytes(b"private")
    linked = tmp_path / "linked.jpg"
    try:
        linked.hardlink_to(original)
    except OSError:
        pytest.skip("Filesystem does not support hard links.")
    with pytest.raises(ValueError, match="linked"):
        contained_file(tmp_path, "linked.jpg", limit=100)


def test_frame_environment_excludes_credentials_and_external_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-private-token")
    monkeypatch.setenv("ZAKIRA_REPLAY_CONFIG_PATH", "personal-config.json")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "personal-browser")
    environment = _environment(tmp_path, tmp_path / "config.json")
    assert "OPENAI_API_KEY" not in environment
    assert "PLAYWRIGHT_BROWSERS_PATH" not in environment
    assert environment["ZAKIRA_REPLAY_CONFIG_PATH"] == str(tmp_path / "config.json")
    assert environment["HOME"] == str(tmp_path)


def test_preflight_missing_dependency_fails_without_executing(tmp_path, monkeypatch):
    runner = Mock()
    monkeypatch.setattr("reels_to_text.zakira.run_local", runner)
    settings = ZakiraSettings(executable="missing.exe", ffmpeg="missing.exe", ffprobe="missing.exe")
    with pytest.raises(MediaStageError, match="preflight"):
        preflight_zakira(settings)
    runner.assert_not_called()


@pytest.mark.parametrize("kind", ["zakira", "ffmpeg"])
def test_preflight_rejects_unverified_versions_before_media_work(
    fake_zakira_binding, monkeypatch, kind
):
    results = (
        ["Zakira.Replay 0.17.4"]
        if kind == "zakira"
        else ["Zakira.Replay 0.17.2", "ffmpeg version 9.0.2"]
    )
    runner = Mock(side_effect=results)
    monkeypatch.setattr("reels_to_text.zakira.run_local", runner)
    with pytest.raises(MediaStageError, match="preflight"):
        preflight_zakira(fake_zakira_binding.settings)
    assert all(call.args[1] in (["version"], ["-version"]) for call in runner.call_args_list)


@pytest.mark.parametrize("changed", ["executable", "ffmpeg", "ffprobe", "payload", "configuration"])
def test_bound_dependency_and_config_mutation_is_explicit(fake_zakira_binding, changed):
    binding = fake_zakira_binding
    verify_binding(binding)
    if changed == "configuration":
        binding.settings.max_edge = 640
    else:
        path = (
            binding.managed_payload.path if changed == "payload" else getattr(binding, changed).path
        )
        Path(path).write_bytes(b"changed")
    with pytest.raises(MediaStageError, match="changed"):
        verify_binding(binding)


def test_local_command_timeout_is_explicit_and_stops_owned_process(tmp_path):
    with pytest.raises(MediaStageError, match="timed out"):
        run_local(sys.executable, ["-c", "import time; time.sleep(60)"], tmp_path, timeout=0.2)


def test_local_timeout_stops_owned_child_not_just_zakira_parent(tmp_path):
    child_record = tmp_path / "owned-child.pid"
    program = (
        "import pathlib,subprocess,sys,time;"
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
        f"pathlib.Path({str(child_record)!r}).write_text(str(p.pid));"
        "time.sleep(60)"
    )
    with pytest.raises(MediaStageError, match="timed out"):
        run_local(sys.executable, ["-c", program], tmp_path, timeout=1.0)
    pid = int(child_record.read_text())
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x1000, False, pid)
        if handle:
            try:
                status = wintypes.DWORD()
                assert kernel.GetExitCodeProcess(handle, ctypes.byref(status))
                assert status.value != 259
            finally:
                kernel.CloseHandle(handle)
        else:
            assert ctypes.get_last_error() == 87
    else:
        status = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        assert not status or status.startswith("Z")


@pytest.mark.parametrize("bound", ["bytes", "pixels"])
def test_scene_images_are_bounded_before_publication(scene_artifacts, monkeypatch, bound):
    if bound == "bytes":
        monkeypatch.setattr("reels_to_text.zakira_import.MAX_IMAGE_BYTES", 1)
    else:
        monkeypatch.setattr("reels_to_text.zakira_import.MAX_IMAGE_PIXELS", 16)
    with pytest.raises(ValueError):
        scene_artifacts[2]()


def test_worker_frames_require_bound_backend_and_never_use_legacy(
    tmp_path, fake_zakira_binding, monkeypatch
):
    from reels_to_text.agent_worker import CollectionRequest, collect
    from reels_to_text.speech import TranscriptionSettings

    request = CollectionRequest(
        operation="sample_frames",
        source=str(tmp_path / "source.mp4"),
        duration_seconds=3.0,
        video_stream_index=0,
        streams=[],
        run_directory=str(tmp_path),
        ffmpeg="unused",
        ffprobe="unused",
        media_timeout_seconds=10.0,
        speech_settings=TranscriptionSettings(model="synthetic-local"),
    )
    backend = Mock(return_value=object())
    monkeypatch.setattr("reels_to_text.agent_worker.collect_zakira_frames", backend)
    with pytest.raises(MediaStageError, match="bound"):
        collect(request)
    backend.assert_not_called()
    request.zakira = fake_zakira_binding
    assert collect(request) is backend.return_value
    assert backend.call_args.args[2] == fake_zakira_binding


@pytest.mark.parametrize("failure", ["overflow", "missing-anchor", "scene-process"])
def test_scene_anchor_operation_is_atomic_and_never_truncates(
    tmp_path, monkeypatch, fake_zakira_binding, failure
):
    from PIL import Image

    from reels_to_text.media import ProbedVideo
    from reels_to_text.models import FrameEvidence
    from reels_to_text.zakira import FrameMapping, collect_zakira_frames

    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic authorized source")
    run = tmp_path / "run"
    run.mkdir()
    frames = [
        FrameEvidence(
            id=f"frame-{index:06d}",
            kind="frame",
            timestamp_seconds=float(index),
            path=f"zakira/runs/scenes/frames/range-scene-{index:04d}.jpg",
        )
        for index in range(1, 41)
    ]
    mappings = [
        FrameMapping(
            application_id=frame.id,
            external_id=f"scene-{index:04d}",
            role="scene",
            decoded_index=index,
            timestamp_seconds=float(index),
            path=frame.path,
        )
        for index, frame in enumerate(frames, start=1)
    ]
    monkeypatch.setattr(
        "reels_to_text.zakira.decoded_video_timestamps", lambda *_args, **_kwargs: list(range(42))
    )
    monkeypatch.setattr(
        "reels_to_text.zakira_import.import_scene_frames",
        lambda *_args, **_kwargs: (frames, mappings, []),
    )

    def command(executable, arguments, _workspace, *, timeout):
        assert timeout > 0
        if executable == fake_zakira_binding.settings.ffprobe:
            return '{"format":{"start_time":"0","duration":"42"}}'
        if executable == fake_zakira_binding.settings.executable:
            if failure == "scene-process":
                raise MediaStageError("frames", "Scene process failed; no alternate backend.")
        elif "anchor-%03d.jpg" in arguments[-1]:
            count = 1 if failure == "missing-anchor" else 2
            for number in range(1, count + 1):
                Image.new("RGB", (32, 32)).save(
                    arguments[-1].replace("%03d", f"{number:03d}"), format="JPEG"
                )
        return ""

    monkeypatch.setattr("reels_to_text.zakira.run_local", command)
    with pytest.raises(MediaStageError):
        collect_zakira_frames(
            ProbedVideo(source, 42.0, 0, ()), run, fake_zakira_binding, timeout=10
        )
    assert source.read_bytes() == b"synthetic authorized source"
    assert not (run / "manifest.json").exists()
    if failure == "scene-process":
        assert not (run / "zakira" / "anchors").exists()


@pytest.fixture(scope="session")
def installed_zakira():
    settings = ZakiraSettings.project_local(Path(__file__).resolve().parents[1])
    if not Path(settings.executable).is_file():
        pytest.skip("The optional project-local Zakira installation is unavailable.")
    return preflight_zakira(settings)


@pytest.mark.parametrize("nonzero_vfr", [False, True])
def test_real_scene_and_exact_boundary_frames_without_audio(
    installed_zakira, tmp_path, nonzero_vfr
):
    from reels_to_text.contact_sheets import ImageLimits, build_contact_sheets
    from reels_to_text.media import MediaTools, probe_video
    from reels_to_text.zakira import collect_zakira_frames

    settings = installed_zakira.settings
    source = tmp_path / "silent.mkv"
    filters = "drawbox=color=red:t=fill:enable='eq(n,0)',drawbox=color=blue:t=fill:enable='eq(n,7)'"
    if nonzero_vfr:
        filters += ",setpts='7/TB+(N+floor(N/2))/(2*TB)'"
    subprocess.run(
        [
            settings.ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=96x48:r=2:d=4",
            "-vf",
            filters,
            "-fps_mode",
            "passthrough",
            "-c:v",
            "ffv1",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    # Neighboring sidecars must not enter the backend's isolated workspace.
    source.with_suffix(".srt").write_text("unrelated private caption", encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    tools = MediaTools(settings.ffmpeg, settings.ffprobe)
    video = probe_video(source, tools=tools)
    result = collect_zakira_frames(video, run, installed_zakira, timeout=60)
    timestamps = [frame.timestamp_seconds for frame in result.evidence]
    assert timestamps[0] == 0
    assert timestamps[-1] == (5.0 if nonzero_vfr else 3.5)
    assert {"first", "last"} <= {mapping.role for mapping in result.provenance.mappings}
    assert not list((run / "temporary-media" / "zakira-input").glob("*.srt"))
    assert len(list((run / "temporary-media" / "zakira-input").iterdir())) == 1
    assert source.with_suffix(".srt").read_text() == "unrelated private caption"
    sheets = build_contact_sheets(
        result.evidence, run, ImageLimits(max_images=5, max_bytes_per_image=5_000_000)
    )
    assert {ref.evidence_id for sheet in sheets for ref in sheet.frame_refs} == {
        frame.id for frame in result.evidence
    }
    from PIL import Image

    for frame, channel in ((result.evidence[0], 0), (result.evidence[-1], 2)):
        with Image.open(run / frame.path) as image:
            pixel = image.convert("RGB").getpixel((image.width // 2, image.height // 2))
            assert pixel[channel] > 150
