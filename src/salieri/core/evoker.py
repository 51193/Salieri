"""Evocation engine — two-tier random timer.

Long-term timer fires at random long intervals (30-120 min).
When triggered, it opens an active window (5-15 min) during which
multiple short-term timers (30-180s) fire consecutively to maintain
conversational continuity.

The engine is a behaviour class: immutable after construction,
delegates all I/O to injected ports.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from salieri.core.action import BotAction
from salieri.core.message import DomainMessage
from salieri.core.ports import IChannelSelector, IMessageStore, IPromptBuilder
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

ConsultFn = Callable[[list[DomainMessage], str], Awaitable[list[BotAction]]]


class EvocationEngine:
    """Two-tier random timer evocation engine.

    Orchestrates: observe → prompt → consult → execute, on a schedule.
    """

    def __init__(
        self,
        store: IMessageStore,
        prompt_builder: IPromptBuilder,
        channel_selector: IChannelSelector,
        consult_fn: ConsultFn,
        long_min: float,
        long_max: float,
        window_min: float,
        window_max: float,
        short_min: float,
        short_max: float,
        context_size: int,
    ) -> None:
        self._store: IMessageStore = store
        self._prompt_builder: IPromptBuilder = prompt_builder
        self._channel_selector: IChannelSelector = channel_selector
        self._consult_fn: ConsultFn = consult_fn
        self._long_min: float = long_min
        self._long_max: float = long_max
        self._window_min: float = window_min
        self._window_max: float = window_max
        self._short_min: float = short_min
        self._short_max: float = short_max
        self._context_size: int = context_size
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while True:
            long_secs: float = random.uniform(self._long_min, self._long_max)
            structured_info(logger, "evoker waiting", phase="long", seconds=f"{long_secs:.0f}")
            await asyncio.sleep(long_secs)

            window_secs: float = random.uniform(self._window_min, self._window_max)
            deadline: float = asyncio.get_event_loop().time() + window_secs
            structured_info(logger, "evoker active window", seconds=f"{window_secs:.0f}")

            while asyncio.get_event_loop().time() < deadline:
                short_secs: float = random.uniform(self._short_min, self._short_max)
                await asyncio.sleep(short_secs)
                if asyncio.get_event_loop().time() >= deadline:
                    break
                await self._evoke_once()

    async def _evoke_once(self) -> None:
        structured_info(logger, "evoker firing")
        targets: list[tuple[str, str]] = self._channel_selector.select_targets()

        for guild_id, channel_id in targets:
            try:
                context = await self._store.get_recent(self._context_size)
            except Exception:
                logger.exception("failed to get recent messages")
                continue

            try:
                actions: list[BotAction] = await self._consult_fn(context, channel_id)
            except Exception:
                logger.exception("consult failed")
                continue

            structured_info(
                logger, "evoker actions", count=len(actions), channel_id=channel_id
            )


class SimpleEvoker:
    """Fixed-interval evoker for testing / smoke tests.

    Fires every `interval` seconds. Not random.
    """

    def __init__(
        self,
        store: IMessageStore,
        prompt_builder: IPromptBuilder,
        channel_selector: IChannelSelector,
        consult_fn: ConsultFn,
        interval: float,
        context_size: int,
        max_fires: int = 0,
    ) -> None:
        self._store: IMessageStore = store
        self._prompt_builder: IPromptBuilder = prompt_builder
        self._channel_selector: IChannelSelector = channel_selector
        self._consult_fn: ConsultFn = consult_fn
        self._interval: float = interval
        self._context_size: int = context_size
        self._max_fires: int = max_fires
        self._task: asyncio.Task[None] | None = None
        self._fire_count: int = 0

    @property
    def fire_count(self) -> int:
        return self._fire_count

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while self._max_fires == 0 or self._fire_count < self._max_fires:
            await asyncio.sleep(self._interval)
            await self._evoke_once()

    async def _evoke_once(self) -> None:
        self._fire_count += 1
        structured_info(logger, "simple evoker firing", count=self._fire_count)

        targets: list[tuple[str, str]] = self._channel_selector.select_targets()
        for guild_id, channel_id in targets:
            try:
                context = await self._store.get_recent(self._context_size)
            except Exception:
                logger.exception("failed to get recent messages")
                continue

            try:
                actions: list[BotAction] = await self._consult_fn(context, channel_id)
            except Exception:
                logger.exception("consult failed")
                continue

            structured_info(
                logger, "evoker actions", count=len(actions), channel_id=channel_id
            )
