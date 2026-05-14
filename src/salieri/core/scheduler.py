"""Scheduler — policy layer that decides when and how the bot speaks.

The Scheduler receives tick notifications from the AlarmClock and decides
what to do: whether to consult the LLM, skip a round, or batch responses.

Currently: every tick triggers a full consultation cycle.
Future: the scheduler may maintain its own rhythm, respond to @mentions,
detect conversation bursts, or respect "check back in N minutes" hints
from the LLM.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.ports import IMessageStore
from salieri.logging import structured_info

if TYPE_CHECKING:
    from salieri.core.message import DomainMessage

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Scheduler"]

# MemoryBridge defers session_store.append() to a FastAPI BackgroundTask
# that runs AFTER the HTTP response for POST /v1/chat/completions is sent.
# Without this delay, Salieri would call GET /v1/sessions/... before the
# just-completed exchange has been appended to the in-memory session,
# producing an incomplete snapshot for session recovery.
# The append itself is an instantaneous in-memory deque.extend() once the
# BackgroundTask starts, so 1.0 second is conservatively safe.
_SESSION_SYNC_DELAY: float = 1.0


class Scheduler:
    """Decides when and what to say. Currently speaks on every tick."""

    def __init__(
        self,
        brain: Brain,
        store: IMessageStore,
        cursor: Cursor,
        executor: ActionExecutor,
        context_window_size: int,
    ) -> None:
        self._brain: Brain = brain
        self._store: IMessageStore = store
        self._cursor: Cursor = cursor
        self._executor: ActionExecutor = executor
        self._context_size: int = context_window_size

    async def tick(self, stop: asyncio.Event) -> None:
        """Handle one alarm tick: fetch context, consult LLM, execute actions.

        Safe to call concurrently with the WebSocket receiver — all state
        changes go through the injected Cursor and IMessageStore.
        """

        # ── Fetch new messages since last cursor ──
        messages: list[DomainMessage] = []
        try:
            messages = await self._store.get_messages_after(
                self._cursor.get(), self._context_size
            )
        except Exception:
            logger.exception("failed to read context")
            return

        # ── Consult LLM (interruptible) ──
        think_task = asyncio.create_task(self._brain.think(messages))
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [think_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            think_task.cancel()
            return

        try:
            actions = think_task.result()
        except Exception:
            logger.exception("brain think failed")
            return

        # ── Execute actions ──
        if actions:
            non_silent = [a for a in actions if a.type != "silent"]
            if non_silent:
                try:
                    await self._executor.execute(actions)
                except Exception:
                    logger.exception("action execution failed")
            else:
                structured_info(logger, "tick: LLM chose silent")
        else:
            structured_info(logger, "tick: no actions returned")

        # ── Advance cursor ──
        if messages:
            self._cursor.update(messages[-1].timestamp)

        # Wait for MemoryBridge to append the exchange to its in-memory session.
        # See _SESSION_SYNC_DELAY comment at module level for rationale.
        await asyncio.sleep(_SESSION_SYNC_DELAY)

        if stop.is_set():
            return

        # ── Sync session snapshot (interruptible) ──
        sync_task = asyncio.create_task(self._brain.sync_session())
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [sync_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            sync_task.cancel()
