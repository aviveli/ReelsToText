import asyncio
import json
import re
import shlex
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reels_to_text.agent_collection import AgentCollection
from reels_to_text.agent_state import load_agent_state
from reels_to_text.bundles import save_bundle
from reels_to_text.cli import main
from reels_to_text.contact_sheets import ImageLimits
from reels_to_text.media import MediaStageError, MediaStream, ProbedVideo
from reels_to_text.models import EvidenceBundle, FrameEvidence, PostDescriptionEvidence
from reels_to_text.speech import TranscriptionResult
from reels_to_text.subtitles import SubtitleCollection, SubtitleTrackResult
from reels_to_text.workspace import source_identity
from reels_to_text.zakira import STAGED_VIDEO, ZakiraFrameCollection


@pytest.fixture
def agent_cli(tmp_path, monkeypatch, capsys, fake_zakira_binding, fake_visual_provenance):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic authorized video")
    description = tmp_path / "post.txt"
    description.write_text("I recommend Harbor Cafe.", encoding="utf-8")
    state = SimpleNamespace(
        collections=[],
        requests=[],
        backend_settings=[],
        before_model=None,
        failure=None,
        empty=False,
        stopped=False,
    )
    arguments = [
        "agent-extract",
        str(source),
        "--output",
        str(tmp_path / "runs"),
        "--model",
        "synthetic-local-hebrew",
        "--language",
        "he",
        "--copilot-home",
        str(tmp_path),
        "--description-file",
        str(description),
    ]

    def probe(path, *, tools):
        if path != source:
            raise MediaStageError("input", "PRIVATE unreadable input diagnostic")
        return ProbedVideo(
            source,
            3.0,
            0,
            (
                MediaStream(index=0, codec_type="video", codec_name="h264"),
                MediaStream(index=1, codec_type="audio", codec_name="aac"),
            ),
        )

    def backend(settings, *, timeout):
        state.backend_settings.append(settings)
        return fake_zakira_binding

    def collection(bound):
        async def worker(request):
            root = Path(request.run_directory)
            if request.operation == "extract_subtitles":
                return SubtitleCollection(
                    embedded=SubtitleTrackResult(status="absent"),
                    supplied=SubtitleTrackResult(status="absent"),
                ).model_dump_json()
            if request.operation == "speech_to_text":
                audio = root / "temporary-media" / "audio.wav"
                audio.parent.mkdir()
                audio.write_bytes(b"owned audio")
                if state.failure == "stage":
                    raise OSError("PRIVATE recognizer failure")
                if state.failure in {"deadline", "cancel"}:
                    try:
                        if state.failure == "cancel":
                            raise asyncio.CancelledError
                        await asyncio.sleep(10)
                    finally:
                        state.stopped = True
                return TranscriptionResult(
                    status="no_speech",
                    evidence=[],
                    settings=request.speech_settings,
                    language="he",
                    elapsed_seconds=0.1,
                    temporary_audio_path=audio,
                ).model_dump_json()
            staged = root / Path(*STAGED_VIDEO.split("/"))
            staged.parent.mkdir()
            staged.write_bytes(b"owned staged copy")
            frames = []
            for index, timestamp in enumerate((0.0, 2.9)):
                relative = f"zakira/anchor-{index}.jpg"
                image = root / Path(*relative.split("/"))
                image.parent.mkdir(exist_ok=True)
                Image.new("RGB", (64, 64), "white").save(image)
                frames.append(
                    FrameEvidence(
                        id=f"frame-{index:06d}",
                        kind="frame",
                        path=relative,
                        timestamp_seconds=timestamp,
                    )
                )
            return ZakiraFrameCollection(
                evidence=frames, provenance=fake_visual_provenance(bound, frames)
            ).model_dump_json()

        result = AgentCollection(bound, worker=worker)
        state.collections.append(result)
        return result

    @asynccontextmanager
    async def controller(settings, dispatch):
        state.before_model = capsys.readouterr()

        async def send(payload, **_):
            if state.failure == "sdk":
                raise Exception("PRIVATE SDK session.error payload")
            if state.failure == "transport":
                from copilot._jsonrpc import ProcessExitedError

                raise ProcessExitedError("PRIVATE exited runtime payload")
            if state.failure == "no_interpretation":
                return "PRIVATE invented controller recommendations"
            resources = json.loads(payload)["resources"]
            await dispatch("extract_subtitles", {"video_id": resources["video_id"]})
            await dispatch("speech_to_text", {"video_id": resources["video_id"]})
            await dispatch("read_description", {"description_id": resources["description_id"]})
            if settings.evidence_mode == "multimodal":
                await dispatch("sample_frames", {"video_id": resources["video_id"]})
            await dispatch("interpret_evidence", {"run_id": resources["run_id"]})
            return "PRIVATE ignored controller narrative"

        yield SimpleNamespace(send_and_wait=send)
        if state.failure == "late":
            raise RuntimeError("PRIVATE SDK shutdown failure")
        if state.failure == "late_sdk":
            raise Exception("PRIVATE SDK shutdown session.error payload")

    async def interpret(adapter, prepare, home, attempt, settings):
        request = prepare(ImageLimits(max_images=5, max_bytes_per_image=3_145_728))
        state.requests.append((adapter.evidence_mode, adapter.transport_retries, request))
        if state.failure == "invalid":
            return "PRIVATE invalid recommendation output"
        return json.dumps(
            {
                "schema_version": 2,
                "recommendations": []
                if state.empty
                else [
                    {
                        "name": "Harbor Cafe",
                        "category": "cafe",
                        "description_he": "\u05de\u05d5\u05de\u05dc\u05e5.",
                        "evidence_refs": [{"evidence_id": "description-001"}],
                    }
                ],
            }
        )

    monkeypatch.setattr("reels_to_text.agent_collection.probe_video", probe)
    monkeypatch.setattr("reels_to_text.agent_collection.preflight_zakira", backend)
    monkeypatch.setattr("reels_to_text.cli.AgentCollection", collection)
    monkeypatch.setattr("reels_to_text.agent.controller_session", controller)
    monkeypatch.setattr("reels_to_text.copilot_adapter.CopilotInterpreter._attempt", interpret)
    monkeypatch.setattr(
        "reels_to_text.cli.collect_evidence", Mock(side_effect=AssertionError("No fallback"))
    )
    monkeypatch.setattr(
        "reels_to_text.cli.reinterpret_bundle", Mock(side_effect=AssertionError("No fallback"))
    )
    return arguments, state


def test_agent_help_lists_explicit_scope_and_host_limits_without_running_work(capsys):
    with pytest.raises(SystemExit) as stopped:
        main(["agent-extract", "--help"])
    assert stopped.value.code == 0
    help_text = capsys.readouterr().out
    for flag in (
        "--evidence-mode",
        "--run-timeout",
        "--max-tool-invocations",
        "--max-interpretation-calls",
        "--max-tool-reply-bytes",
        "--copilot-home",
        "--zakira-executable",
        "--zakira-ffmpeg",
        "--zakira-ffprobe",
    ):
        assert flag in help_text
    assert "--interval" not in help_text


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--evidence-mode", "automatic"],
        ["--evidence-mode", "text-supported", "--interval", "5"],
        ["--evidence-mode", "text-supported", "--run-timeout", "0"],
        ["--evidence-mode", "text-supported", "--run-timeout", "nan"],
        ["--evidence-mode", "text-supported", "--media-timeout", "inf"],
        ["--evidence-mode", "text-supported", "--transcription-timeout", "-1"],
        ["--evidence-mode", "text-supported", "--interpretation-timeout", "0"],
        ["--evidence-mode", "text-supported", "--max-tool-invocations", "0"],
        ["--evidence-mode", "text-supported", "--max-tool-invocations", "1001"],
        ["--evidence-mode", "text-supported", "--max-interpretation-calls", "2"],
        ["--evidence-mode", "text-supported", "--max-tool-reply-bytes", "65537"],
        ["--evidence-mode", "text-supported", "--max-frames", "41"],
        ["--evidence-mode", "multimodal", "--max-edge", "4097"],
        ["--evidence-mode", "text-supported", "--cpu-threads", "0"],
        ["--evidence-mode", "text-supported", "--language", "invalid"],
        ["--evidence-mode", "text-supported", "--zakira-executable", "unused"],
    ],
)
def test_invalid_agent_arguments_fail_before_preflight(agent_cli, monkeypatch, flags):
    arguments, state = agent_cli
    never = Mock(side_effect=AssertionError("Invalid arguments must not start preflight"))
    monkeypatch.setattr("reels_to_text.cli.preflight_agent", never)
    with pytest.raises(SystemExit) as stopped:
        main([*arguments, *flags])
    assert stopped.value.code == 2
    never.assert_not_called()
    assert not state.requests


@pytest.mark.parametrize(
    "invalid", ["video", "description", "subtitles", "home", "profile", "output"]
)
def test_agent_invalid_intake_never_contacts_model(agent_cli, tmp_path, capsys, invalid):
    arguments, state = agent_cli
    if invalid == "video":
        arguments[1] = str(tmp_path / "missing.mp4")
    elif invalid == "output":
        target = tmp_path / "not-a-directory"
        target.write_text("keep")
        arguments.extend(["--output", str(target)])
    else:
        option = {
            "description": "--description-file",
            "subtitles": "--subtitles",
            "home": "--copilot-home",
            "profile": "--profile",
        }[invalid]
        arguments.extend([option, str(tmp_path / "missing-input")])
    assert main([*arguments, "--evidence-mode", "text-supported"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "Agent preflight failed" in output.err
    assert "No model request started" in output.err
    assert "PRIVATE" not in output.err
    assert state.before_model is None
    assert not state.requests


def test_agent_cli_binds_explicit_host_settings_before_any_controller_request(
    agent_cli, monkeypatch, tmp_path, fake_zakira_binding
):
    arguments, state = agent_cli
    captured = {}

    def preflight(source, output, **options):
        captured.update(options)
        raise MediaStageError("storage", "Synthetic stop after option validation")

    monkeypatch.setattr("reels_to_text.cli.preflight_agent", preflight)
    assert (
        main(
            [
                *arguments,
                "--evidence-mode",
                "multimodal",
                "--run-timeout",
                "90",
                "--max-tool-invocations",
                "10",
                "--max-tool-reply-bytes",
                "2048",
                "--media-timeout",
                "5",
                "--transcription-timeout",
                "30",
                "--interpretation-timeout",
                "7",
                "--max-frames",
                "10",
                "--max-edge",
                "640",
                "--cpu-threads",
                "2",
                "--copilot-model",
                "remote-model",
                "--profile",
                "restaurants",
                "--evidence-matching",
                "--zakira-executable",
                fake_zakira_binding.executable.path,
                "--zakira-ffmpeg",
                fake_zakira_binding.ffmpeg.path,
                "--zakira-ffprobe",
                fake_zakira_binding.ffprobe.path,
                "--subtitles",
                str(tmp_path / "subtitles.srt"),
                "--source-url",
                "https://example.invalid/provenance-only",
            ]
        )
        == 1
    )
    settings = captured["settings"]
    assert (
        settings.model,
        settings.evidence_mode,
        settings.run_timeout_seconds,
        settings.max_tool_invocations,
        settings.max_tool_reply_bytes,
        settings.media_timeout_seconds,
        settings.transcription_timeout_seconds,
        settings.timeout_seconds,
        settings.evidence_matching,
    ) == ("remote-model", "multimodal", 90.0, 10, 2048, 5.0, 30.0, 7.0, True)
    assert captured["speech_settings"].model == "synthetic-local-hebrew"
    assert captured["speech_settings"].language == "he"
    assert captured["speech_settings"].cpu_threads == 2
    assert captured["frame_settings"].max_frames == 10
    assert captured["frame_settings"].max_edge == 640
    assert captured["zakira_settings"].executable == fake_zakira_binding.executable.path
    assert captured["zakira_settings"].ffmpeg == fake_zakira_binding.ffmpeg.path
    assert captured["zakira_settings"].ffprobe == fake_zakira_binding.ffprobe.path
    assert captured["zakira_settings"].max_frames == 10
    assert captured["zakira_settings"].max_edge == 640
    assert captured["profile"] == "restaurants"
    assert captured["source_url"] == "https://example.invalid/provenance-only"
    assert captured["supplied_subtitles"] == tmp_path / "subtitles.srt"
    assert state.before_model is None


def test_multimodal_backend_preflight_failure_never_starts_controller(
    agent_cli, monkeypatch, capsys
):
    arguments, state = agent_cli

    def unavailable(*_, **__):
        raise MediaStageError("frames", "PRIVATE dependency diagnostic")

    monkeypatch.setattr("reels_to_text.agent_collection.preflight_zakira", unavailable)
    assert main([*arguments, "--evidence-mode", "multimodal"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "preflight failed at frames" in output.err
    assert "PRIVATE" not in output.err
    assert state.before_model is None


@pytest.mark.parametrize("mode", ["text-supported", "multimodal"])
@pytest.mark.parametrize("empty", [False, True])
def test_agent_cli_publishes_only_saved_hebrew_with_disclosure_and_private_trace(
    agent_cli, capsys, mode, empty
):
    arguments, state = agent_cli
    state.empty = empty
    assert main([*arguments, "--evidence-mode", mode]) == 0
    console = capsys.readouterr()
    assert not state.before_model.out
    for notice in (
        "Remote agent extraction",
        "consume provider usage",
        f"Scope={mode}",
        "not capped",
        "without automatic expiry",
    ):
        assert notice in state.before_model.err
    assert "PRIVATE" not in console.out + console.err
    assert console.out.strip()
    collection = state.collections[0]
    saved = collection.dispatcher.finish()
    assert console.out == saved.reply_he + "\n"
    assert bool(saved.result.recommendations) is not empty
    assert len(state.requests) == 1
    assert state.requests[0][:2] == (mode, 0)
    assert bool(state.requests[0][2].contact_sheets) == (mode == "multimodal")
    assert "Agent tool extract_subtitles: absent" in console.err
    assert "Agent state=succeeded" in console.err
    assert "agent-run.json" in console.err
    assert "Result and reply saved" in console.err
    assert load_agent_state(collection.preflight.run_directory).state == "succeeded"
    assert not (collection.preflight.run_directory / "temporary-media" / "audio.wav").exists()
    assert collection.preflight.video.path.read_bytes() == b"synthetic authorized video"
    if mode == "text-supported":
        assert not state.backend_settings
        assert "No visual analysis" in console.err


@pytest.mark.parametrize(
    "failure",
    ["stage", "no_interpretation", "deadline", "invalid", "sdk", "transport", "budget", "cancel"],
)
def test_agent_cli_failure_retains_run_and_never_uses_fallback(agent_cli, capsys, failure):
    arguments, state = agent_cli
    state.failure = failure
    extra = (
        ["--run-timeout", "0.15"]
        if failure == "deadline"
        else ["--max-tool-invocations", "1"]
        if failure == "budget"
        else []
    )
    assert main([*arguments, "--evidence-mode", "text-supported", *extra]) == (
        130 if failure == "cancel" else 1
    )
    console = capsys.readouterr()
    assert not console.out
    assert "PRIVATE" not in console.err
    assert "Result and reply saved" not in console.err
    assert "agent-run.json" in console.err and "temporary-media" in console.err
    assert state.collections[0].dispatcher.state in {"failed", "cancelled"}
    assert len(state.requests) == int(failure == "invalid")
    if failure == "deadline":
        assert state.stopped and "deadline exhausted" in console.err
    if failure == "budget":
        assert "budget exhausted" in console.err
    if failure in {"stage", "deadline", "invalid", "cancel"}:
        assert (
            state.collections[0].preflight.run_directory / "temporary-media" / "audio.wav"
        ).exists()


@pytest.mark.parametrize("warning", ["cleanup", "late", "late_sdk"])
def test_agent_cli_keeps_saved_hebrew_on_cleanup_or_late_operational_issue(
    agent_cli, monkeypatch, capsys, warning
):
    arguments, state = agent_cli
    if warning != "cleanup":
        state.failure = warning
    else:
        unlink = Path.unlink

        def locked(path, *args, **kwargs):
            if path.name == "audio.wav":
                raise PermissionError("PRIVATE locked file payload")
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", locked)
    assert main([*arguments, "--evidence-mode", "text-supported"]) == 2
    console = capsys.readouterr()
    assert console.out.strip() and "Extraction succeeded" in console.err
    assert "PRIVATE" not in console.out + console.err
    assert (
        "cleanup is incomplete" in console.err
        if warning == "cleanup"
        else ("operational issues remain" in console.err)
    )
    assert len(state.requests) == 1
    assert state.collections[0].dispatcher.state == "succeeded"


@pytest.mark.parametrize("example", [0, 1, 2], ids=["deterministic", "text", "multimodal"])
def test_documented_powershell_extractions_with_synthetic_inputs_and_mocked_providers(
    agent_cli, monkeypatch, tmp_path, capsys, example
):
    base, state = agent_cli
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    section = readme.split("### Experimental agent CLI (PowerShell)", 1)[1].split(
        "### Experimental agent foundation (Python API)", 1
    )[0]
    commands = re.findall(r"```powershell\n(.*?)```", section, flags=re.DOTALL)
    arguments = shlex.split(commands[example].replace("`\n", " "))[1:]
    replacements = {
        r"C:\videos\case-01.mp4": base[1],
        r"C:\videos\case-01.txt": base[base.index("--description-file") + 1],
        r"C:\models\faster-whisper-small": "synthetic-local-hebrew",
        r"C:\copilot-home": str(tmp_path),
    }
    arguments = [replacements.get(value, value) for value in arguments]
    arguments[arguments.index("--output") + 1] = str(tmp_path / "documented-runs")

    if example == 0:
        from reels_to_text.extraction import reinterpret_bundle

        def collect(source, output, *, description_file, **options):
            bundle = EvidenceBundle(
                schema_version=2,
                source=source_identity(Path(source)),
                duration_seconds=3,
                evidence=[
                    PostDescriptionEvidence(
                        id="description-001",
                        kind="post_description",
                        text=description_file.read_text(encoding="utf-8"),
                        source=source_identity(description_file),
                    )
                ],
            )
            return save_bundle(bundle, output, frame_root=tmp_path)

        monkeypatch.setattr("reels_to_text.cli.collect_evidence", collect)
        monkeypatch.setattr("reels_to_text.cli.reinterpret_bundle", reinterpret_bundle)

    assert main(arguments) == 0
    console = capsys.readouterr()
    assert "Result and reply saved" in console.err
    assert console.out.strip() and "PRIVATE" not in console.out + console.err
    assert len(state.requests) == 1
    assert state.requests[0][:2] == (
        (None, 1) if example == 0 else ("text-supported" if example == 1 else "multimodal", 0)
    )
