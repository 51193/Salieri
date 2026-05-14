"""Observer — receives DomainMessage events and persists them.

This is a behavior class: created immutable, delegates persistence to IMessageStore.
"""

from __future__ import annotations

import logging

from salieri.core.message import DomainMessage
from salieri.core.ports import IMessageStore
from salieri.logging import structured_debug

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Observer"]


class Observer:
    """Observes incoming messages and persists them."""

    def __init__(self, store: IMessageStore, max_stored: int) -> None:
        self._store: IMessageStore = store
        self._max_stored: int = max_stored

    async def on_message(self, msg: DomainMessage) -> None:
        """Called when a message is received. Persists and prunes."""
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
