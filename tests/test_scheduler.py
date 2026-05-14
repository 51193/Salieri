"""Tests for Scheduler."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from salieri.core.action import BotAction
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.message import DomainMessage
from salieri.core.scheduler import Scheduler


def make_message(msg_id: str, text: str) -> DomainMessage:
    return DomainMessage(
        message_id=msg_id,
        channel_id="c1",
        guild_id=None,
        user_id="u1",
        user_display_name="Alice",
        content_raw=text,
        content_text=text,
        timestamp=1000,
    )


class TestScheduler:
    """Tests for Scheduler.tick() with mocked dependencies."""

    @pytest.fixture
    def mock_brain(self) -> MagicMock:
        brain = MagicMock(spec=Brain)
        brain.think = AsyncMock(return_value=[BotAction(type="send", content="hello")])
        brain.sync_session = AsyncMock()
        return brain

    @pytest.fixture
    def mock_store(self) -> AsyncMock:
        store = AsyncMock()
        store.get_messages_after = AsyncMock(return_value=[])
        return store

    @pytest.fixture
    def mock_executor(self) -> AsyncMock:
        executor = AsyncMock(spec=ActionExecutor)
        executor.execute = AsyncMock()
        return executor

    @pytest.fixture
    def cursor(self, tmp_path: str) -> Cursor:
        return Cursor(path=f"{tmp_path}/.cursor")

    async def test_tick_calls_brain_think_with_messages(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        msgs = [make_message("m1", "hello world")]
        mock_store.get_messages_after = AsyncMock(return_value=msgs)

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_brain.think.assert_awaited_once_with(msgs)

    async def test_tick_executes_actions_from_brain(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        actions = [BotAction(type="send", content="hi")]
        mock_brain.think = AsyncMock(return_value=actions)
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "yo")]
        )

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_executor.execute.assert_awaited_once_with(actions)

    async def test_tick_updates_cursor_after_think(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        msgs = [make_message("m_last", "last")]
        mock_store.get_messages_after = AsyncMock(return_value=msgs)

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        assert cursor.get() == 1000

    async def test_tick_skips_cursor_update_when_no_messages(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(return_value=[])
        cursor.set_initial(999)

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        assert cursor.get() == 999

    async def test_tick_syncs_session(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_brain.sync_session.assert_awaited_once()

    async def test_tick_handles_store_error_gracefully(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(side_effect=RuntimeError("db down"))

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_brain.think.assert_not_awaited()

    async def test_tick_handles_execution_error_gracefully(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "test")]
        )
        mock_brain.think = AsyncMock(
            return_value=[BotAction(type="send", content="hi")]
        )
        mock_executor.execute = AsyncMock(side_effect=RuntimeError("send failed"))

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        assert cursor.get() == 1000

    async def test_tick_stops_during_think(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "test")]
        )

        async def slow_think(_messages: object) -> list[BotAction]:
            await asyncio.sleep(10.0)
            return []

        mock_brain.think = slow_think

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop.set()

        asyncio.create_task(stop_soon())

        await scheduler.tick(stop)

        mock_executor.execute.assert_not_awaited()
        mock_brain.sync_session.assert_not_awaited()

    async def test_tick_logs_silent_actions(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "test")]
        )
        mock_brain.think = AsyncMock(
            return_value=[BotAction(type="silent")]
        )

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_executor.execute.assert_not_awaited()

    async def test_tick_logs_empty_actions(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "test")]
        )
        mock_brain.think = AsyncMock(return_value=[])

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_executor.execute.assert_not_awaited()

    async def test_tick_handles_think_error_gracefully(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_executor: AsyncMock,
        cursor: Cursor,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(
            return_value=[make_message("m1", "test")]
        )
        mock_brain.think = AsyncMock(side_effect=RuntimeError("llm timeout"))

        scheduler = Scheduler(mock_brain, mock_store, cursor, mock_executor, 50)
        stop = asyncio.Event()

        await scheduler.tick(stop)

        mock_executor.execute.assert_not_awaited()
        mock_brain.sync_session.assert_not_awaited()
