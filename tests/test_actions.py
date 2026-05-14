"""Tests for ActionExecutor."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from salieri.core.action import BotAction
from salieri.core.actions import ActionExecutor
from salieri.core.message import DomainMessage


def make_sent_msg(message_id: str, channel_id: str) -> DomainMessage:
    return DomainMessage(
        message_id=message_id,
        channel_id=channel_id,
        guild_id=None,
        user_id="bot",
        user_display_name="Bot",
        content_raw="hello",
        content_text="hello",
        timestamp=1000,
    )


class TestActionExecutor:
    @pytest.fixture
    def mock_sink(self) -> AsyncMock:
        sink = AsyncMock()
        sink.send = AsyncMock(return_value=make_sent_msg("sent-1", "ch-test"))
        return sink

    async def test_execute_send_action(self, mock_sink: AsyncMock) -> None:
        executor = ActionExecutor(mock_sink, "ch-test")
        actions = [BotAction(type="send", content="hello world")]
        await executor.execute(actions)

        mock_sink.send.assert_awaited_once()
        call_args = mock_sink.send.call_args
        assert call_args[0][0] == "ch-test"
        assert call_args[0][1] == "hello world"

    async def test_execute_reply_action(self, mock_sink: AsyncMock) -> None:
        executor = ActionExecutor(mock_sink, "ch-test")
        actions = [BotAction(type="reply", content="answer", target_id="m-123")]
        await executor.execute(actions)

        mock_sink.send.assert_awaited_once()
        args, _ = mock_sink.send.call_args
        assert args[0] == "ch-test"
        assert args[2] == {"message_id": "m-123"}

    async def test_execute_next_glance_skipped(self, mock_sink: AsyncMock) -> None:
        executor = ActionExecutor(mock_sink, "ch-test")
        actions = [BotAction(type="next_glance", content="fast")]
        await executor.execute(actions)

        mock_sink.send.assert_not_awaited()

    async def test_execute_multiple_actions(self, mock_sink: AsyncMock) -> None:
        executor = ActionExecutor(mock_sink, "ch-test")
        actions = [
            BotAction(type="send", content="first"),
            BotAction(type="next_glance", content="done"),
            BotAction(type="send", content="second"),
        ]
        await executor.execute(actions)

        assert mock_sink.send.await_count == 2
