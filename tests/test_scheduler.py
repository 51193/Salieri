"""Tests for Scheduler state machine."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from salieri.core.action import BotAction
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.message import DomainMessage
from salieri.core.notifier import CombinedNotifier, MentionNotifier
from salieri.core.scheduler import Scheduler, _random_interval


def make_message(msg_id: str, text: str, timestamp: int = 1000) -> DomainMessage:
    return DomainMessage(
        message_id=msg_id,
        channel_id="c1",
        guild_id=None,
        user_id="u1",
        user_display_name="Alice",
        content_raw=text,
        content_text=text,
        timestamp=timestamp,
    )


class TestExtractNextGlance:
    def test_extracts_next_glance(self) -> None:
        actions = [
            BotAction(type="send", content="hello"),
            BotAction(type="next_glance", content="fast"),
        ]
        assert Scheduler._extract_next_glance(actions) == "fast"

    def test_defaults_to_done_when_none(self) -> None:
        actions = [BotAction(type="send", content="hello")]
        assert Scheduler._extract_next_glance(actions) == "done"

    def test_defaults_to_done_when_empty(self) -> None:
        assert Scheduler._extract_next_glance([]) == "done"

    def test_picks_first_next_glance(self) -> None:
        actions = [
            BotAction(type="next_glance", content="middle"),
            BotAction(type="next_glance", content="fast"),
        ]
        assert Scheduler._extract_next_glance(actions) == "middle"


class TestRandomInterval:
    def test_fixed_returns_exact(self) -> None:
        assert _random_interval(5.0, 5.0) == 5.0

    def test_random_within_bounds(self) -> None:
        for _ in range(20):
            val = _random_interval(1.0, 10.0)
            assert 1.0 <= val <= 10.0


class TestSchedulerTransitions:
    """Test individual state handler transitions."""

    @pytest.fixture
    def mock_brain(self) -> MagicMock:
        return MagicMock(spec=Brain)

    @pytest.fixture
    def mock_store(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_cursor(self) -> MagicMock:
        c = MagicMock(spec=Cursor)
        c.get.return_value = None
        return c

    @pytest.fixture
    def mock_executor(self) -> AsyncMock:
        return AsyncMock(spec=ActionExecutor)

    @pytest.fixture
    def mock_notifier(self) -> AsyncMock:
        return AsyncMock(spec=CombinedNotifier)

    @pytest.fixture
    def mock_mention_notifier(self) -> MagicMock:
        mn = MagicMock(spec=MentionNotifier)
        mn.reset = MagicMock()
        return mn

    def _make_scheduler(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> Scheduler:
        return Scheduler(
            brain=mock_brain,
            store=mock_store,
            cursor=mock_cursor,
            executor=mock_executor,
            notifier=mock_notifier,
            mention_notifier=mock_mention_notifier,
            context_window_size=50,
        )

    # ── IDLE → THINKING ────────────────────────────────────────────────

    async def test_idle_notified_transitions_to_thinking(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_notifier.wait = AsyncMock(return_value=False)
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        stop = asyncio.Event()
        await scheduler._handle_idle(stop)
        mock_mention_notifier.reset.assert_called_once()
        assert scheduler._state.value == 2  # THINKING

    async def test_idle_stop_does_not_transition(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_notifier.wait = AsyncMock(return_value=True)
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        await scheduler._handle_idle(asyncio.Event())
        assert scheduler._state.value == 1  # still IDLE

    # ── THINKING → IDLE (done) ─────────────────────────────────────────

    async def test_thinking_next_glance_done_transitions_to_idle(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(return_value=[])
        mock_brain.think = AsyncMock(return_value=[
            BotAction(type="next_glance", content="done"),
        ])
        mock_brain.sync_session = AsyncMock()
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        assert scheduler._state.value == 1  # IDLE

    # ── THINKING → WAITING (speed) ─────────────────────────────────────

    async def test_thinking_next_glance_fast_transitions_to_waiting(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(return_value=[])
        mock_brain.think = AsyncMock(return_value=[
            BotAction(type="next_glance", content="fast"),
        ])
        mock_brain.sync_session = AsyncMock()
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        assert scheduler._state.value == 3  # WAITING

    # ── THINKING → sends messages ──────────────────────────────────────

    async def test_thinking_executes_send_actions(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(return_value=[])
        mock_brain.think = AsyncMock(return_value=[
            BotAction(type="send", content="hello"),
            BotAction(type="next_glance", content="done"),
        ])
        mock_brain.sync_session = AsyncMock()
        mock_executor.execute = AsyncMock()
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        mock_executor.execute.assert_awaited_once()

    # ── THINKING → advances cursor ─────────────────────────────────────

    async def test_thinking_advances_cursor(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        messages = [make_message("m1", "hi", timestamp=5555)]
        mock_store.get_messages_after = AsyncMock(return_value=messages)
        mock_brain.think = AsyncMock(return_value=[
            BotAction(type="next_glance", content="done"),
        ])
        mock_brain.sync_session = AsyncMock()
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        mock_cursor.update.assert_called_once_with(5555)

    # ── THINKING → error handling ──────────────────────────────────────

    async def test_thinking_store_error_goes_idle(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(side_effect=RuntimeError("db down"))
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        assert scheduler._state.value == 1  # IDLE

    async def test_thinking_brain_error_goes_idle(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_store.get_messages_after = AsyncMock(return_value=[])
        mock_brain.think = AsyncMock(side_effect=RuntimeError("llm fail"))
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.THINKING  # type: ignore[attr-defined]
        await scheduler._handle_thinking(asyncio.Event())
        assert scheduler._state.value == 1  # IDLE

    # ── WAITING → THINKING ─────────────────────────────────────────────

    async def test_waiting_interval_elapsed_transitions_to_thinking(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.WAITING  # type: ignore[attr-defined]
        scheduler._next_glance_deadline = 0.0  # already past
        await scheduler._handle_waiting(asyncio.Event())
        assert scheduler._state.value == 2  # THINKING

    async def test_waiting_notifier_interrupts(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_notifier.wait = AsyncMock(return_value=False)  # fires immediately
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.WAITING  # type: ignore[attr-defined]
        scheduler._next_glance_deadline = asyncio.get_event_loop().time() + 10.0
        await scheduler._handle_waiting(asyncio.Event())
        assert scheduler._state.value == 2  # THINKING (interrupted)

    async def test_waiting_stop_does_not_transition(
        self,
        mock_brain: MagicMock,
        mock_store: AsyncMock,
        mock_cursor: MagicMock,
        mock_executor: AsyncMock,
        mock_notifier: AsyncMock,
        mock_mention_notifier: MagicMock,
    ) -> None:
        mock_notifier.wait = AsyncMock(return_value=True)  # stop set
        scheduler = self._make_scheduler(
            mock_brain, mock_store, mock_cursor, mock_executor,
            mock_notifier, mock_mention_notifier,
        )
        scheduler._state = scheduler._state.__class__.WAITING  # type: ignore[attr-defined]
        scheduler._next_glance_deadline = asyncio.get_event_loop().time() + 10.0
        await scheduler._handle_waiting(asyncio.Event())
        assert scheduler._state.value == 3  # still WAITING
