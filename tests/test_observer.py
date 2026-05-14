"""Tests for Observer."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from salieri.core.message import DomainMessage
from salieri.core.observer import Observer


def make_msg(message_id: str = "m-1", timestamp: int = 1000) -> DomainMessage:
    return DomainMessage(
        message_id=message_id,
        channel_id="ch-1",
        guild_id=None,
        user_id="u-1",
        user_display_name="Test",
        content_raw="hello",
        content_text="hello",
        timestamp=timestamp,
    )


class TestObserver:
    @pytest.fixture
    def mock_store(self) -> AsyncMock:
        store = AsyncMock()
        store.save = AsyncMock()
        store.prune = AsyncMock(return_value=0)
        return store

    async def test_on_message_saves(self, mock_store: AsyncMock) -> None:
        observer = Observer(mock_store, 500)
        msg = make_msg()
        await observer.on_message(msg)

        mock_store.save.assert_awaited_once_with(msg)

    async def test_on_message_prunes(self, mock_store: AsyncMock) -> None:
        observer = Observer(mock_store, 500)
        msg = make_msg()
        await observer.on_message(msg)

        mock_store.prune.assert_awaited_once_with(500)
