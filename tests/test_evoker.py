"""Tests for EvocationEngine and SimpleEvoker."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from salieri.core.action import BotAction
from salieri.core.evoker import SimpleEvoker
from salieri.core.message import DomainMessage


@pytest.fixture
def mock_store() -> AsyncMock:
    store = AsyncMock()
    store.get_recent.return_value = [
        DomainMessage(
            message_id="m1",
            channel_id="c1",
            guild_id=None,
            user_id="u1",
            user_display_name="Alice",
            content_raw="hello",
            content_text="hello",
            timestamp=1000,
        )
    ]
    return store


@pytest.fixture
def mock_prompt_builder() -> MagicMock:
    return MagicMock()


@pytest.fixture
def mock_channel_selector() -> MagicMock:
    sel = MagicMock()
    sel.select_targets.return_value = [("g1", "c1")]
    return sel


@pytest.fixture
async def mock_consult_fn() -> AsyncMock:
    async def _consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
        return [BotAction(type="send", content="echo")]

    return AsyncMock(side_effect=_consult)


class TestSimpleEvoker:
    async def test_fires_n_times_and_stops(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        call_count: int = 0

        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            nonlocal call_count
            call_count += 1
            return [BotAction(type="send", content=f"msg {call_count}")]

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=0.05,
            context_size=50,
            max_fires=3,
        )

        evoker.start()
        await asyncio.sleep(0.3)
        await evoker.stop()

        assert evoker.fire_count == 3
        assert call_count == 3

    async def test_stop_before_fires(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            return [BotAction(type="silent")]

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=10.0,
            context_size=50,
            max_fires=3,
        )

        evoker.start()
        await asyncio.sleep(0.1)
        await evoker.stop()

        assert evoker.fire_count == 0

    async def test_silent_action_not_an_error(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            return [BotAction(type="silent")]

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=0.05,
            context_size=50,
            max_fires=1,
        )

        evoker.start()
        await asyncio.sleep(0.2)
        await evoker.stop()

        assert evoker.fire_count == 1

    async def test_multiple_targets_called_per_fire(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        mock_channel_selector.select_targets.return_value = [("g1", "c1"), ("g1", "c2")]
        calls: list[str] = []

        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            calls.append(channel_id)
            return [BotAction(type="send", content="hello")]

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=0.05,
            context_size=50,
            max_fires=1,
        )

        evoker.start()
        await asyncio.sleep(0.2)
        await evoker.stop()

        assert calls == ["c1", "c2"]

    async def test_store_error_does_not_crash_evoker(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        mock_store.get_recent.side_effect = RuntimeError("db down")
        call_count: int = 0

        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            nonlocal call_count
            call_count += 1
            return [BotAction(type="send", content="x")]

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=0.05,
            context_size=50,
            max_fires=2,
        )

        evoker.start()
        await asyncio.sleep(0.2)
        await evoker.stop()

        # Both fires should happen, but consult should NOT be called (store error)
        assert evoker.fire_count == 2
        assert call_count == 0

    async def test_consult_error_does_not_crash_evoker(
        self,
        mock_store: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_channel_selector: MagicMock,
    ) -> None:
        call_count: int = 0

        async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
            nonlocal call_count
            call_count += 1
            raise RuntimeError("bridge down")

        evoker: SimpleEvoker = SimpleEvoker(
            store=mock_store,
            prompt_builder=mock_prompt_builder,
            channel_selector=mock_channel_selector,
            consult_fn=consult,
            interval=0.05,
            context_size=50,
            max_fires=2,
        )

        evoker.start()
        await asyncio.sleep(0.2)
        await evoker.stop()

        assert evoker.fire_count == 2
        assert call_count == 2
