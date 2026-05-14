"""Bot action — structured output from LLM."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = ["ActionType", "BotAction", "NextGlanceSpeed"]

ActionType = Literal["send", "reply", "next_glance"]
NextGlanceSpeed = Literal["fast", "middle", "long", "done"]


@dataclass
class BotAction:
    type: ActionType
    content: str = ""
    target_id: str | None = None
