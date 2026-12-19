import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from reels_to_text.agent import AgentDispatcher, AgentError, AgentSettings, run_controller
from reels_to_text.agent_tools import (
    DescriptionItem,
    DescriptionOutcome,
    EvidencePage,
    FrameItem,
    FramesOutcome,
    InterpretationOutcome,
    ReadEvidenceOutcome,
    RunResources,
    SpeechOutcome,
    SubtitlesOutcome,
)
from reels_to_text.attempts import InterpretationAttempt
from reels_to_text.models import ExtractionResult, TextEvidence
from reels_to_text.rendering import RecommendationReply

OPERATION = "operation_" + "a" * 32


def save_reply(directory):
    attempt = InterpretationAttempt.create(
        directory / "attempts",
        model="synthetic",
        profile=None,
        profile_instructions="Synthetic profile.",
        system_instructions="Synthetic instructions.",
    )
    attempt.received_response()
    return attempt.complete(
        RecommendationReply(
            result=ExtractionResult(schema_version=2, recommendations=[]),
            reply_he="\u05d0\u05d9\u05df \u05d4\u05de\u05dc\u05e6\u05d5\u05ea",
        )
    )


@pytest.fixture
def make_dispatcher(tmp_path):
    runs = []

    def make(*, options=None, resources=None, overrides=None, clock=None):
        run = tmp_path / f"run-{len(runs)}"
        run.mkdir()
        runs.append(run)
        settings = AgentSettings(
            home=str(tmp_path), evidence_mode="text-supported", **(options or {})
        )
        bound = RunResources.issue(
            **{"has_audio": True, "description_supplied": True, **(resources or {})}
        )

        def page(items):
            return EvidencePage(
                evidence_set_id=dispatcher.catalog.issue_evidence_set(), page=0, items=items
            )

        async def speech(_):
            return SpeechOutcome(
                operation_id=OPERATION,
                status="transcribed",
                evidence=page(
                    [
                        TextEvidence(
                            id="speech-1",
                            kind="speech",
                            text="Synthetic",
                            start_seconds=0.0,
                            end_seconds=1.0,
                        )
                    ]
                ),
            )

        async def description(_):
            return DescriptionOutcome(
                operation_id=OPERATION,
                status="collected",
                evidence=page([DescriptionItem(id="description-1", text="Synthetic")]),
            )

        async def frames(_):
            return FramesOutcome(
                operation_id=OPERATION,
                evidence=page([FrameItem(id="frame-1", timestamp_seconds=0.0)]),
            )

        async def read(arguments):
            return ReadEvidenceOutcome(
                operation_id=OPERATION,
                evidence=EvidencePage(
                    evidence_set_id=arguments.evidence_set_id, page=arguments.page, items=[]
                ),
            )

        handlers = {
            "extract_subtitles": AsyncMock(
                return_value=SubtitlesOutcome(operation_id=OPERATION, status="absent")
            ),
            "speech_to_text": AsyncMock(side_effect=speech),
            "read_description": AsyncMock(side_effect=description),
            "sample_frames": AsyncMock(side_effect=frames),
            "read_evidence": AsyncMock(side_effect=read),
            "interpret_evidence": AsyncMock(side_effect=lambda _: save_reply(run)),
        }
        handlers.update(overrides or {})
        dispatcher = AgentDispatcher(
            settings,
            bound,
            handlers,
            run_directory=run,
            **({"clock": clock} if clock is not None else {}),
        )
        return dispatcher, handlers

    return make


async def gather_required(dispatcher):
    bound = dispatcher.catalog.resources
    await dispatcher.dispatch("extract_subtitles", {"video_id": bound.video_id})
    await dispatcher.dispatch("speech_to_text", {"video_id": bound.video_id})
    await dispatcher.dispatch("read_description", {"description_id": bound.description_id})


def test_prerequisites_scope_and_unknown_arguments_do_not_invoke_handlers(make_dispatcher):
    dispatcher, handlers = make_dispatcher()
    bound = dispatcher.catalog.resources

    async def exercise():
        speech = await dispatcher.dispatch("speech_to_text", {"video_id": bound.video_id})
        assert speech.reason == "prerequisite"
        assert speech.required_tools == ["extract_subtitles"]
        frames = await dispatcher.dispatch("sample_frames", {"video_id": bound.video_id})
        assert frames.reason == "scope"
        interpretation = await dispatcher.dispatch("interpret_evidence", {"run_id": bound.run_id})
        assert set(interpretation.required_tools) == {
            "extract_subtitles",
            "speech_to_text",
            "read_description",
        }
        invalid = await dispatcher.dispatch(
            "read_description", {"description_id": bound.description_id, "path": "secret"}
        )
        assert invalid.reason == "invalid_arguments"
        unknown = await dispatcher.dispatch("shell " + "secret" * 100, {})
        assert unknown.reason == "unknown_tool"

    asyncio.run(exercise())
    assert dispatcher.invocation_count == 5
    assert dispatcher.trace[-1].tool == "unknown"
    assert "secret" not in repr(dispatcher.trace)
    for handler in handlers.values():
        handler.assert_not_awaited()


def test_success_freezes_evidence_and_reuses_saved_interpretation(make_dispatcher):
    dispatcher, handlers = make_dispatcher()
    bound = dispatcher.catalog.resources

    async def exercise():
        await gather_required(dispatcher)
        first = await dispatcher.dispatch("interpret_evidence", {"run_id": bound.run_id})
        second = await dispatcher.dispatch("interpret_evidence", {"run_id": bound.run_id})
        assert first.result_id == second.result_id
        assert first.operation_id != second.operation_id
        frozen = await dispatcher.dispatch("extract_subtitles", {"video_id": bound.video_id})
        assert frozen.reason == "frozen"
        saved = dispatcher.finish()
        assert saved.attempt_directory.is_relative_to(dispatcher.run_directory)
        assert saved.reply_he

    asyncio.run(exercise())
    assert dispatcher.state == "succeeded"
    assert dispatcher.interpretation_calls == 1
    handlers["interpret_evidence"].assert_awaited_once()


def test_free_form_completion_cannot_replace_saved_reply(make_dispatcher):
    dispatcher, _ = make_dispatcher()
    with pytest.raises(AgentError, match="without a durable"):
        dispatcher.finish()
    assert dispatcher.state == "failed"


def test_checkpoint_error_after_committed_success_is_separate(make_dispatcher):
    dispatcher, _ = make_dispatcher()
    resources = dispatcher.catalog.resources

    async def exercise():
        await gather_required(dispatcher)
        await dispatcher.dispatch("interpret_evidence", {"run_id": resources.run_id})
        dispatcher._checkpoint = Mock(side_effect=OSError("private storage diagnostic"))
        dispatcher.checkpoint()
        assert dispatcher.finish().reply_he

    asyncio.run(exercise())
    assert dispatcher.state == "succeeded"
    assert dispatcher.operational_errors == [
        "Cannot persist agent checkpoint after saved interpretation."
    ]


@pytest.mark.parametrize("kind", ["handle_only", "uncommitted", "foreign", "tampered"])
def test_interpretation_requires_matching_durable_run_outputs(make_dispatcher, tmp_path, kind):
    async def interpret(_):
        if kind == "handle_only":
            return InterpretationOutcome(operation_id=OPERATION, result_id="result_" + "a" * 32)
        saved = save_reply(dispatcher.run_directory if kind != "foreign" else tmp_path)
        if kind == "uncommitted":
            path = saved.attempt_directory / "attempt.json"
            path.write_text(
                path.read_text(encoding="utf-8").replace('"succeeded"', '"unvalidated"'),
                encoding="utf-8",
            )
        if kind == "tampered":
            (saved.attempt_directory / "reply.txt").write_text("different", encoding="utf-8")
        return saved

    dispatcher, _ = make_dispatcher(overrides={"interpret_evidence": interpret})

    async def exercise():
        await gather_required(dispatcher)
        await dispatcher.dispatch(
            "interpret_evidence", {"run_id": dispatcher.catalog.resources.run_id}
        )

    with pytest.raises(AgentError, match="durable"):
        asyncio.run(exercise())
    assert dispatcher.state == "failed"


def test_rejections_count_toward_hard_budget_and_stop_future_work(make_dispatcher):
    dispatcher, handlers = make_dispatcher(options={"max_tool_invocations": 2})

    async def exercise():
        for _ in range(2):
            await dispatcher.dispatch("shell", {})
        with pytest.raises(AgentError, match="budget"):
            await dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )

    asyncio.run(exercise())
    assert dispatcher.state == "failed"
    assert dispatcher.invocation_count == 3
    handlers["extract_subtitles"].assert_not_awaited()


def test_whole_run_deadline_expires_without_side_effects(make_dispatcher):
    clock = [0.0]
    dispatcher, handlers = make_dispatcher(clock=lambda: clock[0])
    clock[0] = 1801.0
    with pytest.raises(AgentError, match="deadline"):
        asyncio.run(
            dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )
        )
    handlers["extract_subtitles"].assert_not_awaited()
    assert dispatcher.state == "failed"


def test_stage_deadline_cancels_active_async_handler(make_dispatcher):
    cancelled = []

    async def slow(_):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    dispatcher, _ = make_dispatcher(
        options={"media_timeout_seconds": 0.01}, overrides={"extract_subtitles": slow}
    )
    with pytest.raises(AgentError, match="deadline"):
        asyncio.run(
            dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )
        )
    assert cancelled == [True]
    assert dispatcher.state == "failed"


@pytest.mark.parametrize("expire", ["queued", "binding"])
def test_deadline_is_rechecked_after_waiting_or_host_binding_validation(make_dispatcher, expire):
    clock = Mock(return_value=0.0)
    dispatcher, handlers = make_dispatcher(clock=clock)

    async def exercise():
        if expire == "queued":
            async with dispatcher._lock:
                pending = asyncio.create_task(
                    dispatcher.dispatch(
                        "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
                    )
                )
                await asyncio.sleep(0)
                clock.return_value = 2000.0
        else:
            dispatcher._validate_binding = lambda: setattr(clock, "return_value", 2000.0)
            pending = asyncio.create_task(
                dispatcher.dispatch(
                    "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
                )
            )
        with pytest.raises(AgentError, match="deadline"):
            await pending

    asyncio.run(exercise())
    handlers["extract_subtitles"].assert_not_awaited()


def test_controller_budget_denial_precedes_sdk_submission(make_dispatcher, monkeypatch):
    from contextlib import asynccontextmanager

    from reels_to_text.comparison_usage import BatchBudget

    dispatcher, _ = make_dispatcher()
    session = Mock(send_and_wait=AsyncMock())
    budget = BatchBudget(live=True, ceiling=2)
    dispatcher.before_submit = budget.admit("agent", False, {})
    dispatcher.before_submit("controller", session, "", ())
    dispatcher.before_submit("interpreter", session, "", ())

    @asynccontextmanager
    async def start(*_):
        yield session

    monkeypatch.setattr("reels_to_text.agent.controller_session", start)
    with pytest.raises(AgentError, match="did not complete"):
        asyncio.run(run_controller(dispatcher))
    session.send_and_wait.assert_not_awaited()


def test_controller_does_not_submit_after_session_setup_exhausts_run_deadline(
    make_dispatcher, monkeypatch
):
    from contextlib import asynccontextmanager

    clock = Mock(return_value=0.0)
    dispatcher, _ = make_dispatcher(clock=clock)
    session = AsyncMock()

    @asynccontextmanager
    async def start(*_):
        clock.return_value = 2000.0
        yield session

    monkeypatch.setattr("reels_to_text.agent.controller_session", start)
    with pytest.raises(AgentError, match="did not complete"):
        asyncio.run(run_controller(dispatcher))
    session.send_and_wait.assert_not_awaited()


def test_active_local_handler_finishes_teardown_before_controller_session_closes(
    make_dispatcher, monkeypatch
):
    from contextlib import asynccontextmanager

    async def exercise():
        entered, stopped = asyncio.Event(), asyncio.Event()
        tasks = []

        async def local(_):
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                await asyncio.sleep(0.01)
                stopped.set()

        dispatcher, _ = make_dispatcher(overrides={"extract_subtitles": local})

        @asynccontextmanager
        async def start(settings, dispatch):
            session = AsyncMock()

            async def send(*_, **__):
                tasks.append(
                    asyncio.create_task(
                        dispatch(
                            "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
                        )
                    )
                )
                await entered.wait()
                raise RuntimeError("Simulated controller transport failure")

            session.send_and_wait.side_effect = send
            try:
                yield session
            finally:
                assert stopped.is_set()

        monkeypatch.setattr("reels_to_text.agent.controller_session", start)
        with pytest.raises(AgentError, match="did not complete"):
            await run_controller(dispatcher)
        with pytest.raises(AgentError, match="stopped"):
            await tasks[0]

    asyncio.run(exercise())


def test_selected_stage_failure_is_terminal_and_diagnostics_are_safe(make_dispatcher):
    dispatcher, handlers = make_dispatcher(
        overrides={"speech_to_text": AsyncMock(side_effect=OSError("private provider details"))}
    )

    async def exercise():
        await dispatcher.dispatch(
            "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
        )
        with pytest.raises(AgentError, match="handler failed") as error:
            await dispatcher.dispatch(
                "speech_to_text", {"video_id": dispatcher.catalog.resources.video_id}
            )
        assert "private" not in str(error.value)
        with pytest.raises(AgentError, match="stopped"):
            await dispatcher.dispatch(
                "interpret_evidence", {"run_id": dispatcher.catalog.resources.run_id}
            )

    asyncio.run(exercise())
    assert dispatcher.state == "failed"
    handlers["interpret_evidence"].assert_not_awaited()


def test_missing_supplied_subtitles_cannot_be_reported_as_absent(make_dispatcher):
    dispatcher, _ = make_dispatcher(resources={"subtitles_supplied": True})
    with pytest.raises(AgentError, match="omitted explicitly supplied"):
        asyncio.run(
            dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )
        )


@pytest.mark.parametrize("mode", ["foreign", "visual", "oversized"])
def test_foreign_or_visual_evidence_and_oversized_replies_fail_closed(make_dispatcher, mode):
    async def description(_):
        return DescriptionOutcome(
            operation_id=OPERATION,
            status="collected",
            evidence=EvidencePage(
                evidence_set_id=(
                    "evidence_" + "b" * 32
                    if mode == "foreign"
                    else dispatcher.catalog.issue_evidence_set()
                ),
                page=0,
                items=(
                    [FrameItem(id="frame-1", timestamp_seconds=0.0)]
                    if mode == "visual"
                    else [DescriptionItem(id="description-1", text="x" * 2000)]
                ),
            ),
        )

    dispatcher, _ = make_dispatcher(
        options={"max_tool_reply_bytes": 1024}, overrides={"read_description": description}
    )
    with pytest.raises(AgentError):
        asyncio.run(
            dispatcher.dispatch(
                "read_description",
                {"description_id": dispatcher.catalog.resources.description_id},
            )
        )
    assert dispatcher.trace[-1].outcome == "failed"


def test_budget_exhaustion_cancels_inflight_handler(make_dispatcher):
    async def exercise():
        entered = asyncio.Event()
        cancelled = asyncio.Event()

        async def slow(_):
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        dispatcher, _ = make_dispatcher(
            options={"max_tool_invocations": 1}, overrides={"extract_subtitles": slow}
        )
        pending = asyncio.create_task(
            dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )
        )
        await entered.wait()
        with pytest.raises(AgentError, match="budget"):
            await dispatcher.dispatch("shell", {})
        with pytest.raises(AgentError, match="stopped"):
            await pending
        assert cancelled.is_set()
        assert dispatcher.state == "failed"

    asyncio.run(exercise())


def test_controller_ignores_free_form_response_and_does_not_retry(make_dispatcher, monkeypatch):
    from contextlib import asynccontextmanager

    calls = []

    @asynccontextmanager
    async def fake_session(settings, dispatch):
        session = AsyncMock()
        session.send_and_wait.return_value = "Here are invented recommendations"
        calls.append(session)
        yield session

    monkeypatch.setattr("reels_to_text.agent.controller_session", fake_session)
    dispatcher, _ = make_dispatcher()
    with pytest.raises(AgentError, match="did not complete"):
        asyncio.run(run_controller(dispatcher))
    assert dispatcher.controller_requests == 1
    assert dispatcher.state == "failed"
    assert calls[0].send_and_wait.await_count == 1
    assert str(dispatcher.run_directory) not in calls[0].send_and_wait.call_args.args[0]


def test_silent_video_can_finalize_without_recognition_or_description(make_dispatcher):
    dispatcher, handlers = make_dispatcher(
        resources={"has_audio": False, "description_supplied": False}
    )

    async def exercise():
        await dispatcher.dispatch(
            "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
        )
        await dispatcher.dispatch(
            "interpret_evidence", {"run_id": dispatcher.catalog.resources.run_id}
        )
        assert dispatcher.finish().reply_he

    asyncio.run(exercise())
    handlers["speech_to_text"].assert_not_awaited()
    handlers["read_description"].assert_not_awaited()


def test_external_cancellation_is_terminal_and_cancels_handler(make_dispatcher):
    async def exercise():
        entered = asyncio.Event()
        cancelled = asyncio.Event()

        async def slow(_):
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        dispatcher, _ = make_dispatcher(overrides={"extract_subtitles": slow})
        task = asyncio.create_task(
            dispatcher.dispatch(
                "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
            )
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled.is_set()
        assert dispatcher.state == "cancelled"

    asyncio.run(exercise())


def test_changed_saved_reply_is_not_returned_on_finish(make_dispatcher):
    dispatcher, _ = make_dispatcher()

    async def exercise():
        await gather_required(dispatcher)
        await dispatcher.dispatch(
            "interpret_evidence", {"run_id": dispatcher.catalog.resources.run_id}
        )
        saved = dispatcher.finish()
        (saved.attempt_directory / "reply.txt").unlink()
        with pytest.raises(AgentError, match="matching durable"):
            dispatcher.finish()

    asyncio.run(exercise())


def test_cancellation_racing_with_durable_commit_adopts_the_saved_reply(make_dispatcher):
    async def exercise():
        dispatcher, _ = make_dispatcher(
            resources={"has_audio": False, "description_supplied": False}
        )
        await dispatcher.dispatch(
            "extract_subtitles", {"video_id": dispatcher.catalog.resources.video_id}
        )

        async def commit(_):
            saved = save_reply(dispatcher.run_directory)
            pending.cancel()
            return saved

        dispatcher._handlers["interpret_evidence"] = commit
        pending = asyncio.create_task(
            dispatcher.dispatch(
                "interpret_evidence", {"run_id": dispatcher.catalog.resources.run_id}
            )
        )
        outcome = await pending
        assert outcome.status == "succeeded"
        assert dispatcher.state == "succeeded"
        assert dispatcher.finish().reply_he
        assert dispatcher.interpretation_calls == 1
        assert dispatcher.finish().operational_errors == ["Run stopped after saved interpretation."]

    asyncio.run(exercise())


def test_readme_offline_example_uses_no_controller(monkeypatch, capsys):
    def unexpected(*args, **kwargs):
        pytest.fail("The documented offline example must not create a controller.")

    monkeypatch.setattr("reels_to_text.agent.controller_session", unexpected)
    readme = Path(__file__).resolve().parents[1] / "README.md"
    section = (
        readme.read_text(encoding="utf-8")
        .split("### Experimental agent foundation (Python API)", 1)[1]
        .split("### Downloading public reels", 1)[0]
    )
    example = section.split("```python\n", 1)[1].split("```", 1)[0]
    exec(compile(example, str(readme), "exec"), {"__name__": "__main__"})
    assert capsys.readouterr().out == "Offline dispatch complete; no media or model calls.\n"
