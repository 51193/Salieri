"""Brain — orchestrates LLM consult, action parsing, and session sync.

Wires together prompt building, session management, and MemoryBridge calling.
Handles session sync with SHA-based dedup snapshots and a watchdog timer.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable

from salieri.adapters.bridge.session import SessionManager
from salieri.core.action import BotAction
from salieri.core.message import DomainMessage
from salieri.core.ports import IBrain, IPromptBuilder
from salieri.exceptions import BridgeAPIError
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

SnapshotList = list[dict[str, str]] | None
GetLatestSnapshot = Callable[[], Awaitable[SnapshotList]]
SaveSnapshot = Callable[[str, str], Awaitable[bool]]


class Brain:
    """Orchestrates the LLM consultation pipeline.

    Injectable dependencies: IBrain (bridge client), IPromptBuilder, SessionManager.
    Each instance is immutable after construction.
    """

    def __init__(
        self,
        bridge: IBrain,
        prompt_builder: IPromptBuilder,
        session_manager: SessionManager,
        get_latest_snapshot: GetLatestSnapshot,
        save_snapshot: SaveSnapshot,
        watchdog_interval: int = 300,
    ) -> None:
        self._bridge: IBrain = bridge
        self._prompt_builder: IPromptBuilder = prompt_builder
        self._session_mgr: SessionManager = session_manager
        self._get_latest_snapshot: GetLatestSnapshot = get_latest_snapshot
        self._save_snapshot: SaveSnapshot = save_snapshot
        self._watchdog_interval: int = watchdog_interval
        self._watchdog_task: asyncio.Task[None] | None = None
        self._last_sync_time: float = 0.0

    # ── Think ────────────────────────────────────────────────────────

    async def think(self, context: list[DomainMessage]) -> list[BotAction]:
        """Build prompt, consult LLM, return parsed actions.

        Handles session expiry by reconstructing and retrying once.
        """
        system_prompt, user_context = self._prompt_builder.build(context)

        structured_info(
            logger,
            "brain consult",
            context_size=len(context),
            domain_size=len(user_context),
        )

        try:
            actions: list[BotAction] = await self._bridge.consult(
                system_prompt, user_context
            )
        except BridgeAPIError as e:
            await self._session_mgr.handle_consult_error(
                e, self._get_latest_snapshot, self._save_snapshot
            )
            actions = await self._bridge.consult(system_prompt, user_context)

        structured_info(
            logger,
            "brain response",
            action_count=len(actions),
        )

        return actions

    # ── Session sync ─────────────────────────────────────────────────

    async def sync_session(self) -> None:
        """Fetch the full session from MemoryBridge and SHA-dedup persist it.

        This is the canonical persistence path for session exchanges.
        MemoryBridge is the source of truth; Salieri mirrors via snapshots.
        """
        from salieri.adapters.bridge.client import BridgeClient

        if not isinstance(self._bridge, BridgeClient):
            return

        bridge: BridgeClient = self._bridge
        try:
            data = await bridge.get_session()
        except Exception as e:
            logger.warning("sync_session: %s", e)
            return

        messages: list[dict[str, object]] = data.get("messages", [])
        if not messages:
            return

        messages_json: str = json.dumps(messages, ensure_ascii=False)
        sha: str = hashlib.sha256(messages_json.encode()).hexdigest()

        saved: bool = await self._save_snapshot(messages_json, sha)
        if saved:
            structured_info(
                logger,
                "session snapshot saved",
                exchanges=len(messages),
                sha=sha[:12],
            )

        self._last_sync_time = asyncio.get_event_loop().time()

    # ── Watchdog ─────────────────────────────────────────────────────

    def start_watchdog(self) -> None:
        if self._watchdog_task is not None:
            return
        self._last_sync_time = asyncio.get_event_loop().time()
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())

    async def stop_watchdog(self) -> None:
        if self._watchdog_task is None:
            return
        self._watchdog_task.cancel()
        try:
            await self._watchdog_task
        except asyncio.CancelledError:
            pass
        self._watchdog_task = None

    async def _watchdog_loop(self) -> None:
        while True:
            await asyncio.sleep(self._watchdog_interval)
            elapsed: float = (
                asyncio.get_event_loop().time() - self._last_sync_time
            )
            if elapsed >= self._watchdog_interval:
                logger.info("watchdog: forcing session sync (%.0fs since last)", elapsed)
                await self.sync_session()


def _actions_to_text(actions: list[BotAction]) -> str:
    """Serialize BotAction list to a text representation."""
    parts: list[str] = []
    for a in actions:
        parts.append(
            json.dumps(
                {
                    "type": a.type,
                    "content": a.content,
                    "target_id": a.target_id,
                },
                ensure_ascii=False,
            )
        )
    return "\n".join(parts)
