"""Observer — receives DomainMessage events and persists them.

This is a behavior class: created immutable, delegates persistence to IMessageStore.
Optionally invokes callbacks when messages are received and when the bot is @mentioned.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from salieri.logging import structured_debug, structured_info

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Observer"]

if TYPE_CHECKING:
    from salieri.adapters.satori.elements import At
    from salieri.core.message import DomainMessage
    from salieri.core.ports import IMessageStore


class Observer:
    """Observes incoming messages and persists them."""

    def __init__(
        self,
        store: IMessageStore,
        max_stored: int,
        *,
        on_receive: Callable[[], None] | None = None,
        on_mention: Callable[[], None] | None = None,
        bot_user_id: str = "",
    ) -> None:
        self._store: IMessageStore = store
        self._max_stored: int = max_stored
        self._on_receive: Callable[[], None] | None = on_receive
        self._on_mention: Callable[[], None] | None = on_mention
        self._bot_user_id: str = bot_user_id

    async def on_message(self, msg: DomainMessage) -> None:
        await self._store.save(msg)

        structured_debug(
            logger,
            "message persisted",
            message_id=msg.message_id,
            channel_id=msg.channel_id,
            user_id=msg.user_id,
        )

        pruned: int = await self._store.prune(self._max_stored)
        if pruned > 0:
            structured_debug(logger, "pruned old messages", count=pruned)

        if self._on_receive is not None:
            self._on_receive()

        if self._on_mention is not None and self._is_mentioned(msg):
            source = _mention_source(msg, self._bot_user_id)
            structured_info(
                logger, "@mention", source=source, message_id=msg.message_id
            )
            self._on_mention()

    def _is_mentioned(self, msg: DomainMessage) -> bool:
        for el in msg.elements:
            if el.tag == "at":
                at_el: At = el  # type: ignore[assignment]
                if at_el.type == "all":
                    return True
                if self._bot_user_id and at_el.id == self._bot_user_id:
                    return True
        return False


def _mention_source(msg: DomainMessage, bot_user_id: str) -> str:
    for el in msg.elements:
        if el.tag == "at":
            at_el: At = el  # type: ignore[assignment]
            if at_el.type == "all":
                return "@all"
            if bot_user_id and at_el.id == bot_user_id:
                return f"user={at_el.id}"
    return "unknown"
