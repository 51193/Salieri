"""Tests for JSONL parsing (BridgeClient._parse_jsonl), Brain, and token registration."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from salieri.adapters.bridge.client import BridgeClient
from salieri.config import Settings
from salieri.core.action import BotAction
from salieri.core.brain import Brain
from salieri.core.message import DomainMessage
from salieri.exceptions import BridgeAPIError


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

    def test_next_glance_fast(self) -> None:
        actions = BridgeClient._parse_jsonl(
            '{"type":"next_glance","content":"fast"}'
        )
        assert len(actions) == 1
        assert actions[0].type == "next_glance"
        assert actions[0].content == "fast"

    def test_next_glance_done(self) -> None:
        actions = BridgeClient._parse_jsonl(
            '{"type":"next_glance","content":"done"}'
        )
        assert len(actions) == 1
        assert actions[0].type == "next_glance"
        assert actions[0].content == "done"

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
            '{"type":"silent","content":"x"}'
        )
        assert len(actions) == 0

    def test_empty_lines_ignored(self) -> None:
        content = '\n\n{"type":"next_glance","content":"done"}\n\n'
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
            '{"type":"next_glance","content":"done"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 2
        assert actions[0].type == "reply"
        assert actions[1].type == "next_glance"

    def test_multiline_json_continuation_no_brace(self) -> None:
        content = (
            '{"type":"reply","content":"…some text'
            '\n","target_id":"m9"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 1
        assert actions[0].target_id == "m9"

    def test_send_with_next_glance(self) -> None:
        content = (
            '{"type":"send","content":"hello"}\n'
            '{"type":"next_glance","content":"fast"}\n'
        )
        actions = BridgeClient._parse_jsonl(content)
        assert len(actions) == 2
        assert actions[0].type == "send"
        assert actions[1].type == "next_glance"
        assert actions[1].content == "fast"


class TestBrain:
    @pytest.fixture
    def mock_bridge(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_prompt_builder(self) -> MagicMock:
        return MagicMock()

    async def test_think_returns_actions(
        self,
        mock_bridge: AsyncMock,
        mock_prompt_builder: MagicMock,
    ) -> None:
        mock_prompt_builder.build.return_value = ("system", "user")
        mock_bridge.consult.return_value = [
            BotAction(type="send", content="hi"),
            BotAction(type="next_glance", content="done"),
        ]

        brain = Brain(
            bridge=mock_bridge,
            prompt_builder=mock_prompt_builder,
        )

        context: list[DomainMessage] = []
        actions = await brain.think(context)

        assert len(actions) == 2
        assert actions[0].type == "send"
        assert actions[1].type == "next_glance"
        mock_prompt_builder.build.assert_called_once()
        mock_bridge.consult.assert_called_once_with("system", "user")


class TestRegisterToken:
    @pytest.fixture
    def settings(self) -> Settings:
        return Settings(
            memory_bridge_url="http://localhost:8000",
            memory_bridge_admin_token="admin-token",
            llm_base_url="https://api.test.com",
            llm_api_key="sk-test",
            embed_base_url="https://embed.test.com",
            embed_api_key="sk-embed",
            embed_dims=1024,
            embed_provider="openai",
            session_window_size=10,
            memory_limit=5,
        )

    @pytest.mark.asyncio
    async def test_register_token_success(self, settings: Settings) -> None:
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.status_code = 201
        mock_response.json.return_value = {"token": "service-token-32chars"}

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post.return_value = mock_response

        with patch("httpx.AsyncClient", return_value=mock_client):
            token = await BridgeClient.register_token(settings)

        assert token == "service-token-32chars"

    @pytest.mark.asyncio
    async def test_register_token_failure(self, settings: Settings) -> None:
        mock_response = MagicMock(spec=httpx.Response)
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post.return_value = mock_response

        with patch("httpx.AsyncClient", return_value=mock_client), \
                pytest.raises(BridgeAPIError, match="failed to register token"):
            await BridgeClient.register_token(settings)
