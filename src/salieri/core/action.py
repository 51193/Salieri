"""Bot action — structured output from LLM."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = ["ActionType", "BotAction"]

ActionType = Literal["send", "reply", "silent"]


@dataclass
class BotAction:
    type: ActionType
    content: str = ""
    target_id: str | None = None
