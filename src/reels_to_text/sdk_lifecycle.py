"""Bound graceful SDK shutdown and use the pinned SDK's owned-runtime fallback."""

import asyncio
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import TYPE_CHECKING, Literal, Protocol, TypeVar

if TYPE_CHECKING:
    from copilot import CopilotSession

T = TypeVar("T")
SHUTDOWN_SECONDS = 5.0


class SubmissionHook(Protocol):
    def __call__(
        self,
        layer: Literal["controller", "interpreter"],
        session: "CopilotSession",
        prompt: str,
        images: tuple[bytes, ...],
    ) -> None: ...


@asynccontextmanager
async def sdk_errors() -> AsyncIterator[None]:
    from copilot._jsonrpc import JsonRpcError

    try:
        yield
    except JsonRpcError as error:
        raise RuntimeError("Copilot request transport failed.") from error
    except Exception as error:
        # SDK 2.0.3 reports session.error as an exact Exception, not a typed SDK error.
        if type(error) is not Exception:
            raise
        raise RuntimeError("Copilot session reported an error.") from error


async def sdk_response(request: Awaitable[T]) -> T:
    async with sdk_errors():
        return await request


async def finish_shutdown(task: asyncio.Task[T]) -> T:
    """Defer further caller cancellation until bounded owned teardown has finished."""
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.done():
                task.result()
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


async def _bounded(task: asyncio.Task[T]) -> T:
    done, _ = await asyncio.wait({task}, timeout=SHUTDOWN_SECONDS)
    if not done:
        raise TimeoutError("SDK shutdown deadline exceeded.")
    return task.result()


async def _run_shutdown(action, force_stop) -> None:
    close = asyncio.create_task(sdk_response(action()))
    try:
        await _bounded(close)
    except (TimeoutError, RuntimeError, OSError, ValueError, TypeError, ExceptionGroup):
        if force_stop is not None:
            forced = asyncio.create_task(sdk_response(force_stop()))
            try:
                await _bounded(forced)
            finally:
                if not forced.done():
                    forced.cancel()
                    try:
                        await _bounded(forced)
                    except asyncio.CancelledError:
                        pass
        raise
    finally:
        if not close.done():
            close.cancel()
        try:
            await _bounded(close)
        except asyncio.CancelledError:
            pass


async def abort_sdk_session(session, *, force_stop) -> None:
    await finish_shutdown(asyncio.create_task(_run_shutdown(session.abort, force_stop)))


@asynccontextmanager
async def bounded_sdk_resource(
    resource: AbstractAsyncContextManager[T],
    *,
    force_stop: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIterator[T]:
    entered = False
    try:
        value = await sdk_response(resource.__aenter__())
        entered = True
        yield value
    finally:
        exception = sys.exc_info()
        if entered:
            await finish_shutdown(
                asyncio.create_task(
                    _run_shutdown(lambda: resource.__aexit__(*exception), force_stop)
                )
            )
        elif force_stop is not None:
            await finish_shutdown(asyncio.create_task(_run_shutdown(force_stop, None)))
