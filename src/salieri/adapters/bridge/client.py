"""MemoryBridge HTTP client — implements IBrain.

Handles communication with the MemoryBridge API:
- POST /v1/sessions
- POST /v1/chat/completions
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from salieri.config import Settings
from salieri.core.action import BotAction
from salieri.core.ports import IBrain
from salieri.exceptions import BridgeAPIError, SessionExpiredError
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

_VALID_ACTION_TYPES: set[str] = {"send", "reply", "silent"}


class BridgeClient(IBrain):
    """HTTP client for MemoryBridge API."""

    def __init__(self, settings: Settings) -> None:
        self._base_url: str = settings.memory_bridge_url.rstrip("/")
        self._token: str = settings.memory_bridge_token
        self._model: str = settings.llm_model
        self._agent_id: str = settings.agent_id
        self._session_id: str = settings.agent_session_id

    @property
    def agent_id(self) -> str:
        return self._agent_id

    @property
    def session_id(self) -> str:
        return self._session_id

    # ── Session management ────────────────────────────────────────────

    async def create_session(
        self, initial_messages: list[dict[str, str]] | None = None
    ) -> None:
        """Create a new MemoryBridge session."""
        body: dict[str, object] = {
            "agent_id": self._agent_id,
            "agent_session_id": self._session_id,
        }
        if initial_messages:
            body["initial_messages"] = initial_messages

        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.post(
                f"{self._base_url}/v1/sessions",
                json=body,
                headers=self._headers(),
                timeout=60.0,
            )

        if response.status_code == 409:
            logger.debug("session already exists, continuing")
            return

        if response.status_code != 201:
            raise BridgeAPIError(
                f"failed to create session: {response.status_code} {response.text}"
            )

        structured_info(
            logger,
            "bridge session created",
            agent_id=self._agent_id,
            session_id=self._session_id,
        )

    async def get_session(self) -> dict[str, Any]:
        """Fetch the current MemoryBridge session (full exchange list)."""
        url: str = f"{self._base_url}/v1/sessions/{self._agent_id}/{self._session_id}"
        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.get(
                url,
                headers=self._headers(),
                timeout=60.0,
            )

        if response.status_code == 404:
            raise SessionExpiredError(
                f"session not found: {self._agent_id}/{self._session_id}"
            )
        if response.status_code != 200:
            raise BridgeAPIError(
                f"get session failed: {response.status_code} {response.text}"
            )

        return response.json()  # type: ignore[no-any-return]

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
            "model": self._model,
            "messages": messages,
            "agent_id": self._agent_id,
            "agent_session_id": self._session_id,
            "memory_enabled": True,
            "stream": False,
        }

        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.post(
                f"{self._base_url}/v1/chat/completions",
                json=body,
                headers=self._headers(),
                timeout=120.0,
            )

        if response.status_code == 404:
            raise SessionExpiredError(
                f"session not found: {self._agent_id}/{self._session_id}"
            )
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
        """Parse newline-delimited JSON into BotAction list."""
        actions: list[BotAction] = []
        for line in content.splitlines():
            stripped: str = line.strip()
            if not stripped:
                continue

            try:
                obj: dict[str, Any] = json.loads(stripped)
            except json.JSONDecodeError:
                logger.warning("failed to parse JSON line: %s", stripped[:100])
                continue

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

        return actions

    # ── Helpers ───────────────────────────────────────────────────────

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {"Content-Type": "application/json"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h
