"""Scheduler — policy layer with state machine.

The Scheduler has three states:

    IDLE      — waiting for an external notification (alarm, @mention, cold-start)
    THINKING  — consulting the LLM (fetch context → brain.think → execute)
    WAITING   — waiting for the LLM's ``next_glance`` interval to expire

In THINKING state, external notifications are discarded.
In WAITING state, notifications interrupt the wait and jump to THINKING.

State transitions
..................

    IDLE ──(notifier fires)──→ THINKING
    THINKING ──(next_glance=speed)──→ WAITING
    THINKING ──(next_glance=done)───→ IDLE
    WAITING ──(interval elapsed)────→ THINKING
    WAITING ──(notifier fires)──────→ THINKING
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
from salieri.logging import local_deadline, local_now, structured_info

if TYPE_CHECKING:
    from salieri.core.message import DomainMessage

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Scheduler"]

_SESSION_SYNC_DELAY: float = 1.0


class _State(Enum):
    IDLE = auto()
    THINKING = auto()
    WAITING = auto()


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
        self._next_glance_deadline: float = 0.0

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
        structured_info(logger, "state=IDLE", now=local_now())
        interrupted = await self._notifier.wait(stop)
        if interrupted:
            return
        structured_info(logger, "state=IDLE→THINKING triggered")
        self._state = _State.THINKING

    # ── State: THINKING ─────────────────────────────────────────────────

    async def _handle_thinking(self, stop: asyncio.Event) -> None:
        messages = await self._fetch_context()
        if messages is None:
            return

        actions = await self._call_brain(stop, messages)
        if actions is None:
            return

        sent_count, reply_count = await self._execute_actions(actions)

        if messages:
            self._cursor.update(messages[-1].timestamp)

        if await self._sync_session(stop):
            return

        self._transition_by_glance(actions, sent_count, reply_count)

    async def _fetch_context(self) -> list[DomainMessage] | None:
        try:
            return await self._store.get_messages_after(
                self._cursor.get(), self._context_size
            )
        except Exception:
            logger.exception("failed to read context")
            self._state = _State.IDLE
            return None

    async def _call_brain(
        self, stop: asyncio.Event, messages: list[DomainMessage]
    ) -> list[BotAction] | None:
        structured_info(
            logger,
            "state=THINKING consult",
            context_size=len(messages),
            cursor=self._cursor.get(),
        )
        think_task = asyncio.create_task(self._brain.think(messages))
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [think_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            think_task.cancel()
            return None
        try:
            return think_task.result()
        except Exception:
            logger.exception("brain think failed")
            self._state = _State.IDLE
            return None

    async def _execute_actions(self, actions: list[BotAction]) -> tuple[int, int]:
        sent_count = 0
        reply_count = 0
        if actions:
            for a in actions:
                if a.type == "send":
                    sent_count += 1
                elif a.type == "reply":
                    reply_count += 1
            if sent_count > 0 or reply_count > 0:
                try:
                    await self._executor.execute(actions)
                except Exception:
                    logger.exception("action execution failed")
        return sent_count, reply_count

    async def _sync_session(self, stop: asyncio.Event) -> bool:
        await asyncio.sleep(_SESSION_SYNC_DELAY)
        if stop.is_set():
            return True
        sync_task = asyncio.create_task(self._brain.sync_session())
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [sync_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            sync_task.cancel()
            return True
        return False

    def _transition_by_glance(
        self, actions: list[BotAction], sent_count: int, reply_count: int
    ) -> None:
        glance = self._extract_next_glance(actions)
        if glance == "done":
            structured_info(
                logger,
                "state=THINKING→IDLE",
                sent=sent_count,
                replied=reply_count,
                next_glance="done",
            )
            self._state = _State.IDLE
        else:
            min_s, max_s = self._glance_tiers.get(
                glance, _GLANCE_DEFAULTS["fast"]
            )
            interval = _random_interval(min_s, max_s)
            deadline = local_deadline(interval)
            structured_info(
                logger,
                "state=THINKING→WAITING",
                sent=sent_count,
                replied=reply_count,
                next_glance=glance,
                interval_s=f"{interval:.1f}",
                deadline=deadline,
            )
            self._next_glance_deadline = asyncio.get_event_loop().time() + interval
            self._state = _State.WAITING

    # ── State: WAITING ──────────────────────────────────────────────────

    async def _handle_waiting(self, stop: asyncio.Event) -> None:
        now = asyncio.get_event_loop().time()
        remaining = self._next_glance_deadline - now
        if remaining <= 0:
            structured_info(logger, "state=WAITING→THINKING (elapsed)")
            self._state = _State.THINKING
            return

        deadline = local_deadline(remaining)
        structured_info(
            logger,
            "state=WAITING",
            remaining_s=f"{remaining:.1f}",
            deadline=deadline,
        )

        # Race: notifier interrupt vs timeout vs stop.
        # A notification (alarm / @mention) while waiting short-circuits
        # the next_glance interval → immediate THINKING.
        notifier_wait = asyncio.create_task(self._notifier.wait(stop))
        try:
            await asyncio.wait_for(notifier_wait, timeout=remaining)
        except asyncio.TimeoutError:
            structured_info(logger, "state=WAITING→THINKING (elapsed)")
            self._state = _State.THINKING
            return

        result = notifier_wait.result()
        if result:
            # stop was set
            return
        structured_info(logger, "state=WAITING→THINKING (interrupted)")
        self._state = _State.THINKING

    # ── Helpers ─────────────────────────────────────────────────────────

    @staticmethod
    def _extract_next_glance(actions: list[BotAction]) -> str:
        for a in actions:
            if a.type == "next_glance":
                return a.content
        return "done"
