"""Action executor — translates BotAction list into message sending."""

from __future__ import annotations

import logging

from salieri.adapters.satori.elements import Text
from salieri.adapters.satori.serializer import serialize as serialize_elements
from salieri.core.action import BotAction
from salieri.core.ports import IMessageSink
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)


class ActionExecutor:
    """Executes BotAction list by translating to IMessageSink calls."""

    def __init__(self, sink: IMessageSink, channel_id: str) -> None:
        self._sink: IMessageSink = sink
        self._channel_id: str = channel_id

    async def execute(self, actions: list[BotAction]) -> None:
        for action in actions:
            await self._execute_one(action)

    async def _execute_one(self, action: BotAction) -> None:
        if action.type == "silent":
            structured_info(logger, "action: silent")
            return

        referrer: dict[str, object] | None = None
        if action.type == "reply" and action.target_id:
            referrer = {"message_id": action.target_id}

        content: str = serialize_elements([Text(text=action.content)])
        msg = await self._sink.send(self._channel_id, content, referrer)
        structured_info(
            logger,
            f"action: {action.type}",
            message_id=msg.message_id,
            channel_id=self._channel_id,
        )
