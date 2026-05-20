"""MemoryBridge HTTP client — implements IBrain.

Handles communication with the MemoryBridge API:
- POST /v1/admin/tokens  (token registration)
- POST /v1/chat/completions
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from salieri.config import Settings
from salieri.core.action import BotAction
from salieri.core.ports import IBrain
from salieri.exceptions import BridgeAPIError
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["BridgeClient"]

_VALID_ACTION_TYPES: set[str] = {"send", "reply", "next_glance"}


class BridgeClient(IBrain):
    """HTTP client for MemoryBridge API."""

    def __init__(self, settings: Settings) -> None:
        self._base_url: str = settings.memory_bridge_url.rstrip("/")
        self._token: str = settings.memory_bridge_token
        self._model: str = settings.llm_model
        self._thinking: bool = settings.llm_thinking
        self._reasoning_effort: str = settings.llm_reasoning_effort

    # ── Token Registration ────────────────────────────────────────────

    @staticmethod
    async def register_token(
        settings: Settings, *, memory_prompt: str | None = None,
    ) -> str:
        """Register a service token with MemoryBridge.

        Uses the admin token to call POST /v1/admin/tokens.
        Returns the generated service token string.
        """
        body: dict[str, object] = {
            "label": "salieri-bot",
            "main_llm_base_url": settings.llm_base_url,
            "main_llm_api_key": settings.llm_api_key,
            "memory_llm_base_url": settings.llm_base_url,
            "memory_llm_api_key": settings.llm_api_key,
            "memory_llm_provider": "openai",
            "embed_base_url": settings.embed_base_url,
            "embed_api_key": settings.embed_api_key,
            "embed_dims": settings.embed_dims,
            "embed_provider": settings.embed_provider,
            "session_window_size": settings.session_window_size,
            "memory_limit": settings.memory_limit,
        }
        if settings.embed_model:
            body["embed_body"] = {"model": settings.embed_model}
        if settings.llm_model:
            body["memory_llm_body"] = {"model": settings.llm_model}
        if memory_prompt:
            body["memory_prompt"] = memory_prompt

        base_url: str = settings.memory_bridge_url.rstrip("/")
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.memory_bridge_admin_token}",
        }

        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.post(
                f"{base_url}/v1/admin/tokens",
                json=body,
                headers=headers,
                timeout=30.0,
            )

        if response.status_code == 201:
            data: dict[str, Any] = response.json()
            token: str = str(data.get("token", ""))
            structured_info(
                logger, "bridge token registered", token_prefix=token[:12],
            )
            return token

        raise BridgeAPIError(
            f"failed to register token: {response.status_code} {response.text}"
        )

    # ── Chat ──────────────────────────────────────────────────────────

    async def consult(
        self, system_prompt: str, user_context: str
    ) -> list[BotAction]:
        """Send a chat completion request and parse the structured output."""
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_context},
        ]

        body: dict[str, object] = {
            "messages": messages,
            "stream": False,
        }
        if self._model:
            body["model"] = self._model
        if self._thinking:
            body["thinking"] = {"type": "enabled"}
            if self._reasoning_effort:
                body["reasoning_effort"] = self._reasoning_effort

        try:
            async with httpx.AsyncClient() as client:
                response: httpx.Response = await client.post(
                    f"{self._base_url}/v1/chat/completions",
                    json=body,
                    headers=self._headers(),
                    timeout=120.0,
                )
        except httpx.TimeoutException as e:
            raise BridgeAPIError(f"bridge request timed out: {e}") from e

        if response.status_code == 502:
            raise BridgeAPIError("MemoryBridge provider error (502)")
        if response.status_code != 200:
            raise BridgeAPIError(
                f"bridge returned {response.status_code}: {response.text}"
            )

        data: dict[str, Any] = response.json()
        return self._parse_actions(data)

    # ── Output parsing ────────────────────────────────────────────────

    def _parse_actions(self, data: dict[str, Any]) -> list[BotAction]:
        """Parse structured JSONL output from LLM response.

        Each line is independently parsed. Invalid lines are skipped.
        """
        choices: list[dict[str, Any]] = data.get("choices", [])
        if not choices:
            return []

        message: dict[str, Any] = choices[0].get("message", {})
        content: str = str(message.get("content", ""))

        return self._parse_jsonl(content)

    @staticmethod
    def _parse_jsonl(content: str) -> list[BotAction]:
        """Parse newline-delimited JSON into BotAction list.

        LLMs may emit literal newlines within a JSON object when the content
        field is long (token-boundary splits).  Lines that do NOT start with
        ``{`` are treated as continuations of the previous line and are
        accumulated until a valid JSON object emerges.
        """
        import json

        actions: list[BotAction] = []
        buffer: str = ""

        for line in content.splitlines():
            stripped: str = line.strip()
            if not stripped:
                continue

            candidate: str = buffer + stripped
            try:
                obj: dict[str, Any] = json.loads(candidate)
            except json.JSONDecodeError:
                if stripped.startswith("{"):
                    if buffer:
                        logger.warning(
                            "failed to parse JSON line: %s", buffer[:100]
                        )
                    buffer = stripped
                else:
                    buffer = candidate
                continue

            buffer = ""
            if not isinstance(obj, dict):
                continue

            action_type: str = str(obj.get("type", ""))
            if action_type not in _VALID_ACTION_TYPES:
                logger.warning("unknown action type: %s", action_type)
                continue

            actions.append(
                BotAction(
                    type=action_type,  # type: ignore[arg-type]
                    content=str(obj.get("content", "")),
                    target_id=obj.get("target_id"),
                )
            )

        if buffer:
            try:
                obj = json.loads(buffer)
            except json.JSONDecodeError:
                logger.warning("failed to parse JSON line: %s", buffer[:100])
            else:
                if isinstance(obj, dict):
                    action_type = str(obj.get("type", ""))
                    if action_type in _VALID_ACTION_TYPES:
                        actions.append(
                            BotAction(
                                type=action_type,  # type: ignore[arg-type]
                                content=str(obj.get("content", "")),
                                target_id=obj.get("target_id"),
                            )
                        )

        return actions

    # ── Helpers ───────────────────────────────────────────────────────

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {"Content-Type": "application/json"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h
