"""Smoke integration tests — require a running MemoryBridge instance.

These tests use real MemoryBridge on localhost:8000 to verify the full
integration path: token registration + chat completion + JSONL parsing.

Run with:  pytest -v -m smoke
"""

from __future__ import annotations

import pytest

from salieri.adapters.bridge.client import BridgeClient
from salieri.config import Settings


def _check_memory_bridge_alive() -> bool:
    import httpx

    try:
        r = httpx.get("http://localhost:8000/health", timeout=5.0)
        return r.status_code == 200
    except Exception:
        return False


def _settings() -> Settings:
    return Settings(_env_file=".env")  # type: ignore[call-arg]


pytestmark = pytest.mark.smoke


class TestSmokeTokenRegistration:
    @pytest.mark.asyncio
    async def test_register_and_chat(self) -> None:
        if not _check_memory_bridge_alive():
            pytest.skip("MemoryBridge not reachable at localhost:8000")

        settings = _settings()
        if not settings.memory_bridge_admin_token:
            pytest.skip("MEMORY_BRIDGE_ADMIN_TOKEN not set")

        token = await BridgeClient.register_token(settings)
        assert token, "expected non-empty token"
        assert len(token) >= 16, f"token too short: {len(token)}"

        settings.memory_bridge_token = token
        client = BridgeClient(settings)

        actions = await client.consult(
            system_prompt=(
                '你是一个QQ群聊机器人。你必须用JSONL格式回复，'
                '每行一个JSON对象。有效的type类型: send, reply, next_glance。'
                '示例输出:\n'
                '{"type":"send","content":"你好"}\n'
                '{"type":"next_glance","content":"done"}\n'
                '只输出JSONL，不要输出其他内容。'
            ),
            user_context=(
                "[10:30] Alice: 你好\n"
                "[10:31] Bob: 今天天气怎么样？"
            ),
        )

        assert isinstance(actions, list)
        assert len(actions) > 0, "expected at least one action"
        assert actions[0].type in ("send", "reply", "next_glance")
        assert actions[0].content


class TestSmokeConsultParsing:
    @pytest.mark.asyncio
    async def test_consult_returns_valid_jsonl(self) -> None:
        if not _check_memory_bridge_alive():
            pytest.skip("MemoryBridge not reachable at localhost:8000")

        settings = _settings()
        if not settings.memory_bridge_token:
            pytest.skip("MEMORY_BRIDGE_TOKEN not set")

        client = BridgeClient(settings)
        actions = await client.consult(
            system_prompt=(
                '你是助手。输出一行JSON: '
                '{"type":"send","content":"你好"}'
            ),
            user_context="[10:30] 用户: 你好",
        )

        assert len(actions) >= 1
        for action in actions:
            assert action.type in ("send", "reply", "next_glance")
            assert hasattr(action, "content")
