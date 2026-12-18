from asyncio import CancelledError, Semaphore, create_task, shield, sleep
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, field
from time import monotonic

from anyio import CancelScope
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.logging import get_logger
from microsandbox import Job, MicrosandboxError, Sandbox

from config import settings
from services.sandbox import boot_sandbox

logger = get_logger(__name__)


@dataclass
class Session:
    sandbox: Sandbox
    # Holds the slot and the microVM until closed.
    stack: AsyncExitStack
    idle_since: float = field(default_factory=monotonic)
    # Started by run_python when needed.
    kernel: Job | None = None
    # True until a result has reported the new session.
    new: bool = True


# One session per user, keyed by user ID.
_sessions: dict[str, Session] = {}

# Users with a call in progress.
_busy_users: set[str] = set()
_server_slots = Semaphore(settings.max_concurrent_sandboxes)


async def close_session(
    user_id: str,
    reason: str,
) -> None:

    session = _sessions.pop(user_id, None)

    if session is not None:
        # Released even if the VM is gone; a client abort must not cut it short.
        with suppress(Exception):
            await shield(session.stack.aclose())
        logger.info("session %s: closed, %s", user_id, reason)


@asynccontextmanager
async def server_slot() -> AsyncGenerator[None]:

    # Another call may take the freed slot first.
    while _server_slots.locked():

        idle_users = [
            (session.idle_since, user_id)
            for user_id, session in _sessions.items()
            if monotonic() - session.idle_since > settings.sandbox_min_idle
            and user_id not in _busy_users
        ]

        if not idle_users:
            logger.warning("server at capacity, no session idle for %.0fs",
                settings.sandbox_min_idle)
            raise ToolError(
                "Server at capacity: all "
                f"{settings.max_concurrent_sandboxes} sandboxes are in use by "
                "other users. Tell the user to try again in a few minutes."
            )

        _, user_id = min(idle_users)
        await close_session(user_id, "server at capacity")

    async with _server_slots:
        yield


@asynccontextmanager
async def use_session(
    user_id: str,
) -> AsyncGenerator[Session]:

    if user_id in _busy_users:
        raise ToolError(
            "Another run of this user is still going. Wait for it to finish.")

    _busy_users.add(user_id)

    try:

        session = _sessions.get(user_id)

        if session is not None:
            try:
                await session.sandbox.ping()
            except MicrosandboxError:
                # Past SANDBOX_MAX_DURATION; a new microVM replaces it.
                await close_session(user_id, "sandbox stopped")
                session = None

        if session is None:
            # A cancelled boot would leave its microVM running.
            with CancelScope(shield=True):
                async with AsyncExitStack() as stack:
                    await stack.enter_async_context(server_slot())
                    sandbox = await stack.enter_async_context(boot_sandbox())
                    _sessions[user_id] = Session(sandbox, stack.pop_all())
            session = _sessions[user_id]
            logger.info("session %s: opened, %d of %d sessions",
                user_id, len(_sessions), settings.max_concurrent_sandboxes)

        try:
            yield session
        except CancelledError:
            logger.warning("session %s: call cancelled, usually by a client disconnect",
                user_id)
            raise
        except ToolError as error:
            logger.warning("session %s: %s", user_id, error)
            raise
        except MicrosandboxError as error:
            logger.warning("session %s: %s", user_id, error)
            raise ToolError(
                "The sandbox failed during this call, usually because the "
                f"session reached its {settings.sandbox_max_duration}s "
                "limit. Then variables and files are lost and the next call "
                "starts a new session."
            ) from error
        finally:
            session.idle_since = monotonic()

    finally:
        _busy_users.remove(user_id)


async def _reap_sessions() -> None:

    while True:
        await sleep(1)
        for user_id, session in list(_sessions.items()):
            idle = monotonic() - session.idle_since
            if idle > settings.sandbox_idle_timeout \
                and user_id not in _busy_users:
                await close_session(user_id, "idle timeout")


@asynccontextmanager
async def session_lifespan(
    server: FastMCP,
) -> AsyncGenerator[None]:

    reaper = create_task(_reap_sessions())

    try:
        yield
    finally:

        reaper.cancel()

        # Ctrl-C cancels this once; the remaining sessions still close.
        for user_id in list(_sessions):
            with suppress(CancelledError):
                await close_session(user_id, "server stopping")
