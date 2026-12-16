import asyncio
from unittest.mock import AsyncMock

import pytest

from reels_to_text.sdk_lifecycle import abort_sdk_session, bounded_sdk_resource


@pytest.mark.parametrize("operation", ["close", "abort"])
def test_hung_sdk_shutdown_force_stops_runtime_and_drains_task(monkeypatch, operation):
    monkeypatch.setattr("reels_to_text.sdk_lifecycle.SHUTDOWN_SECONDS", 0.02)

    async def exercise():
        released = asyncio.Event()
        stopped = asyncio.Event()

        async def uncooperative(*_):
            try:
                await released.wait()
            except asyncio.CancelledError:
                await released.wait()
            finally:
                stopped.set()

        async def force():
            released.set()

        resource = AsyncMock()
        resource.__aenter__.return_value = resource
        resource.__aexit__.side_effect = uncooperative
        resource.abort.side_effect = uncooperative
        force_stop = AsyncMock(side_effect=force)
        with pytest.raises(TimeoutError):
            if operation == "close":
                async with bounded_sdk_resource(resource, force_stop=force_stop):
                    pass
            else:
                await abort_sdk_session(resource, force_stop=force_stop)
        force_stop.assert_awaited_once()
        assert stopped.is_set()

    asyncio.run(exercise())


def test_cancellation_during_sdk_teardown_waits_for_owned_shutdown():
    async def exercise():
        exiting, release, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        resource = AsyncMock()
        resource.__aenter__.return_value = resource

        async def close(*_):
            exiting.set()
            await release.wait()
            closed.set()

        resource.__aexit__.side_effect = close

        async def use():
            async with bounded_sdk_resource(resource):
                pass

        pending = asyncio.create_task(use())
        await exiting.wait()
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert closed.is_set()

    asyncio.run(exercise())


def test_cancelled_sdk_startup_still_force_stops_partially_started_runtime():
    async def exercise():
        starting = asyncio.Event()
        resource = AsyncMock()

        async def start():
            starting.set()
            await asyncio.sleep(10)

        resource.__aenter__.side_effect = start

        async def use():
            async with bounded_sdk_resource(resource, force_stop=resource.force_stop):
                pytest.fail("Cancelled startup must not yield a session.")

        pending = asyncio.create_task(use())
        await starting.wait()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        resource.force_stop.assert_awaited_once()
        resource.__aexit__.assert_not_awaited()

    asyncio.run(exercise())


def test_shutdown_drains_a_close_failure_unblocked_by_force_stop(monkeypatch):
    monkeypatch.setattr("reels_to_text.sdk_lifecycle.SHUTDOWN_SECONDS", 0.02)

    async def exercise():
        released = asyncio.Event()
        resource = AsyncMock()

        async def close(*_):
            await released.wait()
            raise RuntimeError("Simulated close failure after owned-runtime stop")

        async def force():
            released.set()

        resource.__aexit__.side_effect = close
        force_stop = AsyncMock(side_effect=force)
        with pytest.raises(RuntimeError, match="close failure"):
            async with bounded_sdk_resource(resource, force_stop=force_stop):
                pass
        force_stop.assert_awaited_once()

    asyncio.run(exercise())


def test_untyped_sdk_shutdown_error_is_safely_normalized_and_force_stopped():
    async def exercise():
        resource = AsyncMock()
        resource.__aexit__.side_effect = Exception("PRIVATE SDK shutdown payload")
        with pytest.raises(RuntimeError, match="Copilot session reported an error") as failed:
            async with bounded_sdk_resource(resource, force_stop=resource.force_stop):
                pass
        assert "PRIVATE" not in str(failed.value)
        resource.force_stop.assert_awaited_once()

    asyncio.run(exercise())
