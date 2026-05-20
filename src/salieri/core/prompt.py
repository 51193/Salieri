"""Prompt builder — assembles system prompt and user context.

Reads personality and instruction files, formats recent messages
into a context string for the LLM.
"""

from __future__ import annotations

import datetime
from pathlib import Path

from salieri.core.elements import At
from salieri.core.message import DomainMessage
from salieri.core.ports import IPromptBuilder
from salieri.exceptions import ConfigError

__all__ = ["PromptBuilder"]


class PromptBuilder(IPromptBuilder):
    """Builds the prompt sent to MemoryBridge/LLM.

    System prompt = personality.md + instruction.md
    User context = formatted recent messages.
    """

    def __init__(
        self, personality_file: str, instruction_file: str, bot_user_id: str = "",
    ) -> None:
        self._personality_path: Path = Path(personality_file)
        self._instruction_path: Path = Path(instruction_file)
        self._bot_user_id: str = bot_user_id

        if not self._personality_path.is_file():
            raise ConfigError(
                f"personality file not found: {self._personality_path}"
            )
        if not self._instruction_path.is_file():
            raise ConfigError(
                f"instruction file not found: {self._instruction_path}"
            )

    def build(self, context: list[DomainMessage]) -> tuple[str, str]:
        """Build (system_prompt, user_context) from recent messages.

        Files are re-read on every call to support hot-reloading.
        Returns "(自上次检查以来没有新消息)" when context is empty.
        """
        personality: str = self._read_file(self._personality_path)
        instruction: str = self._read_file(self._instruction_path)
        system_prompt: str = f"{personality}\n\n{instruction}"

        if context:
            user_context: str = self._format_context(context)
        else:
            user_context = "(自上次检查以来没有新消息)"
        return system_prompt, user_context

    # ── Helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _read_file(path: Path) -> str:
        """Read a text file. Fail if missing (should not happen after init check)."""
        if not path.is_file():
            raise ConfigError(f"file disappeared: {path}")
        return path.read_text(encoding="utf-8").strip()

    def _format_context(self, messages: list[DomainMessage]) -> str:
        """Format recent messages as a readable context string.

        Prefix markers:
        - ``[@]`` — this message @-mentions the bot (only from others)
        - ``>>``  — this message was sent by the bot itself
        """
        lines: list[str] = []
        for msg in messages:
            ts: str = _format_timestamp(msg.timestamp)
            name: str = msg.user_display_name or msg.user_id
            markers: list[str] = []
            is_self: bool = msg.user_id == self._bot_user_id and self._bot_user_id != ""
            if (
                not is_self
                and self._bot_user_id
                and self._message_mentions_bot(msg, self._bot_user_id)
            ):
                markers.append("[@]")
            if is_self:
                markers.append(">>")
            prefix: str = " ".join(markers) + " " if markers else ""
            lines.append(
                f"{prefix}[{ts}] {name}(uid:{msg.user_id}): {msg.content_text}"
            )

        return "\n".join(lines)

    @staticmethod
    def _message_mentions_bot(msg: DomainMessage, bot_user_id: str) -> bool:
        for el in msg.elements:
            if el.tag == "at":
                at_el: At = el  # type: ignore[assignment]
                if at_el.type == "all":
                    return True
                if bot_user_id and at_el.id == bot_user_id:
                    return True
        return False


def _format_timestamp(ts: int) -> str:
    """Format a Unix millisecond timestamp as HH:MM."""
    dt: datetime.datetime = datetime.datetime.fromtimestamp(ts / 1000.0)
    return dt.strftime("%H:%M")
