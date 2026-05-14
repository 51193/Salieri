"""Cursor — tracks the last message_id sent to MemoryBridge.

Persisted in a simple text file (.cursor) at the project root.
Ensures incremental context: only new messages are sent to the LLM.
"""

from __future__ import annotations

from pathlib import Path


class Cursor:
    """Tracks which QQ messages have already been sent to MemoryBridge."""

    def __init__(self, path: str = ".cursor") -> None:
        self._path: Path = Path(path)
        self._current: str | None = None

    def load(self) -> str | None:
        """Read cursor from file. Returns None if file doesn't exist."""
        if self._path.is_file():
            value: str = self._path.read_text().strip()
            self._current = value if value else None
        return self._current

    def get(self) -> str | None:
        """Return current cursor position."""
        return self._current

    def update(self, message_id: str) -> None:
        """Set cursor to a new position and persist to file."""
        self._current = message_id
        self._path.write_text(message_id)

    def set_initial(self, message_id: str) -> None:
        """Set cursor on first run. Only writes if no existing cursor."""
        if self._current is None:
            self.update(message_id)
