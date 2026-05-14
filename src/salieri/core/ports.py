"""Abstract interfaces (ports) for the Salieri domain core.

All adapters and infrastructure implement these interfaces.
The core depends only on these ABCs — never on concrete implementations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from salieri.core.action import BotAction
from salieri.core.message import DomainMessage


class IMessageStore(ABC):
    """Message persistence and retrieval."""

    @abstractmethod
    async def save(self, msg: DomainMessage) -> None:
        """Persist a message. Silently skip duplicates (by message_id)."""
        raise NotImplementedError

    @abstractmethod
    async def get_recent(self, limit: int) -> list[DomainMessage]:
        """Return the most recent messages, ordered by timestamp ascending."""
        raise NotImplementedError

    @abstractmethod
    async def prune(self, keep: int) -> int:
        """Remove old messages, keeping the most recent `keep` entries.
        Returns the number of deleted rows."""
        raise NotImplementedError


class IMessageSource(ABC):
    """Fetch historical messages from upstream."""

    @abstractmethod
    async def fetch_recent(
        self, channel_id: str, limit: int
    ) -> list[DomainMessage]:
        raise NotImplementedError


class IMessageSink(ABC):
    """Send messages downstream."""

    @abstractmethod
    async def send(
        self, channel_id: str, content: str, referrer: dict[str, object] | None = None
    ) -> DomainMessage:
        """Send a message. Returns the sent DomainMessage (from the API response)."""
        raise NotImplementedError


class IBrain(ABC):
    """LLM consult — session management + call + output parsing."""

    @abstractmethod
    async def consult(
        self, system_prompt: str, user_context: str
    ) -> list[BotAction]:
        raise NotImplementedError


class IPromptBuilder(ABC):
    """Build system prompt and user context from domain messages."""

    @abstractmethod
    def build(
        self, context: list[DomainMessage]
    ) -> tuple[str, str]:
        """Returns (system_prompt, user_context)."""
        raise NotImplementedError


class IChannelSelector(ABC):
    """Select which channels to evoke on."""

    @abstractmethod
    def select_targets(self) -> list[tuple[str, str]]:
        """Returns [(guild_id, channel_id), ...]."""
        raise NotImplementedError
