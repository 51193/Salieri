"""Tests for JSONL parsing (BridgeClient._parse_jsonl) and Brain."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from salieri.adapters.bridge.client import BridgeClient
from salieri.core.action import BotAction
from salieri.core.brain import Brain, _actions_to_text
from salieri.core.message import DomainMessage


class TestJsonlParsing:
    def test_single_send(self) -> None:
        actions = BridgeClient._parse_jsonl(
            '{"type":"send","content":"hello"}'
        )
        assert len(actions) == 1
        assert actions[0].type == "send"
        assert actions[0].content == "hello"

    def test_single_reply(self) -> None:
        actions = BridgeClient._parse_jsonl(
            '{"type":"reply","content":"yes","target_id":"m123"}'
        )
        assert len(actions) == 1
        assert actions[0].type == "reply"
        assert actions[0].target_id == "m123"

    def test_silent(self) -> None:
        actions = BridgeClient._parse_jsonl('{"type":"silent"}')
        assert len(actions) == 1
        assert actions[0].type == "silent"

    def test_multiple_lines(self) -> None:
        content = (
            '{"type":"send","content":"first"}\n'
            '{"type":"send","content":"second"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 2
        assert actions[0].content == "first"
        assert actions[1].content == "second"

    def test_invalid_line_skipped(self) -> None:
        content = (
            '{"type":"send","content":"ok"}\n'
            "not valid json\n"
            '{"type":"send","content":"also ok"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 2

    def test_unknown_type_skipped(self) -> None:
        actions = BridgeClient._parse_jsonl(
            '{"type":"unknown","content":"x"}'
        )
        assert len(actions) == 0

    def test_empty_lines_ignored(self) -> None:
        content = '\n\n{"type":"silent"}\n\n'
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 1

    def test_not_a_dict_skipped(self) -> None:
        actions = BridgeClient._parse_jsonl("[1, 2, 3]")
        assert len(actions) == 0

    def test_multiline_json_object(self) -> None:
        content = (
            '{"type":"reply","content":"long text that gets'
            '\n split here","target_id":"m1"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 1
        assert actions[0].type == "reply"
        assert "long text that gets" in actions[0].content
        assert "split here" in actions[0].content
        assert actions[0].target_id == "m1"

    def test_multiline_json_with_complete_sibling(self) -> None:
        content = (
            '{"type":"reply","content":"broken'
            '\n line","target_id":"m1"}\n'
            '{"type":"silent"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 2
        assert actions[0].type == "reply"
        assert actions[1].type == "silent"

    def test_multiline_json_continuation_no_brace(self) -> None:
        content = (
            '{"type":"reply","content":"…some text'
            '\n","target_id":"m9"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 1
        assert actions[0].target_id == "m9"


class TestActionsToText:
    def test_roundtrip(self) -> None:
        actions = [BotAction(type="send", content="hello")]
        text = _actions_to_text(actions)
        parsed = BridgeClient._parse_jsonl(text)
        assert len(parsed) == 1
        assert parsed[0].type == "send"
        assert parsed[0].content == "hello"


class TestBrain:
    @pytest.fixture
    def mock_bridge(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_prompt_builder(self) -> MagicMock:
        return MagicMock()

    @pytest.fixture
    def mock_session_mgr(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_get_latest_snapshot(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_save_snapshot(self) -> AsyncMock:
        return AsyncMock()

    async def test_think_returns_actions(
        self,
        mock_bridge: AsyncMock,
        mock_prompt_builder: MagicMock,
        mock_session_mgr: AsyncMock,
        mock_get_latest_snapshot: AsyncMock,
        mock_save_snapshot: AsyncMock,
    ) -> None:
        mock_prompt_builder.build.return_value = ("system", "user")
        mock_bridge.consult.return_value = [
            BotAction(type="send", content="hi")
        ]

        brain = Brain(
            mock_bridge,
            mock_prompt_builder,
            mock_session_mgr,
            mock_get_latest_snapshot,
            mock_save_snapshot,
        )

        context: list[DomainMessage] = []
        actions = await brain.think(context)

        assert len(actions) == 1
        assert actions[0].type == "send"
        mock_prompt_builder.build.assert_called_once()
        mock_bridge.consult.assert_called_once_with("system", "user")
