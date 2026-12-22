import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from reels_to_text.agent import AgentError, AgentSettings, run_controller
from reels_to_text.agent_collection import AgentCollection, preflight_agent, run_collection_worker
from reels_to_text.agent_state import load_agent_state
from reels_to_text.bundles import load_manifest
from reels_to_text.contact_sheets import ImageLimits
from reels_to_text.copilot_adapter import CopilotSettings
from reels_to_text.extraction import reinterpret_bundle
from reels_to_text.media import MediaStream, ProbedVideo
from reels_to_text.models import FrameEvidence, TextEvidence
from reels_to_text.speech import TranscriptionResult, TranscriptionSettings
from reels_to_text.subtitles import SubtitleCollection, SubtitleTrackResult
from reels_to_text.zakira import STAGED_VIDEO, ZakiraFrameCollection


def absent_subtitles():
    return SubtitleCollection(
        embedded=SubtitleTrackResult(status="absent"),
        supplied=SubtitleTrackResult(status="absent"),
    ).model_dump_json()


@pytest.fixture
def collection_factory(tmp_path, monkeypatch, fake_zakira_binding):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic authorized local video")
    video = ProbedVideo(
        source,
        3.0,
        0,
        (
            MediaStream(index=0, codec_type="video", codec_name="h264"),
            MediaStream(index=1, codec_type="audio", codec_name="aac"),
        ),
    )
    monkeypatch.setattr("reels_to_text.agent_collection.probe_video", Mock(return_value=video))
    monkeypatch.setattr(
        "reels_to_text.agent_collection.preflight_zakira", Mock(return_value=fake_zakira_binding)
    )

    def create(*, mode="text-supported", worker=None, interpret=None, **options):
        preflight = preflight_agent(
            source,
            tmp_path / "runs",
            settings=AgentSettings(home=str(tmp_path), evidence_mode=mode, **options),
            speech_settings=TranscriptionSettings(model="synthetic-local", language="he"),
        )
        return AgentCollection(
            preflight,
            worker=worker or AsyncMock(return_value=absent_subtitles()),
            interpret=interpret,
        )

    return create


@pytest.mark.parametrize("phase", ["recognition", "scenes", "anchors"])
@pytest.mark.parametrize("stop", ["deadline", "cancel", "budget"])
def test_stopping_active_collection_joins_entire_owned_tree_without_partial_publication(
    collection_factory, monkeypatch, assert_owned_processes_stopped, phase, stop
):
    real_spawn = asyncio.create_subprocess_exec
    launched = []
    backend_program = (
        "import json,os,pathlib,subprocess,sys;"
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
        "root=pathlib.Path(sys.argv[1]);"
        "(root/'owned.pending').write_text(json.dumps("
        "{'worker':os.getppid(),'backend':os.getpid(),'media':child.pid,'phase':sys.argv[2]}));"
        "(root/'owned.pending').replace(root/'owned.json');"
        "child.wait()"
    )
    worker_program = (
        "import pathlib,subprocess,sys;"
        "from reels_to_text.worker_ownership import protect_worker_tree;"
        "protect_worker_tree();"
        "root=pathlib.Path(sys.argv[1]);"
        f"(root/'{phase}.started').write_text('phase started');"
        + ("(root/'scene-subset.jpg').write_bytes(b'not published');" if phase == "anchors" else "")
        + f"child=subprocess.Popen([sys.executable,'-c',{backend_program!r},str(root),{phase!r}]);"
        "child.wait()"
    )

    async def spawn(*arguments, **options):
        if arguments[:3] == (sys.executable, "-m", "reels_to_text.agent_worker"):
            launched.append(True)
            run = Path(arguments[3]).parent
            return await real_spawn(sys.executable, "-c", worker_program, str(run), **options)
        return await real_spawn(*arguments, **options)

    monkeypatch.setattr("reels_to_text.agent_collection.asyncio.create_subprocess_exec", spawn)

    async def worker(request):
        if request.operation == "extract_subtitles":
            return absent_subtitles()
        return await run_collection_worker(request)

    async def exercise():
        speech = phase == "recognition"
        collection = collection_factory(
            mode="text-supported" if speech else "multimodal",
            worker=worker,
            run_timeout_seconds=1.5 if stop == "deadline" else 10.0,
            max_tool_invocations=(2 if speech else 1) if stop == "budget" else 12,
        )
        host = collection.dispatcher
        arguments = {"video_id": collection.preflight.resources.video_id}
        if speech:
            await host.dispatch("extract_subtitles", arguments)
        operation = "speech_to_text" if speech else "sample_frames"
        pending = asyncio.create_task(host.dispatch(operation, arguments))
        marker = collection.preflight.run_directory / "owned.json"
        try:
            async with asyncio.timeout(5):
                while True:
                    if pending.done():
                        await pending
                    try:
                        pids = json.loads(marker.read_text(encoding="utf-8"))
                        break
                    except (FileNotFoundError, PermissionError):
                        await asyncio.sleep(0.01)
            assert pids.pop("phase") == phase
            assert (marker.parent / "scene-subset.jpg").exists() == (phase == "anchors")
            if stop == "cancel":
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
            elif stop == "budget":
                with pytest.raises(AgentError, match="budget"):
                    await host.dispatch("shell", {})
                with pytest.raises(AgentError, match="stopped"):
                    await pending
            else:
                with pytest.raises(AgentError, match="deadline"):
                    await pending
            assert_owned_processes_stopped(pids.values())
            assert host.state == ("cancelled" if stop == "cancel" else "failed")
            assert collection.evidence == []
            assert collection._visual_frames is None
            assert not (collection.preflight.run_directory / "manifest.json").exists()
            with pytest.raises(AgentError):
                await host.dispatch(
                    "interpret_evidence", {"run_id": collection.preflight.resources.run_id}
                )
            assert len(launched) == 1
        finally:
            if not pending.done():
                pending.cancel()
            try:
                await pending
            except (asyncio.CancelledError, AgentError):
                pass

    asyncio.run(exercise())


@pytest.fixture
def lifecycle_pipeline(collection_factory, monkeypatch, fake_visual_provenance):
    state = SimpleNamespace(
        calls=[],
        late=None,
        freeform=False,
        repeat=True,
        hang=False,
        interpreter_stopped=False,
        raw=json.dumps(
            {
                "schema_version": 2,
                "recommendations": [
                    {
                        "name": "Harbor Cafe",
                        "category": "cafe",
                        "description_he": "\u05de\u05d5\u05de\u05dc\u05e5.",
                        "evidence_refs": [{"evidence_id": "speech-001", "timestamp_seconds": 0.0}],
                    }
                ],
            }
        ),
    )

    def create(mode="text-supported", **options):
        async def worker(request):
            root = Path(request.run_directory)
            if request.operation == "extract_subtitles":
                return absent_subtitles()
            if request.operation == "speech_to_text":
                audio = root / "temporary-media" / "audio.wav"
                audio.parent.mkdir(exist_ok=True)
                audio.write_bytes(b"owned audio")
                for name in ("speech-request.json", "speech-response.json"):
                    (audio.parent / name).write_text("private retained speech artifact")
                return TranscriptionResult(
                    status="transcribed",
                    settings=request.speech_settings,
                    language="he",
                    elapsed_seconds=0.1,
                    temporary_audio_path=audio,
                    evidence=[
                        TextEvidence(
                            id="speech-001",
                            kind="speech",
                            text="I recommend Harbor Cafe.",
                            start_seconds=0.0,
                            end_seconds=1.5,
                        )
                    ],
                ).model_dump_json()
            staged = root / Path(*STAGED_VIDEO.split("/"))
            staged.parent.mkdir(exist_ok=True)
            staged.write_bytes(b"owned staged video")
            frames = []
            for index, timestamp in enumerate((0.0, 2.9)):
                relative = f"zakira/anchor-{index}.jpg"
                path = root / Path(*relative.split("/"))
                path.parent.mkdir(exist_ok=True)
                Image.new("RGB", (64, 64), "white").save(path)
                frames.append(
                    FrameEvidence(
                        id=f"frame-{index:06d}",
                        kind="frame",
                        path=relative,
                        timestamp_seconds=timestamp,
                    )
                )
            artifact = root / "zakira" / "runs" / "scenes" / "frame-capture.json"
            artifact.parent.mkdir(parents=True)
            artifact.write_text('{"private":"original backend provenance"}')
            return ZakiraFrameCollection(
                evidence=frames, provenance=fake_visual_provenance(collection.preflight, frames)
            ).model_dump_json()

        collection = collection_factory(mode=mode, worker=worker, **options)
        return collection

    async def interpret(adapter, prepare, home, attempt, settings):
        state.calls.append(
            (
                adapter.evidence_mode,
                adapter.transport_retries,
                prepare(ImageLimits(max_images=5, max_bytes_per_image=3_145_728)),
            )
        )
        if state.hang:
            try:
                await asyncio.sleep(60)
            finally:
                state.interpreter_stopped = True
        return state.raw

    @asynccontextmanager
    async def controller(settings, dispatch):
        session = AsyncMock()

        async def send(payload, **_):
            if state.freeform:
                return "Invented recommendations without validated interpretation."
            resources = json.loads(payload)["resources"]
            await dispatch("extract_subtitles", {"video_id": resources["video_id"]})
            await dispatch("speech_to_text", {"video_id": resources["video_id"]})
            if settings.evidence_mode == "multimodal":
                await dispatch("sample_frames", {"video_id": resources["video_id"]})
            first = await dispatch("interpret_evidence", {"run_id": resources["run_id"]})
            if state.repeat:
                repeated = await dispatch("interpret_evidence", {"run_id": resources["run_id"]})
                assert repeated.cache_hit and repeated.result_id == first.result_id
            return "This free-form controller response must not be published."

        session.send_and_wait.side_effect = send
        yield session
        if state.late == "cancel":
            raise asyncio.CancelledError
        if state.late == "shutdown":
            raise RuntimeError("private raw controller payload")
        if state.late == "group":
            raise ExceptionGroup("private payload", [RuntimeError("private inner payload")])

    monkeypatch.setattr("reels_to_text.copilot_adapter.CopilotInterpreter._attempt", interpret)
    monkeypatch.setattr("reels_to_text.agent.controller_session", controller)
    return create, state


def test_fixed_evaluation_collects_zakira_anchors_without_controller(lifecycle_pipeline):
    from reels_to_text.evaluation import fixed_schedule

    create, state = lifecycle_pipeline
    collection = create("multimodal")
    asyncio.run(fixed_schedule(collection))
    record = load_agent_state(collection.preflight.run_directory)
    assert record.controller_usage.admitted_requests == 0
    assert record.visual_frames.backend == collection.preflight.zakira
    assert [mapping.timestamp_seconds for mapping in record.visual_frames.mappings] == [0, 2.9]
    assert state.calls[0][2].contact_sheets
    assert [step.tool for step in record.trace] == [
        "read_description",
        "extract_subtitles",
        "speech_to_text",
        "sample_frames",
        "interpret_evidence",
    ]


@pytest.mark.parametrize("mode", ["text-supported", "multimodal"])
@pytest.mark.parametrize("late", [None, "shutdown", "cancel", "group"])
def test_committed_hebrew_reply_survives_late_controller_errors_and_cleanup_runs_once(
    lifecycle_pipeline, mode, late, monkeypatch
):
    create, state = lifecycle_pipeline
    state.late = late
    collection = create(mode)
    root = collection.preflight.run_directory
    unlinked = []
    unlink = Path.unlink

    def track(path, *args, **kwargs):
        record = json.loads(
            next((root / "attempts").glob("*/attempt.json")).read_text(encoding="utf-8")
        )
        assert record["status"] == "succeeded"
        unlinked.append(path)
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", track)
    output = asyncio.run(run_controller(collection.dispatcher))
    assert "\u05de\u05d5\u05de\u05dc\u05e5" in output.reply_he
    assert output.result.recommendations[0].name == "Harbor Cafe"
    assert len(state.calls) == 1
    assert state.calls[0][:2] == (mode, 0)
    assert bool(state.calls[0][2].contact_sheets) == (mode == "multimodal")
    assert collection.dispatcher.finish() == output
    assert len(unlinked) == (2 if mode == "multimodal" else 1)
    assert not output.cleanup_errors
    assert bool(output.operational_errors) == (late is not None)
    assert "private" not in repr(output.operational_errors)
    assert load_agent_state(root).operational_errors == output.operational_errors
    assert (output.attempt_directory / "reply.txt").read_text("utf-8") == output.reply_he
    assert (root / "temporary-media" / "speech-request.json").exists()
    assert (root / "temporary-media" / "speech-response.json").exists()
    assert collection.preflight.video.path.read_bytes() == b"synthetic authorized local video"
    assert load_manifest(root).bundle == collection.bundle
    if mode == "multimodal":
        assert len(list((root / "zakira").glob("anchor-*.jpg"))) == 2
        assert (root / "zakira" / "runs" / "scenes" / "frame-capture.json").exists()


@pytest.mark.parametrize("failure", ["freeform", "invalid", "non_hebrew", "storage"])
def test_uncommitted_controller_or_interpreter_output_never_becomes_success(
    lifecycle_pipeline, monkeypatch, failure
):
    create, state = lifecycle_pipeline
    collection = create("multimodal")
    if failure == "freeform":
        state.freeform = True
    elif failure == "invalid":
        state.raw = '{"schema_version":2,"recommendations":[{"name":"unvalidated"}]}'
    elif failure == "non_hebrew":
        payload = json.loads(state.raw)
        payload["recommendations"][0]["description_he"] = "English-only description."
        state.raw = json.dumps(payload)
    else:
        import reels_to_text.attempts as storage

        write = storage._write_atomic

        def fail_reply(directory, name, content):
            if name == "reply.txt":
                raise OSError("private storage error")
            write(directory, name, content)

        monkeypatch.setattr(storage, "_write_atomic", fail_reply)
    with pytest.raises(AgentError):
        asyncio.run(run_controller(collection.dispatcher))
    with pytest.raises(AgentError, match="without a durable"):
        collection.dispatcher.finish()
    root = collection.preflight.run_directory
    assert collection.dispatcher.state == "failed"
    if failure != "freeform":
        assert (root / "temporary-media" / "audio.wav").exists()
        assert (root / Path(*STAGED_VIDEO.split("/"))).exists()
        attempt = next((root / "attempts").iterdir())
        assert (
            json.loads((attempt / "attempt.json").read_text(encoding="utf-8"))["status"] == "failed"
        )
        assert len(state.calls) == 1


def test_valid_empty_output_is_still_saved_hebrew_success(lifecycle_pipeline):
    create, state = lifecycle_pipeline
    state.raw = '{"schema_version":2,"recommendations":[]}'
    collection = create()
    output = asyncio.run(run_controller(collection.dispatcher))
    assert output.result.recommendations == []
    assert "\u05d0" in output.reply_he
    assert not output.cleanup_errors
    assert len(state.calls) == 1


@pytest.mark.parametrize("checkpoint_fails", [False, True])
def test_cleanup_lock_and_checkpoint_errors_do_not_erase_or_repeat_saved_success(
    lifecycle_pipeline, monkeypatch, checkpoint_fails
):
    create, state = lifecycle_pipeline
    collection = create("multimodal")
    root = collection.preflight.run_directory
    import reels_to_text.agent_collection as implementation

    write = implementation.write_agent_state
    unlink = Path.unlink

    def checkpoint(run, record):
        if checkpoint_fails and record.state == "succeeded":
            raise PermissionError("private write failure")
        write(run, record)

    def locked(path, *args, **kwargs):
        if path.name == "audio.wav":
            raise PermissionError("private lock payload")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(implementation, "write_agent_state", checkpoint)
    monkeypatch.setattr(Path, "unlink", locked)
    output = asyncio.run(run_controller(collection.dispatcher))
    assert len(output.cleanup_errors) == 1
    assert output.operational_errors == (
        ["Cannot persist agent checkpoint after saved interpretation."] if checkpoint_fails else []
    )
    assert "private" not in repr([*output.cleanup_errors, *output.operational_errors])
    assert (root / "temporary-media" / "audio.wav").exists()
    assert not (root / Path(*STAGED_VIDEO.split("/"))).exists()
    assert len(state.calls) == 1
    assert collection.dispatcher.finish() == output
    if not checkpoint_fails:
        assert load_agent_state(root).cleanup_errors == output.cleanup_errors
    assert (
        json.loads((output.attempt_directory / "attempt.json").read_text(encoding="utf-8"))[
            "status"
        ]
        == "succeeded"
    )


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("mode", ["text-supported", "multimodal"])
def test_failed_agent_interpretation_recovers_through_ordinary_reinterpretation_and_cleanup(
    lifecycle_pipeline, version, mode
):
    create, state = lifecycle_pipeline
    collection = create(mode)
    root = collection.preflight.run_directory
    valid = state.raw
    state.raw = "invalid model response"
    with pytest.raises(AgentError):
        asyncio.run(run_controller(collection.dispatcher))
    previous = next((root / "attempts").iterdir())
    retained = {path: path.read_bytes() for path in previous.iterdir()}
    sidecar = root / "agent-run.json"
    if version == 1:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        data["sidecar_version"] = 1
        del data["configuration"]["zakira"]
        for field in ("visual_frames", "cleanup_errors", "operational_errors"):
            del data[field]
        sidecar.write_text(json.dumps(data), encoding="utf-8")
    sidecar_before = sidecar.read_bytes()
    assert (root / "temporary-media" / "audio.wav").exists()
    state.raw = valid
    output = asyncio.run(
        reinterpret_bundle(root, settings=CopilotSettings(home=collection.preflight.settings.home))
    )
    assert not output.cleanup_errors
    assert output.attempt_directory != previous
    assert len(list((root / "attempts").iterdir())) == 2
    assert all(path.read_bytes() == content for path, content in retained.items())
    assert sidecar.read_bytes() == sidecar_before
    assert [call[:2] for call in state.calls] == [(mode, 0), (mode, 1)]
    assert not (root / "temporary-media" / "audio.wav").exists()
    assert (root / "temporary-media" / "speech-response.json").exists()
    if mode == "multimodal":
        assert not (root / Path(*STAGED_VIDEO.split("/"))).exists()
        assert (root / "zakira" / "runs" / "scenes" / "frame-capture.json").exists()


@pytest.mark.parametrize("mode", ["text-supported", "multimodal"])
def test_synthetic_agent_bundle_inspects_and_reinterprets_retained_evidence(
    lifecycle_pipeline, mode, capsys
):
    from reels_to_text.cli import main

    create, state = lifecycle_pipeline
    collection = create(mode)
    root = collection.preflight.run_directory

    first = asyncio.run(run_controller(collection.dispatcher))
    frozen_bundle = load_manifest(root).bundle.model_copy(deep=True)
    original_reply = (first.attempt_directory / "reply.txt").read_text(encoding="utf-8")
    assert main(["inspect-bundle", str(root)]) == 0
    assert len(state.calls) == 1
    inspection = capsys.readouterr().out
    assert "Retained evidence only" in inspection
    if mode == "text-supported":
        assert "I recommend Harbor Cafe." in inspection
        assert not any(hasattr(item, "path") for item in frozen_bundle.evidence)
    else:
        assert "frame-000001" in inspection
        frames = [item for item in frozen_bundle.evidence if hasattr(item, "path")]
        assert frames
        assert all((root / frame.path).is_file() for frame in frames)

    second = asyncio.run(
        reinterpret_bundle(root, settings=CopilotSettings(home=collection.preflight.settings.home))
    )

    assert second.attempt_directory != first.attempt_directory
    assert load_manifest(root).bundle == frozen_bundle
    assert (first.attempt_directory / "reply.txt").read_text(encoding="utf-8") == original_reply
    assert (second.attempt_directory / "reply.txt").read_text(encoding="utf-8") == second.reply_he
    assert [call[:2] for call in state.calls] == [(mode, 0), (mode, 1)]
    assert bool(state.calls[0][2].contact_sheets) == (mode == "multimodal")
    assert bool(state.calls[1][2].contact_sheets) == (mode == "multimodal")
    if mode == "multimodal":
        assert not (root / Path(*STAGED_VIDEO.split("/"))).exists()
    else:
        assert not any(hasattr(item, "path") for item in frozen_bundle.evidence)
    assert collection.preflight.video.path.read_bytes() == b"synthetic authorized local video"


def test_nested_interpretation_deadline_joins_interpreter_without_retry_or_media_cleanup(
    lifecycle_pipeline,
):
    create, state = lifecycle_pipeline
    state.hang = True
    collection = create(timeout_seconds=0.2)
    with pytest.raises(AgentError):
        asyncio.run(run_controller(collection.dispatcher))
    assert state.interpreter_stopped
    assert len(state.calls) == 1
    root = collection.preflight.run_directory
    assert (root / "temporary-media" / "audio.wav").exists()
    attempt = next((root / "attempts").iterdir())
    assert json.loads((attempt / "attempt.json").read_text(encoding="utf-8"))["status"] == "failed"
    assert not (attempt / "result.json").exists()


def test_cancel_during_worker_creation_keeps_ownership_until_spawn_is_joined(
    collection_factory, monkeypatch, assert_owned_processes_stopped
):
    async def exercise():
        spawned, release = asyncio.Event(), asyncio.Event()
        owned = []
        real_spawn = asyncio.create_subprocess_exec

        async def spawn(*args, **kwargs):
            if args[:3] != (sys.executable, "-m", "reels_to_text.agent_worker"):
                return await real_spawn(*args, **kwargs)
            process = await real_spawn(
                sys.executable, "-c", "import time; time.sleep(60)", **kwargs
            )
            owned.append(process)
            spawned.set()
            await release.wait()
            return process

        monkeypatch.setattr("reels_to_text.agent_collection.asyncio.create_subprocess_exec", spawn)
        collection = collection_factory(worker=run_collection_worker)
        host = collection.dispatcher
        pending = asyncio.create_task(
            host.dispatch(
                "extract_subtitles", {"video_id": collection.preflight.resources.video_id}
            )
        )
        await spawned.wait()
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert_owned_processes_stopped([owned[0].pid])

    asyncio.run(exercise())


def test_failed_worker_exit_does_not_leave_an_orphaned_recognizer_or_media_child(
    collection_factory, monkeypatch, assert_owned_processes_stopped
):
    real_spawn = asyncio.create_subprocess_exec
    worker_program = (
        "import os,pathlib,subprocess,sys;"
        "from reels_to_text.worker_ownership import protect_worker_tree;"
        "protect_worker_tree();"
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid));"
        "os._exit(7)"
    )
    child_pid = []

    async def spawn(*args, **kwargs):
        if args[:3] == (sys.executable, "-m", "reels_to_text.agent_worker"):
            marker = Path(args[3]).parent / "child.pid"
            child_pid.append(marker)
            return await real_spawn(sys.executable, "-c", worker_program, str(marker), **kwargs)
        return await real_spawn(*args, **kwargs)

    monkeypatch.setattr("reels_to_text.agent_collection.asyncio.create_subprocess_exec", spawn)
    collection = collection_factory(worker=run_collection_worker)
    with pytest.raises(AgentError, match="worker failed"):
        asyncio.run(
            collection.dispatcher.dispatch(
                "extract_subtitles", {"video_id": collection.preflight.resources.video_id}
            )
        )
    assert_owned_processes_stopped([int(child_pid[0].read_text())])


@pytest.mark.parametrize(
    "damage",
    ["json", "version", "bundle", "protected", "escape", "nonmedia", "hardlink", "reparse"],
)
def test_malformed_or_mismatched_agent_recovery_metadata_fails_before_interpretation_or_cleanup(
    lifecycle_pipeline, monkeypatch, damage
):
    import stat

    from reels_to_text.media import MediaStageError

    create, state = lifecycle_pipeline
    collection = create("multimodal")
    root = collection.preflight.run_directory
    state.raw = "invalid model response"
    with pytest.raises(AgentError):
        asyncio.run(run_controller(collection.dispatcher))
    path = root / "agent-run.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if damage == "json":
        path.write_text("{")
    elif damage == "hardlink":
        path.rename(root / "retained-agent-copy.json")
        path.hardlink_to(root / "retained-agent-copy.json")
    elif damage == "reparse":
        lstat = Path.lstat

        def linked(candidate, *args, **kwargs):
            if candidate == path:
                return SimpleNamespace(
                    st_mode=stat.S_IFREG,
                    st_nlink=1,
                    st_file_attributes=getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400),
                )
            return lstat(candidate, *args, **kwargs)

        monkeypatch.setattr(Path, "lstat", linked)
    else:
        if damage == "version":
            data["sidecar_version"] = 99
        elif damage == "bundle":
            data["bundle"]["duration_seconds"] = 2.99
        elif damage == "protected":
            data["protected_inputs"] = []
        else:
            data["owned_media"][0]["path"] = (
                "../source.mp4" if damage == "escape" else "temporary-media/provenance.json"
            )
        path.write_text(json.dumps(data), encoding="utf-8")
    before_calls = len(state.calls)
    with pytest.raises(MediaStageError):
        asyncio.run(
            reinterpret_bundle(
                root, settings=CopilotSettings(home=collection.preflight.settings.home)
            )
        )
    assert len(state.calls) == before_calls
    assert (root / "temporary-media" / "audio.wav").exists()
    assert (root / Path(*STAGED_VIDEO.split("/"))).exists()
