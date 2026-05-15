"""SQLite implementation of IMessageStore.

Stores DomainMessage records, session snapshots (for MemoryBridge session
recovery), and provides cursor-based incremental message queries.
"""

from __future__ import annotations

import json
from typing import Any

import aiosqlite

from salieri.core.message import DomainMessage
from salieri.core.ports import IMessageStore

__all__ = ["MessageStore"]

_CREATE_MESSAGES_SQL: str = """
CREATE TABLE IF NOT EXISTS messages (
    message_id   TEXT PRIMARY KEY,
    channel_id   TEXT NOT NULL,
    guild_id     TEXT,
    user_id      TEXT NOT NULL,
    user_name    TEXT NOT NULL,
    content      TEXT NOT NULL,
    plain_text   TEXT NOT NULL,
    timestamp    INTEGER NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

_CREATE_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_timestamp ON messages(timestamp DESC);",
    "CREATE INDEX IF NOT EXISTS idx_channel ON messages(channel_id);",
]

_CREATE_SNAPSHOTS_SQL: str = """
CREATE TABLE IF NOT EXISTS session_snapshots (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    messages   TEXT NOT NULL,
    sha        TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

_INSERT_MESSAGE_SQL: str = """
INSERT OR IGNORE INTO messages
    (message_id, channel_id, guild_id, user_id, user_name, content, plain_text, timestamp)
VALUES (?, ?, ?, ?, ?, ?, ?, ?);
"""

_SELECT_RECENT_SQL: str = """
SELECT message_id, channel_id, guild_id, user_id, user_name, content, plain_text, timestamp
FROM (
    SELECT * FROM messages ORDER BY timestamp DESC LIMIT ?
)
ORDER BY timestamp ASC;
"""

_SELECT_AFTER_SQL: str = """
SELECT message_id, channel_id, guild_id, user_id, user_name, content, plain_text, timestamp
FROM messages
WHERE timestamp > ?
ORDER BY timestamp ASC
LIMIT ?;
"""

_PRUNE_SQL: str = """
DELETE FROM messages
WHERE message_id NOT IN (
    SELECT message_id FROM messages ORDER BY timestamp DESC LIMIT ?
);
"""

_INSERT_SNAPSHOT_SQL: str = """
INSERT OR IGNORE INTO session_snapshots (messages, sha) VALUES (?, ?);
"""

_SELECT_LATEST_SNAPSHOT_SQL: str = """
SELECT messages FROM session_snapshots ORDER BY id DESC LIMIT 1;
"""


class MessageStore(IMessageStore):
    """SQLite-backed message store."""

    def __init__(self, db_path: str) -> None:
        self._db_path: str = db_path

    async def initialize(self) -> None:
        """Create tables and indexes if they don't exist."""
        if self._db_path != ":memory:":
            import os

            dirname: str = os.path.dirname(self._db_path) or "."
            os.makedirs(dirname, exist_ok=True)
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(_CREATE_MESSAGES_SQL)
            for idx_sql in _CREATE_INDEXES:
                await db.execute(idx_sql)
            await db.execute(_CREATE_SNAPSHOTS_SQL)
            await db.commit()

    # ── Messages ──────────────────────────────────────────────────────

    async def save(self, msg: DomainMessage) -> None:
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                _INSERT_MESSAGE_SQL,
                (
                    msg.message_id,
                    msg.channel_id,
                    msg.guild_id,
                    msg.user_id,
                    msg.user_display_name,
                    msg.content_raw,
                    msg.content_text,
                    msg.timestamp,
                ),
            )
            await db.commit()

    async def get_recent(self, limit: int) -> list[DomainMessage]:
        async with aiosqlite.connect(self._db_path) as db:
            cursor: aiosqlite.Cursor = await db.execute(_SELECT_RECENT_SQL, (limit,))
            rows: list[Any] = list(await cursor.fetchall())
            return [self._row_to_message(row) for row in rows]

    async def get_messages_after(
        self, cursor_ts: int | None, limit: int
    ) -> list[DomainMessage]:
        """Get messages newer than cursor_ts (Unix millisecond), limited to `limit`."""
        if cursor_ts is None:
            return await self.get_recent(limit)

        async with aiosqlite.connect(self._db_path) as db:
            cursor: aiosqlite.Cursor = await db.execute(
                _SELECT_AFTER_SQL, (cursor_ts, limit)
            )
            rows: list[Any] = list(await cursor.fetchall())
            return [self._row_to_message(row) for row in rows]

    async def prune(self, keep: int) -> int:
        async with aiosqlite.connect(self._db_path) as db:
            cursor: aiosqlite.Cursor = await db.execute("SELECT COUNT(*) FROM messages")
            row: Any = await cursor.fetchone()
            before: int = int(_row_value(row, 0))
            await db.execute(_PRUNE_SQL, (keep,))
            await db.commit()
            cursor = await db.execute("SELECT COUNT(*) FROM messages")
            row = await cursor.fetchone()
            after: int = int(_row_value(row, 0))
            return before - after

    # ── Session snapshots ─────────────────────────────────────────────

    async def save_snapshot(self, messages_json: str, sha: str) -> bool:
        """Save a session snapshot. Returns True if inserted, False if duplicate."""
        async with aiosqlite.connect(self._db_path) as db:
            cursor: aiosqlite.Cursor = await db.execute(
                _INSERT_SNAPSHOT_SQL, (messages_json, sha)
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_latest_snapshot(self) -> list[dict[str, str]] | None:
        """Get the most recent session snapshot as a list of exchange dicts."""
        async with aiosqlite.connect(self._db_path) as db:
            cursor: aiosqlite.Cursor = await db.execute(_SELECT_LATEST_SNAPSHOT_SQL)
            row: Any = await cursor.fetchone()
            if row is None:
                return None
            raw: str = _row_value(row, 0)
            try:
                parsed: object = json.loads(raw)
                if isinstance(parsed, list):
                    return [
                        {"role": str(m.get("role", "")), "content": str(m.get("content", ""))}
                        for m in parsed
                        if isinstance(m, dict)
                    ]
            except json.JSONDecodeError:
                import logging

                _logger = logging.getLogger("salieri.store")
                _logger.warning("corrupted session snapshot, treating as missing")
            return None

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _row_to_message(row: Any) -> DomainMessage:
        return DomainMessage(
            message_id=_row_value(row, 0),
            channel_id=_row_value(row, 1),
            guild_id=_row_value(row, 2) or None,
            user_id=_row_value(row, 3),
            user_display_name=_row_value(row, 4),
            content_raw=_row_value(row, 5),
            content_text=_row_value(row, 6),
            timestamp=int(_row_value(row, 7)),
        )


def _row_value(row: Any, index: int) -> str:
    """Extract a string value from a sqlite3.Row by index."""
    values: tuple[Any, ...] = tuple(row)
    return str(values[index])
