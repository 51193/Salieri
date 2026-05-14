"""MemoryBridge session lifecycle manager.

Handles session creation, detection of expired sessions, and
reconstruction from locally persisted session snapshots.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from salieri.adapters.bridge.client import BridgeClient
from salieri.core.ports import ISessionManager
from salieri.exceptions import SessionExpiredError
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["SessionManager"]

SnapshotList = list[dict[str, str]]
GetLatestSnapshot = Callable[[], Awaitable[SnapshotList | None]]
SaveSnapshot = Callable[[str, str], Awaitable[bool]]


class SessionManager(ISessionManager):
    """Manages the MemoryBridge session lifecycle.

    Encapsulates: create, detect expiry, reconstruct from local snapshots.
    """

    def __init__(self, client: BridgeClient) -> None:
        self._client: BridgeClient = client
        self._active: bool = False

    @property
    def is_active(self) -> bool:
        return self._active

    async def initialize(self) -> None:
        """Create the initial session on startup."""
        await self._client.create_session()
        self._active = True
        structured_info(
            logger,
            "session initialized",
            agent_id=self._client.agent_id,
            session_id=self._client.session_id,
        )

    async def ensure_session(
        self, get_latest_snapshot: GetLatestSnapshot, save_snapshot: SaveSnapshot
    ) -> None:
        """Ensure session is active. Reconstruct if expired."""
        if self._active:
            return
        await self._reconstruct(get_latest_snapshot, save_snapshot)

    async def mark_expired(self) -> None:
        """Called by brain.py when a SessionExpiredError is received."""
        self._active = False
        logger.warning("session marked as expired")

    async def handle_consult_error(
        self,
        error: Exception,
        get_latest_snapshot: GetLatestSnapshot,
        save_snapshot: SaveSnapshot,
    ) -> None:
        """Handle a consult error: if it's a session expiry, mark and retry.

        Returns normally after reconstruction, or re-raises the error.
        """
        if not isinstance(error, SessionExpiredError):
            raise error

        await self.mark_expired()
        await self._reconstruct(get_latest_snapshot, save_snapshot)

    async def _reconstruct(
        self,
        get_latest_snapshot: GetLatestSnapshot,
        save_snapshot: SaveSnapshot,
    ) -> None:
        """Reconstruct session from the latest locally persisted snapshot."""
        snapshot: SnapshotList | None = await get_latest_snapshot()

        initial_messages: list[dict[str, str]] = list(snapshot) if snapshot else []

        structured_info(
            logger,
            "reconstructing session",
            exchange_count=len(initial_messages),
        )

        await self._client.create_session(initial_messages)
        self._active = True
