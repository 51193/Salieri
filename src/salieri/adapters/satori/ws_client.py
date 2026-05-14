"""Satori WebSocket event receiver.

Connects to the Satori SDK WebSocket endpoint (v1/events), sends IDENTIFY,
and receives a continuous stream of events. Each message-created event is
parsed into a DomainMessage and persisted via Observer.

Protocol spec: https://satori.chat/zh-CN/protocol/events.html
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from salieri.adapters.satori.parser import parse as parse_elements
from salieri.adapters.satori.serializer import to_plain_text
from salieri.core.message import DomainMessage
from salieri.core.observer import Observer
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

_HEARTBEAT_SECONDS: float = 10.0
_RECONNECT_BASE_DELAY: float = 1.0
_RECONNECT_MAX_DELAY: float = 30.0


class SatoriWsClient:
    """WebSocket client for receiving Satori events.

    Connects to the Satori SDK, authenticates, and continuously
    receives events. Each message-created event is persisted via Observer.
    """

    def __init__(
        self,
        wss_url: str,
        token: str,
        observer: Observer,
    ) -> None:
        self._url: str = wss_url
        self._token: str = token
        self._observer: Observer = observer
        self._task: asyncio.Task[None] | None = None
        self._reconnect: bool = True

    def start(self) -> None:
        if self._task is not None:
            return
        self._reconnect = True
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._reconnect = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        delay: float = _RECONNECT_BASE_DELAY
        while self._reconnect:
            try:
                await self._connect_loop()
                delay = _RECONNECT_BASE_DELAY
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("ws disconnected, reconnecting in %.1fs", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, _RECONNECT_MAX_DELAY)

    async def _connect_loop(self) -> None:
        structured_info(logger, "ws connecting", url=self._url)
        async with websockets.connect(self._url) as ws:
            structured_info(logger, "ws connected")

            await self._send_identify(ws)
            # Spawn heartbeat, wait for events
            hb: asyncio.Task[None] = asyncio.create_task(self._heartbeat(ws))
            try:
                await self._receive_events(ws)
            finally:
                hb.cancel()
                try:
                    await hb
                except asyncio.CancelledError:
                    pass

    async def _send_identify(self, ws: Any) -> None:
        body: dict[str, object] = {}
        if self._token:
            body["token"] = self._token
        identify: dict[str, object] = {"op": 3, "body": body}
        await ws.send(json.dumps(identify))
        structured_info(logger, "ws identify sent")

    async def _heartbeat(self, ws: Any) -> None:
        while True:
            await asyncio.sleep(_HEARTBEAT_SECONDS)
            try:
                await ws.send(json.dumps({"op": 1}))
            except ConnectionClosed:
                break

    async def _receive_events(self, ws: Any) -> None:
        async for raw in ws:
            msg: dict[str, Any] = json.loads(raw)
            op: int = msg.get("op", -1)

            if op == 0:  # EVENT
                body: dict[str, Any] = msg.get("body", {})
                if body.get("type") == "message-created":
                    domain_msg = _extract_message(body)
                    if domain_msg:
                        await self._observer.on_message(domain_msg)

            elif op == 4:  # READY
                logins = msg.get("body", {}).get("logins", [])
                structured_info(logger, "ws ready", logins=len(logins))


def _extract_message(body: dict[str, Any]) -> DomainMessage | None:
    """Extract a DomainMessage from a Satori event body."""
    msg_data: object = body.get("message")
    channel_data: object = body.get("channel")
    guild_data: object = body.get("guild")
    user_data: object = body.get("user")

    if not isinstance(msg_data, dict):
        return None

    message_id: str = str(msg_data.get("id", ""))
    content_raw: str = str(msg_data.get("content", ""))
    timestamp_raw: object = msg_data.get("created_at")
    timestamp: int = (
        int(float(str(timestamp_raw))) if timestamp_raw is not None else int(time.time() * 1000)
    )

    channel_id: str = ""
    if isinstance(channel_data, dict):
        channel_id = str(channel_data.get("id", ""))

    guild_id: str | None = None
    if isinstance(guild_data, dict):
        guild_id = str(guild_data.get("id", ""))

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
