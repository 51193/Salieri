"""Brain — orchestrates LLM consult and action parsing.

Wires together prompt building and MemoryBridge calling.
"""

from __future__ import annotations

import logging

from salieri.core.action import BotAction
from salieri.core.message import DomainMessage
from salieri.core.ports import IBrain, IPromptBuilder
from salieri.logging import structured_info

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["Brain"]


class Brain:
    """Orchestrates the LLM consultation pipeline.

    Injectable dependencies: IBrain (bridge client), IPromptBuilder.
    Each instance is immutable after construction.
    """

    def __init__(
        self,
        bridge: IBrain,
        prompt_builder: IPromptBuilder,
    ) -> None:
        self._bridge: IBrain = bridge
        self._prompt_builder: IPromptBuilder = prompt_builder

    # ── Think ────────────────────────────────────────────────────────

    async def think(self, context: list[DomainMessage]) -> list[BotAction]:
        """Build prompt, consult LLM, return parsed actions."""
        system_prompt, user_context = self._prompt_builder.build(context)

        structured_info(
            logger,
            "brain consult",
            context_size=len(context),
            domain_size=len(user_context),
        )

        actions: list[BotAction] = await self._bridge.consult(
            system_prompt, user_context
        )

        structured_info(
            logger,
            "brain response",
            action_count=len(actions),
        )

        return actions
