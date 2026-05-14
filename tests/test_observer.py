"""Tests for Observer."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from salieri.adapters.satori.elements import At
from salieri.core.message import DomainMessage
from salieri.core.observer import Observer


def make_msg(
    message_id: str = "m-1",
    timestamp: int = 1000,
    elements: list | None = None,
) -> DomainMessage:
    return DomainMessage(
        message_id=message_id,
        channel_id="ch-1",
        guild_id=None,
        user_id="u-1",
        user_display_name="Test",
        content_raw="hello",
        content_text="hello",
        timestamp=timestamp,
        elements=elements or [],
    )


class TestObserverPersistence:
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


class TestObserverMentionDetection:
    @pytest.fixture
    def mock_store(self) -> AsyncMock:
        store = AsyncMock()
        store.save = AsyncMock()
        store.prune = AsyncMock(return_value=0)
        return store

    async def test_at_bot_triggers_callback(self, mock_store: AsyncMock) -> None:
        callback = MagicMock()
        observer = Observer(mock_store, 500, on_mention=callback, bot_user_id="12345")
        msg = make_msg(elements=[At(id="12345")])
        await observer.on_message(msg)
        callback.assert_called_once()

    async def test_at_all_triggers_callback(self, mock_store: AsyncMock) -> None:
        callback = MagicMock()
        observer = Observer(mock_store, 500, on_mention=callback, bot_user_id="12345")
        msg = make_msg(elements=[At(type="all")])
        await observer.on_message(msg)
        callback.assert_called_once()

    async def test_at_other_user_does_not_trigger(self, mock_store: AsyncMock) -> None:
        callback = MagicMock()
        observer = Observer(mock_store, 500, on_mention=callback, bot_user_id="12345")
        msg = make_msg(elements=[At(id="99999")])
        await observer.on_message(msg)
        callback.assert_not_called()

    async def test_no_at_element_does_not_trigger(self, mock_store: AsyncMock) -> None:
        callback = MagicMock()
        observer = Observer(mock_store, 500, on_mention=callback, bot_user_id="12345")
        msg = make_msg(elements=[])
        await observer.on_message(msg)
        callback.assert_not_called()

    async def test_no_callback_configured(self, mock_store: AsyncMock) -> None:
        observer = Observer(mock_store, 500)
        msg = make_msg(elements=[At(id="12345")])
        await observer.on_message(msg)
        # Should not crash


class TestObserverOnReceive:
    @pytest.fixture
    def mock_store(self) -> AsyncMock:
        store = AsyncMock()
        store.save = AsyncMock()
        store.prune = AsyncMock(return_value=0)
        return store

    async def test_on_receive_called_for_every_message(self, mock_store: AsyncMock) -> None:
        from unittest.mock import MagicMock

        on_receive = MagicMock()
        observer = Observer(mock_store, 500, on_receive=on_receive)
        await observer.on_message(make_msg("m-1"))
        await observer.on_message(make_msg("m-2"))
        assert on_receive.call_count == 2

    async def test_on_receive_none_does_not_crash(self, mock_store: AsyncMock) -> None:
        observer = Observer(mock_store, 500)
        await observer.on_message(make_msg("m-1"))
        # Should not crash
