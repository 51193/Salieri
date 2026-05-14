"""Domain messages — the canonical message representation in Salieri."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from salieri.adapters.satori.elements import Element

__all__ = ["DomainMessage"]


@dataclass
class DomainMessage:
    message_id: str
    channel_id: str
    guild_id: str | None
    user_id: str
    user_display_name: str
    content_raw: str
    content_text: str
    elements: list[Element] = field(default_factory=list)
    timestamp: int = 0
