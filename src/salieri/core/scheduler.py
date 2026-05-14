"""Scheduler — policy layer with state machine.

The Scheduler has three states:

    IDLE      — waiting for an external notification (alarm or @mention)
    THINKING  — consulting the LLM (fetch context → brain.think → execute)
    WAITING   — waiting for the LLM's ``next_glance`` interval to expire

In THINKING and WAITING states, external notifications are discarded.
Only in IDLE does the scheduler accept new triggers.

State transitions
..................

    IDLE ──(notifier fires)──→ THINKING
    THINKING ──(next_glance=speed)──→ WAITING
    THINKING ──(next_glance=done)───→ IDLE
    WAITING ──(interval elapsed)────→ THINKING
"""

from __future__ import annotations

import asyncio
import logging
import random
from enum import Enum, auto
from typing import TYPE_CHECKING

from salieri.core.action import BotAction
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.notifier import INotifier, MentionNotifier
from salieri.core.ports import IMessageStore
from salieri.logging import structured_info

if TYPE_CHECKING:
    from salieri.core.message import DomainMessage

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Scheduler"]

# See comment in original scheduler.py — MemoryBridge background-task delay.
_SESSION_SYNC_DELAY: float = 1.0


class _State(Enum):
    IDLE = auto()
    THINKING = auto()
    WAITING = auto()


# Speed tier → (min_s, max_s) mapping. Populated from config at construction.
_GLANCE_DEFAULTS: dict[str, tuple[float, float]] = {
    "fast": (5.0, 10.0),
    "middle": (30.0, 60.0),
    "long": (60.0, 120.0),
}


def _random_interval(min_s: float, max_s: float) -> float:
    if min_s == max_s:
        return min_s
    return random.uniform(min_s, max_s)


class Scheduler:
    """Decides when and what to say, driven by a state machine."""

    def __init__(
        self,
        brain: Brain,
        store: IMessageStore,
        cursor: Cursor,
        executor: ActionExecutor,
        notifier: INotifier,
        mention_notifier: MentionNotifier,
        context_window_size: int,
        glance_tiers: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self._brain: Brain = brain
        self._store: IMessageStore = store
        self._cursor: Cursor = cursor
        self._executor: ActionExecutor = executor
        self._notifier: INotifier = notifier
        self._mention_notifier: MentionNotifier = mention_notifier
        self._context_size: int = context_window_size
        self._glance_tiers: dict[str, tuple[float, float]] = (
            glance_tiers if glance_tiers is not None else dict(_GLANCE_DEFAULTS)
        )
        self._state: _State = _State.IDLE

    # ── Main loop ──────────────────────────────────────────────────────

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            if self._state is _State.IDLE:
                await self._handle_idle(stop)
            elif self._state is _State.THINKING:
                await self._handle_thinking(stop)
            elif self._state is _State.WAITING:
                await self._handle_waiting(stop)
            else:
                logger.error("unknown scheduler state, resetting to IDLE")
                self._state = _State.IDLE

    # ── State: IDLE ────────────────────────────────────────────────────

    async def _handle_idle(self, stop: asyncio.Event) -> None:
        self._mention_notifier.reset()
        logger.debug("scheduler: IDLE — waiting for notification")
        interrupted = await self._notifier.wait(stop)
        if interrupted:
            return
        structured_info(logger, "scheduler: notified, entering THINKING")
        self._state = _State.THINKING

    # ── State: THINKING ─────────────────────────────────────────────────

    async def _handle_thinking(self, stop: asyncio.Event) -> None:
        messages: list[DomainMessage] = []
        try:
            messages = await self._store.get_messages_after(
                self._cursor.get(), self._context_size
            )
        except Exception:
            logger.exception("failed to read context")
            self._state = _State.IDLE
            return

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
            self._state = _State.IDLE
            return

        # Execute send/reply actions (next_glance is skipped by executor)
        if actions:
            non_glance = [a for a in actions if a.type != "next_glance"]
            if non_glance:
                try:
                    await self._executor.execute(actions)
                except Exception:
                    logger.exception("action execution failed")

        # Advance cursor
        if messages:
            self._cursor.update(messages[-1].timestamp)

        # Session sync (with MemoryBridge delay)
        await asyncio.sleep(_SESSION_SYNC_DELAY)
        if stop.is_set():
            return

        sync_task = asyncio.create_task(self._brain.sync_session())
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [sync_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            sync_task.cancel()
            return

        # Determine next glance
        glance = self._extract_next_glance(actions)
        if glance == "done":
            structured_info(logger, "scheduler: next_glance=done — going IDLE")
            self._state = _State.IDLE
        else:
            min_s, max_s = self._glance_tiers.get(
                glance, _GLANCE_DEFAULTS["fast"]
            )
            interval = _random_interval(min_s, max_s)
            structured_info(
                logger,
                "scheduler: next_glance",
                speed=glance,
                wait_s=f"{interval:.1f}",
            )
            self._next_glance_deadline = asyncio.get_event_loop().time() + interval
            self._state = _State.WAITING

    # ── State: WAITING ──────────────────────────────────────────────────

    async def _handle_waiting(self, stop: asyncio.Event) -> None:
        now = asyncio.get_event_loop().time()
        remaining = self._next_glance_deadline - now
        if remaining <= 0:
            self._state = _State.THINKING
            return

        try:
            await asyncio.wait_for(stop.wait(), timeout=remaining)
        except asyncio.TimeoutError:
            self._state = _State.THINKING

    # ── Helpers ─────────────────────────────────────────────────────────

    @staticmethod
    def _extract_next_glance(actions: list[BotAction]) -> str:
        for a in actions:
            if a.type == "next_glance":
                return a.content
        return "done"
