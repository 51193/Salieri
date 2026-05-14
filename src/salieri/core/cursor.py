"""Cursor — tracks the last message timestamp sent to MemoryBridge.

Persisted in a simple text file (.cursor) at the project root.
Ensures incremental context: only messages newer than the cursor are sent to the LLM.

The cursor stores a Unix millisecond timestamp, NOT a message_id.
Message IDs (UUIDs) have no chronological ordering, so lexicographic comparison
on them is unreliable. Timestamp-based comparison correctly identifies new messages
regardless of message_id format.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Cursor"]


class Cursor:
    """Tracks which QQ messages (by timestamp) have been sent to MemoryBridge."""

    def __init__(self, path: str = ".cursor") -> None:
        self._path: Path = Path(path)
        self._current: int | None = None

    def load(self) -> int | None:
        """Read cursor from file. Returns None if file doesn't exist or is stale.

        If the existing file contains a non-integer (e.g. old-style message_id),
        treat it as non-existent — the cursor was from a prior version.
        """
        if not self._path.is_file():
            return None
        try:
            value: str = self._path.read_text().strip()
            self._current = int(value) if value else None
        except (ValueError, OSError):
            logger.info("stale cursor file (non-integer), resetting to None")
            self._current = None
        return self._current

    def get(self) -> int | None:
        """Return current cursor position (Unix millisecond timestamp)."""
        return self._current

    def update(self, timestamp: int) -> None:
        """Set cursor to a new timestamp position and persist to file."""
        self._current = timestamp
        self._path.write_text(str(timestamp))

    def set_initial(self, timestamp: int) -> None:
        """Set cursor on first run. Only writes if no existing cursor."""
        if self._current is None:
            self.update(timestamp)
