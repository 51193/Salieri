"""Satori HTTP client — implements IMessageSink and IMessageSource.

Sends messages and fetches history via the Satori HTTP API.
On successful send, self-persists the sent message via an optional IMessageStore.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from salieri.adapters.satori.domain import build_domain_message
from salieri.config import Settings
from salieri.core.message import DomainMessage
from salieri.core.ports import IMessageSink, IMessageSource, IMessageStore
from salieri.exceptions import SatoriAPIError
from salieri.logging import structured_debug

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["SatoriClient"]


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

        msg = build_domain_message(data[0])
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
        return [build_domain_message(m) for m in msgs]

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
