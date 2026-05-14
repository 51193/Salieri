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
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from salieri.adapters.satori.domain import build_domain_message
from salieri.core.observer import Observer
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["SatoriWsClient"]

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
                    msg_data: object = body.get("message")
                    if isinstance(msg_data, dict):
                        domain_msg = build_domain_message(
                            msg_data,
                            channel_data=body.get("channel"),
                            guild_data=body.get("guild"),
                            user_data=body.get("user"),
                        )
                        await self._observer.on_message(domain_msg)

            elif op == 4:  # READY
                logins = msg.get("body", {}).get("logins", [])
                structured_info(logger, "ws ready", logins=len(logins))

