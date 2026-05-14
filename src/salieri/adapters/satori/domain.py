"""Shared DomainMessage construction from Satori API responses.

Both the Satori HTTP client and WebSocket client construct DomainMessage
from raw Satori protocol data. This module provides the single authoritative
conversion function to keep the construction logic DRY.
"""

from __future__ import annotations

import time
from typing import Any

from salieri.adapters.satori.parser import parse as parse_elements
from salieri.adapters.satori.serializer import to_plain_text
from salieri.core.message import DomainMessage

__all__ = ["build_domain_message"]


def build_domain_message(
    data: dict[str, Any],
    *,
    channel_data: dict[str, Any] | None = None,
    guild_data: dict[str, Any] | None = None,
    user_data: dict[str, Any] | None = None,
) -> DomainMessage:
    """Build a DomainMessage from Satori protocol data.

    ``data`` is a Satori Message resource dict (from either
    ``message.list`` response items or event bodies).

    Optional ``channel_data``, ``guild_data``, and ``user_data``
    overrides are used by the WebSocket event receiver, which receives
    these as top-level fields in the event body alongside ``message``.
    """
    message_id: str = str(data.get("id", ""))
    content_raw: str = str(data.get("content", ""))
    timestamp_raw: object = data.get("created_at")
    timestamp: int = (
        int(float(str(timestamp_raw)))
        if timestamp_raw is not None
        else int(time.time() * 1000)
    )

    user_id: str = ""
    user_name: str = "unknown"
    user_src: dict[str, Any] | None = (
        user_data if isinstance(user_data, dict)
        else data.get("user")
    )
    if isinstance(user_src, dict):
        user_id = str(user_src.get("id", ""))
        nick: object = user_src.get("nick")
        name: object = user_src.get("name")
        if nick and str(nick):
            user_name = str(nick)
        elif name and str(name):
            user_name = str(name)

    channel_id: str = ""
    ch_src: dict[str, Any] | None = (
        channel_data if isinstance(channel_data, dict)
        else data.get("channel")
    )
    if isinstance(ch_src, dict):
        channel_id = str(ch_src.get("id", ""))

    guild_id: str | None = None
    g_src: dict[str, Any] | None = (
        guild_data if isinstance(guild_data, dict)
        else data.get("guild")
    )
    if isinstance(g_src, dict):
        guild_id = str(g_src.get("id", ""))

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
