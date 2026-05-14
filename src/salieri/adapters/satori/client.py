"""Satori HTTP client — implements IMessageSink and IMessageSource.

Sends messages and fetches history via the Satori HTTP API.
On successful send, self-persists the sent message via an optional IMessageStore.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from salieri.adapters.satori.parser import parse as parse_elements
from salieri.adapters.satori.serializer import to_plain_text
from salieri.config import Settings
from salieri.core.message import DomainMessage
from salieri.core.ports import IMessageSink, IMessageSource, IMessageStore
from salieri.exceptions import SatoriAPIError
from salieri.logging import structured_debug

logger: logging.Logger = logging.getLogger(__name__)


class SatoriClient(IMessageSource, IMessageSink):
    """HTTP client for the Satori protocol API.

    Implements both IMessageSource (fetch) and IMessageSink (send).
    Optionally auto-persists sent messages via an IMessageStore.
    """

    def __init__(
        self,
        settings: Settings,
        store: IMessageStore | None = None,
    ) -> None:
        self._base_url: str = settings.satori_base_url.rstrip("/")
        self._token: str = settings.satori_token
        self._platform: str = settings.satori_platform
        self._bot_user_id: str = settings.satori_bot_user_id
        self._store: IMessageStore | None = store

    # ── IMessageSink ──────────────────────────────────────────────────

    async def send(
        self, channel_id: str, content: str, referrer: dict[str, object] | None = None
    ) -> DomainMessage:
        """Send a message. Returns the sent DomainMessage parsed from the API response.

        If a store is configured, the message is auto-persisted on success.
        """
        body: dict[str, object] = {
            "channel_id": channel_id,
            "content": content,
        }
        if referrer is not None:
            body["referrer"] = referrer

        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.post(
                f"{self._base_url}/v1/message.create",
                json=body,
                headers=self._headers(),
                timeout=30.0,
            )

        if response.status_code != 200:
            raise SatoriAPIError(
                f"message.create failed: {response.status_code} {response.text}"
            )

        data: list[dict[str, Any]] = response.json()
        if not data:
            raise SatoriAPIError("message.create returned empty response")

        msg = _parse_satori_message(data[0])
        structured_debug(
            logger,
            "message sent",
            channel_id=channel_id,
            message_id=msg.message_id,
        )

        if self._store is not None:
            await self._store.save(msg)

        return msg

    # ── IMessageSource ────────────────────────────────────────────────

    async def fetch_recent(
        self, channel_id: str, limit: int
    ) -> list[DomainMessage]:
        """Fetch recent messages from a channel."""
        body: dict[str, object] = {
            "channel_id": channel_id,
            "limit": limit,
            "direction": "before",
            "order": "desc",
        }

        async with httpx.AsyncClient() as client:
            response: httpx.Response = await client.post(
                f"{self._base_url}/v1/message.list",
                json=body,
                headers=self._headers(),
                timeout=30.0,
            )

        if response.status_code != 200:
            raise SatoriAPIError(
                f"message.list failed: {response.status_code} {response.text}"
            )

        data: dict[str, Any] = response.json()
        raw_data: object = data.get("data", [])
        msgs: list[dict[str, Any]] = (
            list(raw_data) if isinstance(raw_data, list) else []
        )
        return [_parse_satori_message(m) for m in msgs]

    # ── Helpers ───────────────────────────────────────────────────────

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {
            "Content-Type": "application/json",
            "Satori-Platform": self._platform,
            "Satori-User-ID": self._bot_user_id,
        }
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h


def _parse_satori_message(data: dict[str, Any]) -> DomainMessage:
    """Parse a Satori Message resource into a DomainMessage."""
    message_id: str = str(data.get("id", ""))
    content_raw: str = str(data.get("content", ""))
    timestamp_raw: object = data.get("created_at")
    timestamp: int = (
        int(float(str(timestamp_raw))) if timestamp_raw is not None else int(time.time() * 1000)
    )

    user_data: object = data.get("user")
    user_id: str = ""
    user_name: str = "unknown"
    if isinstance(user_data, dict):
        user_id = str(user_data.get("id", ""))
        nick: object = user_data.get("nick")
        name: object = user_data.get("name")
        if nick and str(nick):
            user_name = str(nick)
        elif name and str(name):
            user_name = str(name)

    channel_data: object = data.get("channel")
    channel_id: str = ""
    if isinstance(channel_data, dict):
        channel_id = str(channel_data.get("id", ""))

    guild_data: object = data.get("guild")
    guild_id: str | None = None
    if isinstance(guild_data, dict):
        guild_id = str(guild_data.get("id", ""))

    elements = parse_elements(content_raw)
    content_text: str = to_plain_text(elements)

    return DomainMessage(
        message_id=message_id,
        channel_id=channel_id,
        guild_id=guild_id,
        user_id=user_id,
        user_display_name=user_name,
        content_raw=content_raw,
        content_text=content_text,
        elements=elements,
        timestamp=timestamp,
    )
