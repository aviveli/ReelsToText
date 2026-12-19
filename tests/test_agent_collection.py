import asyncio
import hashlib
from unittest.mock import AsyncMock, Mock

import pytest

from reels_to_text.agent import AgentError, AgentSettings
from reels_to_text.agent_collection import AgentCollection, preflight_agent
from reels_to_text.agent_worker import CollectionRequest, collect
from reels_to_text.media import MediaStageError, MediaStream, ProbedVideo
from reels_to_text.models import TextEvidence
from reels_to_text.speech import TranscriptionResult, TranscriptionSettings
from reels_to_text.subtitles import SubtitleCollection, SubtitleTrackResult


@pytest.fixture
def intake(tmp_path, monkeypatch):
    source = tmp_path / "input.mp4"
    source.write_bytes(b"synthetic authorized video")
    subtitle = tmp_path / "input.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nCaption\n", encoding="utf-8")
    description = tmp_path / "description.txt"
    description.write_text(" Description with https://example.invalid/ \n", encoding="utf-8")
    probe = Mock(
        return_value=ProbedVideo(
            source.resolve(),
            2.0,
            0,
            (
                MediaStream(index=0, codec_type="video", codec_name="h264"),
                MediaStream(index=1, codec_type="audio", codec_name="aac"),
            ),
        )
    )
    monkeypatch.setattr("reels_to_text.agent_collection.probe_video", probe)

    def prepare(**options):
        mode = options.pop("evidence_mode", "text-supported")
        return preflight_agent(
            source,
            tmp_path / "runs",
            settings=AgentSettings(home=str(tmp_path), evidence_mode=mode),
            speech_settings=TranscriptionSettings(model="synthetic-local"),
            **{"supplied_subtitles": subtitle, "description_file": description, **options},
        )

    return prepare, source, subtitle, description


def test_preflight_snapshots_authorized_files_and_hashes(intake):
    prepare, source, subtitle, description = intake
    originals = {path: path.read_bytes() for path in (source, subtitle, description)}
    bound = prepare()
    assert bound.source.sha256 == hashlib.sha256(originals[source]).hexdigest()
    assert bound.supplied_subtitles.source.sha256 == hashlib.sha256(originals[subtitle]).hexdigest()
    assert (
        bound.description.evidence[0].source.sha256
        == hashlib.sha256(originals[description]).hexdigest()
    )
    assert all(path.read_bytes() == raw for path, raw in originals.items())
    subtitle.unlink()
    description.unlink()
    assert bound.supplied_subtitles.evidence[0].text == "Caption"
    assert bound.description.evidence[0].text.startswith(" Description")
    assert bound.run_directory.is_dir()


@pytest.mark.parametrize("kind", ["subtitles", "description", "profile", "output"])
def test_preflight_rejects_bad_auxiliary_profile_or_output(intake, tmp_path, kind):
    prepare, _, subtitle, description = intake
    options = {}
    if kind == "subtitles":
        subtitle.write_text("not subtitles", encoding="utf-8")
    elif kind == "description":
        description.write_bytes(b"\xff")
    elif kind == "profile":
        options["profile"] = tmp_path / "missing.json"
    else:
        (tmp_path / "runs").write_text("not a directory", encoding="utf-8")
    with pytest.raises((MediaStageError, RuntimeError)):
        prepare(**options)
    if kind != "output":
        assert not (tmp_path / "runs").exists()


def empty_subtitles():
    return SubtitleCollection(
        embedded=SubtitleTrackResult(status="absent"),
        supplied=SubtitleTrackResult(status="absent"),
    ).model_dump_json()


def test_paired_evaluation_reuses_only_retained_evidence_for_replay(intake, monkeypatch, tmp_path):
    from reels_to_text import evaluation
    from reels_to_text.attempts import InterpretationAttempt
    from reels_to_text.copilot_adapter import CopilotInterpreter
    from reels_to_text.rendering import validate_and_render

    prepare, *_ = intake
    bound = prepare()
    operations = []
    calls = []

    async def worker(request):
        operations.append(request.operation)
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        return TranscriptionResult(
            status="no_speech", evidence=[], settings=request.speech_settings, elapsed_seconds=0.0
        ).model_dump_json()

    async def controller(dispatcher):
        dispatcher.before_submit("controller", None, "synthetic", ())
        resources = dispatcher.catalog.resources
        await dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        await dispatcher.dispatch("speech_to_text", {"video_id": resources.video_id})
        await dispatcher.dispatch("read_description", {"description_id": resources.description_id})
        await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        return dispatcher.finish()

    async def interpret(adapter, bundle, *, frame_root, profile):
        assert adapter.transport_retries == 0
        adapter.before_submit("interpreter", None, "same input", ())
        attempt = InterpretationAttempt.create(
            adapter.output_directory,
            model=adapter.settings.model,
            profile=profile,
            profile_instructions=profile.to_instructions(),
            system_instructions="synthetic",
            evidence_mode=adapter.evidence_mode,
        )
        attempt.received_response()
        return attempt.complete(
            validate_and_render(
                '{"schema_version":2,"recommendations":[]}', bundle, no_visual_analysis=True
            )
        )

    monkeypatch.setattr(evaluation, "code_identity", lambda _: {"revision": "synthetic"})
    monkeypatch.setattr(evaluation, "bind_case", lambda *_: prepare())
    monkeypatch.setattr(evaluation, "AgentCollection", lambda b: AgentCollection(b, worker=worker))
    monkeypatch.setattr(evaluation, "run_controller", controller)
    monkeypatch.setattr(CopilotInterpreter, "extract_recommendations", interpret)
    case = {
        "case_id": "sample",
        "historical_exposure": "unknown",
        "video": {"sha256": "a" * 64},
        "description": {"sha256": "b" * 64},
    }
    report = asyncio.run(
        evaluation.evaluate_pairs(
            tmp_path,
            tmp_path,
            [case],
            bound.settings,
            bound.speech_settings,
            include_replay=True,
            admit=lambda *_: lambda layer, *_: calls.append(layer),
            publish=lambda _: None,
        )
    )
    assert operations == ["extract_subtitles", "speech_to_text"] * 2
    assert calls == ["interpreter", "controller", "interpreter", "interpreter", "interpreter"]
    assert all(row["result"] == "empty" for row in report["runs"])
    assert [p["timing"] for p in report["pairs"]] == ["full", "retained_only"]
    assert all(not p["confounded"] for p in report["pairs"])
    assert len(report["configurations"]) == 1
    assert all(not row["trace"] for row in report["runs"][2:])


def test_interpretation_freezes_complete_evidence_and_rejects_later_changes(intake, monkeypatch):
    from reels_to_text.bundles import load_manifest
    from reels_to_text.copilot_adapter import CopilotInterpreter
    from reels_to_text.interpretation import ResultValidationError

    prepare, *_ = intake
    bound = prepare()
    observed = []

    async def interpret(adapter, bundle, *, frame_root, profile):
        assert load_manifest(frame_root).bundle == bundle
        assert {item.kind for item in bundle.evidence} == {"supplied_subtitle", "post_description"}
        observed.append(bundle.model_copy(deep=True))
        collection.evidence.clear()
        raise ResultValidationError("Synthetic invalid result")

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        return TranscriptionResult(
            status="no_speech", evidence=[], settings=request.speech_settings, elapsed_seconds=0.0
        ).model_dump_json()

    monkeypatch.setattr(CopilotInterpreter, "extract_recommendations", interpret)
    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        dispatcher = collection.dispatcher
        resources = bound.resources
        await dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        await dispatcher.dispatch("speech_to_text", {"video_id": resources.video_id})
        await dispatcher.dispatch("read_description", {"description_id": resources.description_id})
        with pytest.raises(AgentError, match="handler failed"):
            await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        assert load_manifest(bound.run_directory).bundle == observed[0]
        with pytest.raises(AgentError):
            dispatcher.finish()

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["none", "evidence", "profile"])
def test_saved_interpretation_reuse_is_bound_to_frozen_inputs(intake, monkeypatch, change):
    from reels_to_text.attempts import InterpretationAttempt
    from reels_to_text.copilot_adapter import CopilotInterpreter
    from reels_to_text.rendering import validate_and_render

    prepare, *_ = intake
    bound = prepare()

    async def interpret(adapter, bundle, *, frame_root, profile):
        assert adapter.transport_retries == 0
        attempt = InterpretationAttempt.create(
            adapter.output_directory,
            model=adapter.settings.model,
            profile=profile,
            profile_instructions=profile.to_instructions(),
            system_instructions="Synthetic",
        )
        attempt.received_response()
        return attempt.complete(
            validate_and_render(
                '{"schema_version":2,"recommendations":[]}', bundle, no_visual_analysis=True
            )
        )

    monkeypatch.setattr(CopilotInterpreter, "extract_recommendations", interpret)
    collection = AgentCollection(bound, worker=AsyncMock(return_value=empty_subtitles()))

    async def exercise():
        resources = bound.resources
        dispatcher = collection.dispatcher
        await dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        # A no-speech result is still required when audio exists.
        collection._worker = AsyncMock(
            return_value=TranscriptionResult(
                status="no_speech", evidence=[], settings=bound.speech_settings, elapsed_seconds=0.0
            ).model_dump_json()
        )
        await dispatcher.dispatch("speech_to_text", {"video_id": resources.video_id})
        await dispatcher.dispatch("read_description", {"description_id": resources.description_id})
        first = await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        if change == "evidence":
            collection.evidence.clear()
        elif change == "profile":
            bound.profile.name = "Changed"
        if change == "none":
            second = await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
            assert second.result_id == first.result_id
            assert second.cache_hit
        else:
            with pytest.raises(AgentError, match="changed"):
                await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        assert dispatcher.interpretation_calls == 1
        assert len(list((bound.run_directory / "attempts").iterdir())) == 1

    asyncio.run(exercise())


def test_text_handlers_preserve_disagreement_untimed_text_and_prerequisites(intake):
    prepare, _, subtitle, description = intake
    preflight = prepare()
    subtitle.unlink()
    description.unlink()
    spoken = TextEvidence(
        id="speech-001", kind="speech", text="Different ASR", start_seconds=0.0, end_seconds=1.0
    )

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        return TranscriptionResult(
            status="transcribed",
            evidence=[spoken],
            settings=request.speech_settings,
            language="en",
            elapsed_seconds=0.0,
        ).model_dump_json()

    worker = AsyncMock(side_effect=worker)
    collection = AgentCollection(preflight, worker=worker)
    dispatcher = collection.dispatcher
    resources = preflight.resources

    async def exercise():
        denied = await dispatcher.dispatch("speech_to_text", {"video_id": resources.video_id})
        assert denied.reason == "prerequisite"
        worker.assert_not_awaited()
        captions = await dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        assert captions.evidence.items[0].text == "Caption"
        assert "unverified" in captions.limitations[0]
        supplied = await dispatcher.dispatch(
            "read_description", {"description_id": resources.description_id}
        )
        assert supplied.evidence.items[0].text.startswith(" Description")
        assert "start_seconds" not in supplied.evidence.items[0].model_dump()
        early = await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        assert early.required_tools == ["speech_to_text"]
        speech = await dispatcher.dispatch("speech_to_text", {"video_id": resources.video_id})
        assert speech.evidence.items == [spoken]
        assert {item.text for item in collection.evidence if item.kind != "frame"} == {
            "Caption",
            "Different ASR",
            preflight.description.evidence[0].text,
        }

    asyncio.run(exercise())


@pytest.mark.parametrize("status", ["no_audio", "no_speech", "failure"])
def test_speech_absence_and_recognizer_failure_remain_distinct(intake, status):
    prepare, *_ = intake
    preflight = prepare(supplied_subtitles=None, description_file=None)
    if status == "no_audio":
        from dataclasses import replace

        preflight = replace(
            preflight,
            video=replace(preflight.video, streams=(preflight.video.streams[0],)),
            resources=preflight.resources.model_copy(update={"has_audio": False}),
        )

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        if status == "failure":
            raise AgentError("Local recognizer failed; no alternate provider.")
        return TranscriptionResult(
            status=status, evidence=[], settings=request.speech_settings, elapsed_seconds=0.0
        ).model_dump_json()

    collection = AgentCollection(preflight, worker=worker)

    async def exercise():
        arguments = {"video_id": preflight.resources.video_id}
        await collection.dispatcher.dispatch("extract_subtitles", arguments)
        speech = await collection.dispatcher.dispatch("speech_to_text", arguments)
        assert speech.status == status
        assert speech.evidence is None

    if status == "failure":
        with pytest.raises(AgentError, match="recognizer failed"):
            asyncio.run(exercise())
        assert collection.dispatcher.state == "failed"
        assert collection.speech is None
    else:
        asyncio.run(exercise())


@pytest.mark.parametrize(
    ("operation", "function"),
    [
        ("extract_subtitles", "collect_subtitles"),
        ("speech_to_text", "transcribe_video"),
    ],
)
def test_worker_delegates_to_shared_collectors(intake, monkeypatch, operation, function):
    prepare, *_ = intake
    bound = prepare()
    expected = Mock()
    expected.model_dump_json.return_value = "{}"
    handler = Mock(return_value=[] if operation == "sample_frames" else expected)
    monkeypatch.setattr(f"reels_to_text.agent_worker.{function}", handler)
    request = CollectionRequest(
        operation=operation,
        source=str(bound.video.path),
        duration_seconds=bound.video.duration_seconds,
        video_stream_index=0,
        streams=list(bound.video.streams),
        run_directory=str(bound.run_directory),
        ffmpeg="ffmpeg",
        ffprobe="ffprobe",
        media_timeout_seconds=120.0,
        speech_settings=bound.speech_settings,
    )
    if operation == "sample_frames":
        from reels_to_text.models import FrameEvidence

        handler.return_value = [
            FrameEvidence(id="frame-001", kind="frame", timestamp_seconds=0.0, path="frames\\1.jpg")
        ]
    result = collect(request)
    handler.assert_called_once()
    assert handler.call_args.args[0].path == bound.video.path
    if operation != "sample_frames":
        assert result is expected


@pytest.mark.parametrize("mode", ["text-supported", "multimodal"])
def test_optional_frames_preserve_original_timestamps_and_scope(
    intake, mode, monkeypatch, fake_zakira_binding, fake_visual_provenance
):
    from reels_to_text.models import FrameEvidence
    from reels_to_text.zakira import ZakiraFrameCollection

    prepare, *_ = intake
    monkeypatch.setattr(
        "reels_to_text.agent_collection.preflight_zakira", Mock(return_value=fake_zakira_binding)
    )
    bound = prepare(evidence_mode=mode)
    frames = [
        FrameEvidence(
            id=f"frame-{number:03d}",
            kind="frame",
            timestamp_seconds=timestamp,
            path=f"frames\\frame-{number:03d}.jpg",
        )
        for number, timestamp in enumerate((0.0, 1.0, 2.0), start=1)
    ]
    for frame in frames:
        path = bound.run_directory / frame.path
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"synthetic frame")
    worker = AsyncMock()
    if mode == "multimodal":
        worker.return_value = ZakiraFrameCollection(
            evidence=frames, provenance=fake_visual_provenance(bound, frames)
        ).model_dump_json()
    collection = AgentCollection(bound, worker=worker)
    assert "No visual analysis" in collection.limitations[0]

    async def exercise():
        outcome = await collection.dispatcher.dispatch(
            "sample_frames", {"video_id": bound.resources.video_id}
        )
        if mode == "text-supported":
            assert outcome.reason == "scope"
            worker.assert_not_awaited()
            assert collection.evidence == []
            assert "No visual analysis" in collection.limitations[0]
        else:
            assert [item.timestamp_seconds for item in outcome.evidence.items] == [0.0, 1.0, 2.0]
            assert collection.evidence == frames
            assert "not OCR" in collection.limitations[0]

    asyncio.run(exercise())


@pytest.mark.parametrize("limit", [1024, 65536])
@pytest.mark.parametrize("kind", ["post_description", "speech"])
def test_pages_preserve_oversized_unicode_evidence_without_truncation(intake, limit, kind):
    from dataclasses import replace

    from reels_to_text.agent_tools import TextFragment

    prepare, _, _, description = intake
    text = " \u05e9\u05dc\u05d5\u05dd \U0001f600\n" * 4200
    if kind == "post_description":
        # A legal supplied description can exceed the tool reply limit once enveloped.
        description.write_bytes(text.encode("utf-8"))
    bound = prepare()
    bound = replace(
        bound,
        settings=bound.settings.model_copy(
            update={"max_tool_reply_bytes": limit, "max_tool_invocations": 1000}
        ),
    )

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        return TranscriptionResult(
            status="transcribed",
            evidence=[
                TextEvidence(
                    id="speech-001",
                    kind="speech",
                    text=text,
                    start_seconds=0.25,
                    end_seconds=1.75,
                )
            ],
            settings=request.speech_settings,
            elapsed_seconds=0.0,
        ).model_dump_json()

    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        if kind == "speech":
            await collection.dispatcher.dispatch(
                "extract_subtitles", {"video_id": bound.resources.video_id}
            )
        outcome = await collection.dispatcher.dispatch(
            "read_description" if kind == "post_description" else "speech_to_text",
            {"description_id": bound.resources.description_id}
            if kind == "post_description"
            else {"video_id": bound.resources.video_id},
        )
        pieces = []
        expected_offset = 0
        while True:
            assert len(outcome.model_dump_json().encode("utf-8")) <= limit
            page = outcome.evidence
            for item in page.items:
                if isinstance(item, TextFragment):
                    assert item.character_offset == expected_offset
                    assert item.id == (
                        "description-001" if kind == "post_description" else "speech-001"
                    )
                    assert item.start_seconds == (None if kind == "post_description" else 0.25)
                    assert item.end_seconds == (None if kind == "post_description" else 1.75)
                pieces.append(item.text)
                expected_offset += len(item.text)
            if page.next_page is None:
                break
            outcome = await collection.dispatcher.dispatch(
                "read_evidence",
                {
                    "evidence_set_id": page.evidence_set_id,
                    "page": page.next_page,
                    "page_size": page.page_size,
                },
            )
        original = next(item for item in collection.evidence if item.kind == kind)
        assert "".join(pieces) == original.text
        assert original.text == (text if kind == "post_description" else text.strip())

    asyncio.run(exercise())


def test_concurrent_repeated_speech_is_single_flight_and_counts_cache_hits(intake):
    prepare, *_ = intake
    bound = prepare()
    entered = asyncio.Event()
    release = asyncio.Event()

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        entered.set()
        await release.wait()
        return TranscriptionResult(
            status="transcribed",
            evidence=[
                TextEvidence(
                    id="speech-001",
                    kind="speech",
                    text="Original speech",
                    start_seconds=0.0,
                    end_seconds=1.0,
                )
            ],
            settings=request.speech_settings,
            elapsed_seconds=0.0,
        ).model_dump_json()

    worker = AsyncMock(side_effect=worker)
    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        arguments = {"video_id": bound.resources.video_id}
        await collection.dispatcher.dispatch("extract_subtitles", arguments)
        first = asyncio.create_task(collection.dispatcher.dispatch("speech_to_text", arguments))
        await entered.wait()
        second = asyncio.create_task(collection.dispatcher.dispatch("speech_to_text", arguments))
        await asyncio.sleep(0)
        assert worker.await_count == 2  # One subtitle worker and one recognition worker.
        release.set()
        outcomes = await asyncio.gather(first, second)
        third = await collection.dispatcher.dispatch("speech_to_text", arguments)
        assert not outcomes[0].cache_hit
        assert outcomes[1].cache_hit and third.cache_hit
        assert outcomes[0].evidence == outcomes[1].evidence == third.evidence
        assert len({outcome.operation_id for outcome in [*outcomes, third]}) == 3

    asyncio.run(exercise())
    assert worker.await_count == 2
    assert len([item for item in collection.evidence if item.kind == "speech"]) == 1
    assert collection.dispatcher.invocation_count == 4
    assert [trace.cache_hit for trace in collection.dispatcher.trace] == [False, False, True, True]


@pytest.mark.parametrize("change", ["speech", "frames", "profile", "dispatcher", "source"])
def test_changed_binding_cannot_reuse_completed_stages(intake, change):
    prepare, source, *_ = intake
    bound = prepare()
    worker = AsyncMock(return_value=empty_subtitles())
    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        arguments = {"video_id": bound.resources.video_id}
        await collection.dispatcher.dispatch("extract_subtitles", arguments)
        if change == "speech":
            bound.speech_settings.language = "he"
        elif change == "frames":
            bound.frame_settings.interval_seconds = 1.0
        elif change == "profile":
            bound.profile.categories.append("Changed")
        elif change == "dispatcher":
            collection.dispatcher.settings = bound.settings.model_copy(
                update={"evidence_mode": "multimodal"}
            )
        else:
            source.write_bytes(b"Changed source")
        await collection.dispatcher.dispatch(
            "speech_to_text" if change == "source" else "extract_subtitles", arguments
        )

    with pytest.raises(AgentError, match="changed|no longer match"):
        asyncio.run(exercise())
    assert collection.dispatcher.state == "failed"
    worker.assert_awaited_once()


def test_failed_stage_is_not_cached_as_absence_or_retried(intake):
    prepare, *_ = intake
    worker = AsyncMock(side_effect=AgentError("Recognition unavailable."))
    collection = AgentCollection(prepare(), worker=worker)

    async def exercise():
        for _ in range(2):
            with pytest.raises(AgentError):
                await collection.dispatcher.dispatch(
                    "extract_subtitles", {"video_id": collection.preflight.resources.video_id}
                )

    asyncio.run(exercise())
    worker.assert_awaited_once()
    assert collection._cache == {}
    assert collection.subtitles is None


def test_sidecar_retains_partial_evidence_scope_metadata_and_safe_trace(intake):
    from reels_to_text.agent_state import load_agent_state

    prepare, *_ = intake
    collection = AgentCollection(prepare(), worker=AsyncMock(return_value=empty_subtitles()))
    run = collection.preflight.run_directory
    initial = load_agent_state(run)
    assert initial.stages.speech_to_text.status == "not_run"
    assert initial.speech is None
    assert initial.visual_analysis == "not_collected"
    assert any(
        item.tool == "sample_frames" and item.reason == "text_scope" for item in initial.omissions
    )
    assert initial.controller_usage.input_tokens is None
    assert initial.interpreter_usage.provider_units is None

    async def exercise():
        resources = collection.preflight.resources
        await collection.dispatcher.dispatch(
            "read_description", {"description_id": resources.description_id}
        )
        await collection.dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        await collection.dispatcher.dispatch("extract_subtitles", {"video_id": resources.video_id})
        await collection.dispatcher.dispatch(
            "read_description",
            {"description_id": resources.description_id, "credential": "must-not-retain"},
        )

    asyncio.run(exercise())
    saved = load_agent_state(run)
    assert saved.stages.extract_subtitles.status == "collected"
    assert saved.stages.read_description.status == "collected"
    assert saved.stages.speech_to_text.status == "not_run"
    assert saved.bundle == collection.bundle
    assert saved.supplied_subtitles.source == collection.preflight.supplied_subtitles.source
    assert saved.invocation_count == 4
    assert saved.trace[2].cache_hit
    assert saved.trace[3].outcome == "invalid_arguments"
    raw = (run / "agent-run.json").read_text(encoding="utf-8")
    assert "must-not-retain" not in raw
    assert '"home"' not in raw
    assert "private_reasoning" not in raw
    assert not (run / "manifest.json").exists()  # Freeze/publication belongs to group 3.


def test_sidecar_records_selected_failure_and_owned_audio_before_worker(intake):
    from reels_to_text.agent_state import load_agent_state

    prepare, *_ = intake
    bound = prepare()

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        running = load_agent_state(bound.run_directory)
        assert running.stages.speech_to_text.status == "running"
        assert running.owned_media[0].path == "temporary-media\\audio.wav"
        assert running.speech is None
        raise AgentError("raw diagnostic contains secret-provider-detail")

    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        arguments = {"video_id": bound.resources.video_id}
        await collection.dispatcher.dispatch("extract_subtitles", arguments)
        await collection.dispatcher.dispatch("speech_to_text", arguments)

    with pytest.raises(AgentError):
        asyncio.run(exercise())
    saved = load_agent_state(bound.run_directory)
    assert saved.state == saved.termination_reason == "failed"
    assert saved.stages.speech_to_text.status == "failed"
    assert saved.speech is None
    assert len(saved.owned_media) == 1
    assert "secret-provider-detail" not in (bound.run_directory / "agent-run.json").read_text()


@pytest.mark.parametrize("failure", ["fsync", "rename"])
def test_atomic_checkpoint_failure_preserves_previous_record_and_stops_run(
    intake, monkeypatch, failure
):
    from reels_to_text.agent_state import load_agent_state

    prepare, *_ = intake
    worker = AsyncMock(return_value=empty_subtitles())
    collection = AgentCollection(prepare(), worker=worker)
    path = collection.preflight.run_directory / "agent-run.json"
    before = path.read_bytes()
    error = Mock(side_effect=OSError("storage failure"))
    if failure == "fsync":
        monkeypatch.setattr("reels_to_text.agent_state.os.fsync", error)
    else:
        from pathlib import Path

        monkeypatch.setattr(Path, "replace", error)
    with pytest.raises(AgentError, match="checkpoint"):
        asyncio.run(
            collection.dispatcher.dispatch(
                "extract_subtitles", {"video_id": collection.preflight.resources.video_id}
            )
        )
    worker.assert_not_awaited()
    assert collection.dispatcher.state == "failed"
    assert path.read_bytes() == before
    assert load_agent_state(path.parent).stages.extract_subtitles.status == "not_run"


@pytest.mark.parametrize("injection", ["private_reasoning", "credentials", "raw_diagnostics"])
def test_sidecar_schema_rejects_untyped_provider_or_secret_fields(intake, injection):
    from pydantic import ValidationError

    from reels_to_text.agent_state import AgentRunRecord, load_agent_state

    prepare, *_ = intake
    collection = AgentCollection(prepare())
    data = load_agent_state(collection.preflight.run_directory).model_dump()
    data[injection] = "not accepted"
    with pytest.raises(ValidationError):
        AgentRunRecord.model_validate(data)


def test_real_local_worker_uses_shared_no_audio_path_without_model_or_media_tools(intake):
    from dataclasses import replace

    from reels_to_text.agent_collection import run_collection_worker
    from reels_to_text.agent_worker import CollectionRequest

    prepare, *_ = intake
    bound = prepare()
    video = replace(bound.video, streams=(bound.video.streams[0],))
    request = CollectionRequest(
        operation="speech_to_text",
        source=str(video.path),
        duration_seconds=video.duration_seconds,
        video_stream_index=0,
        streams=list(video.streams),
        run_directory=str(bound.run_directory),
        ffmpeg="nonexistent-ffmpeg",
        ffprobe="nonexistent-ffprobe",
        media_timeout_seconds=1.0,
        speech_settings=bound.speech_settings,
    )
    raw = asyncio.run(run_collection_worker(request))
    result = TranscriptionResult.model_validate_json(raw)
    assert result.status == "no_audio"
    assert result.evidence == []
    assert result.temporary_audio_path is None
    assert not (bound.run_directory / "temporary-media").exists()


@pytest.mark.parametrize("page_size", [1, 20, 100])
def test_paging_many_original_cues_preserves_all_ids_at_every_page_size(intake, page_size):
    from reels_to_text.agent_evidence import EvidenceRegistry
    from reels_to_text.agent_tools import BoundToolCatalog, SpeechOutcome

    prepare, *_ = intake
    registry = EvidenceRegistry(BoundToolCatalog(prepare().resources), 65536)
    evidence = [
        TextEvidence(
            id=f"speech-{number:03d}",
            kind="speech",
            text=f"Cue {number}",
            start_seconds=0.0,
            end_seconds=1.0,
        )
        for number in range(230)
    ]
    initial = registry.publish(
        SpeechOutcome(operation_id="operation_" + "0" * 32, status="transcribed"), evidence
    )
    index = 0
    items = []
    while True:
        page = registry.page(initial.evidence.evidence_set_id, index, page_size)
        assert 0 < len(page.items) <= page_size
        items.extend(page.items)
        if page.next_page is None:
            break
        index = page.next_page
    assert items == evidence
    items[0].text = "Changed returned object"
    assert registry.page(initial.evidence.evidence_set_id, 0, page_size).items[0].text == "Cue 0"


def test_valid_empty_supplied_track_is_retained_without_claiming_cues(intake, tmp_path):
    from reels_to_text.agent_state import load_agent_state

    prepare, *_ = intake
    subtitles = tmp_path / "empty.vtt"
    subtitles.write_bytes(b"WEBVTT\n\n")
    bound = prepare(supplied_subtitles=subtitles)
    collection = AgentCollection(bound, worker=AsyncMock(return_value=empty_subtitles()))
    outcome = asyncio.run(
        collection.dispatcher.dispatch("extract_subtitles", {"video_id": bound.resources.video_id})
    )
    assert outcome.status == "empty"
    assert outcome.evidence is None
    state = load_agent_state(bound.run_directory)
    assert state.supplied_subtitles.status == "empty"
    assert (
        state.supplied_subtitles.source.sha256 == hashlib.sha256(subtitles.read_bytes()).hexdigest()
    )


def test_invalid_video_fails_without_creating_run(intake, monkeypatch, tmp_path):
    prepare, *_ = intake
    monkeypatch.setattr(
        "reels_to_text.agent_collection.probe_video",
        Mock(side_effect=MediaStageError("probe", "Video duration is invalid.")),
    )
    with pytest.raises(MediaStageError, match="duration"):
        prepare()
    assert not (tmp_path / "runs").exists()


def test_changed_source_during_worker_is_explicit_failure_without_publishing(intake):
    prepare, source, *_ = intake

    async def worker(_):
        source.write_bytes(b"Changed during collection")
        return empty_subtitles()

    collection = AgentCollection(prepare(), worker=worker)
    with pytest.raises(AgentError, match="changed during"):
        asyncio.run(
            collection.dispatcher.dispatch(
                "extract_subtitles", {"video_id": collection.preflight.resources.video_id}
            )
        )
    assert collection.evidence == []


def test_invalid_worker_absence_is_failed_and_never_cached(intake):
    from reels_to_text.agent_state import load_agent_state

    prepare, *_ = intake
    bound = prepare()

    async def worker(request):
        if request.operation == "extract_subtitles":
            return empty_subtitles()
        return TranscriptionResult(
            status="no_audio",
            evidence=[],
            settings=request.speech_settings,
            elapsed_seconds=0.0,
        ).model_dump_json()

    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        arguments = {"video_id": bound.resources.video_id}
        await collection.dispatcher.dispatch("extract_subtitles", arguments)
        await collection.dispatcher.dispatch("speech_to_text", arguments)

    with pytest.raises(AgentError, match="audio availability"):
        asyncio.run(exercise())
    assert not any(key.startswith("speech_to_text:") for key in collection._cache)
    assert load_agent_state(bound.run_directory).stages.speech_to_text.status == "failed"


@pytest.mark.parametrize("change", ["none", "version", "settings", "executable"])
def test_visual_cache_is_single_flight_and_bound_to_backend(
    intake, monkeypatch, fake_zakira_binding, fake_visual_provenance, change
):
    from pathlib import Path

    from reels_to_text.agent_state import load_agent_state
    from reels_to_text.models import FrameEvidence
    from reels_to_text.zakira import STAGED_VIDEO, ZakiraFrameCollection

    monkeypatch.setattr(
        "reels_to_text.agent_collection.preflight_zakira", Mock(return_value=fake_zakira_binding)
    )
    prepare, *_ = intake
    bound = prepare(evidence_mode="multimodal")
    frames = [
        FrameEvidence(
            id=f"frame-{index:06d}",
            kind="frame",
            timestamp_seconds=timestamp,
            path=f"zakira/anchors/{index}.jpg",
        )
        for index, timestamp in enumerate((0.0, 1.0, 2.0), start=1)
    ]
    response = ZakiraFrameCollection(
        evidence=frames, provenance=fake_visual_provenance(bound, frames)
    )
    entered, release = asyncio.Event(), asyncio.Event()

    async def worker(request):
        assert request.zakira == bound.zakira
        entered.set()
        await release.wait()
        return response.model_dump_json()

    worker = AsyncMock(side_effect=worker)
    collection = AgentCollection(bound, worker=worker)

    async def exercise():
        arguments = {"video_id": bound.resources.video_id}
        first = asyncio.create_task(collection.dispatcher.dispatch("sample_frames", arguments))
        await entered.wait()
        second = asyncio.create_task(collection.dispatcher.dispatch("sample_frames", arguments))
        release.set()
        one, two = await asyncio.gather(first, second)
        assert one.evidence == two.evidence
        assert not one.cache_hit and two.cache_hit
        worker.assert_awaited_once()
        saved = load_agent_state(bound.run_directory)
        assert saved.sidecar_version == 2
        assert saved.visual_frames == response.provenance
        assert [item.path for item in saved.owned_media] == [STAGED_VIDEO]
        assert saved.invocation_count == 2
        if change == "none":
            return
        if change == "version":
            bound.zakira.executable.version = "different"
        elif change == "settings":
            bound.zakira.settings.max_edge = 640
        else:
            Path(bound.zakira.executable.path).write_bytes(b"replaced executable")
        with pytest.raises(
            (AgentError, MediaStageError),
            match="handler failed" if change == "executable" else "changed",
        ):
            await collection.dispatcher.dispatch("sample_frames", arguments)
        worker.assert_awaited_once()

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["missing", "source", "mapping", "anchor"])
def test_invalid_frame_worker_never_publishes_subset(
    intake, monkeypatch, fake_zakira_binding, fake_visual_provenance, failure
):
    import json

    from reels_to_text.models import FrameEvidence
    from reels_to_text.zakira import ZakiraFrameCollection

    monkeypatch.setattr(
        "reels_to_text.agent_collection.preflight_zakira", Mock(return_value=fake_zakira_binding)
    )
    prepare, *_ = intake
    bound = prepare(evidence_mode="multimodal")
    frames = [
        FrameEvidence(
            id=f"frame-{index}",
            kind="frame",
            timestamp_seconds=float(index),
            path=f"zakira/anchors/{index}.jpg",
        )
        for index in range(2)
    ]
    provenance = fake_visual_provenance(bound, frames)
    response = ZakiraFrameCollection(evidence=frames, provenance=provenance).model_dump()
    if failure == "source":
        response["provenance"]["source"]["sha256"] = "f" * 64
    elif failure == "mapping":
        response["provenance"]["mappings"][0]["timestamp_seconds"] = 0.1
    elif failure == "anchor":
        response["provenance"]["mappings"][1]["role"] = "scene"
    else:
        response["provenance"] = None
    collection = AgentCollection(bound, worker=AsyncMock(return_value=json.dumps(response)))
    with pytest.raises(AgentError):
        asyncio.run(
            collection.dispatcher.dispatch("sample_frames", {"video_id": bound.resources.video_id})
        )
    assert collection.evidence == []
    assert collection._visual_frames is None
    assert not any(key.startswith("sample_frames:") for key in collection._cache)


def test_multimodal_dependency_failure_happens_before_run_or_controller(intake, monkeypatch):
    prepare, source, *_ = intake
    monkeypatch.setattr(
        "reels_to_text.agent_collection.preflight_zakira",
        Mock(side_effect=MediaStageError("frames", "Incompatible Zakira dependencies.")),
    )
    with pytest.raises(MediaStageError, match="Incompatible"):
        prepare(evidence_mode="multimodal")
    assert not (source.parent / "runs").exists()


def test_v1_agent_sidecar_remains_readable_without_inventing_visual_metadata(intake):
    import json

    from reels_to_text.agent_state import AgentRunRecord, load_agent_state

    prepare, *_ = intake
    bound = prepare()
    AgentCollection(bound)
    path = bound.run_directory / "agent-run.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["sidecar_version"] = 1
    del data["configuration"]["zakira"]
    del data["visual_frames"]
    del data["cleanup_errors"]
    del data["operational_errors"]
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    record = load_agent_state(bound.run_directory)
    assert type(record) is AgentRunRecord
    assert record.sidecar_version == 1
    assert not hasattr(record, "visual_frames")
    assert path.read_bytes() == before
    data["sidecar_version"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(MediaStageError, match="versioned"):
        load_agent_state(bound.run_directory)


@pytest.mark.parametrize("kind", ["agent", "speech", "frames"])
def test_preflight_revalidates_mutated_settings_before_model_or_workspace(intake, tmp_path, kind):
    from pydantic import ValidationError

    from reels_to_text.frames import FrameSamplingSettings

    _, source, *_ = intake
    settings = AgentSettings(home=str(tmp_path), evidence_mode="text-supported")
    speech = TranscriptionSettings(model="synthetic-local")
    frames = FrameSamplingSettings()
    if kind == "agent":
        settings = settings.model_copy(update={"run_timeout_seconds": float("inf")})
    elif kind == "speech":
        speech = speech.model_copy(update={"cpu_threads": 0})
    else:
        frames = frames.model_copy(update={"max_frames": 100})
    with pytest.raises(ValidationError):
        preflight_agent(
            source,
            tmp_path / "runs",
            settings=settings,
            speech_settings=speech,
            frame_settings=frames,
        )
    assert not (tmp_path / "runs").exists()
