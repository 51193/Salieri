"""Notifier abstraction — proactive wake-up sources for the Scheduler.

Notifiers produce wake events that tell the Scheduler "it's time to check
the group chat". Two implementations:

- ``AlarmNotifier``: wraps ``AlarmClock``, fires at configurable intervals
- ``MentionNotifier``: fires when the bot is @mentioned

``CombinedNotifier`` merges multiple notifiers into one — it wakes when
*any* of its children fire.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence

logger: logging.Logger = logging.getLogger(__name__)

__all__ = ["AlarmNotifier", "CombinedNotifier", "INotifier", "MentionNotifier"]


class INotifier(ABC):
    """A source of "wake up" events for the scheduler.

    Each notifier produces a discrete notification. The scheduler consumes
    them via ``wait(stop)`` which blocks until one fires or the system is
    shutting down.
    """

    @abstractmethod
    async def wait(self, stop: asyncio.Event) -> bool:
        """Block until a notification fires or ``stop`` is set.

        Returns:
            True if interrupted by ``stop`` (shutdown), False if a
            notification fired normally.
        """
        raise NotImplementedError


class AlarmNotifier(INotifier):
    """Wakes the scheduler at random intervals via an ``AlarmClock``.

    This is the *external* idle-wake timer — it fires when the bot has
    explicitly opted out of near-term glances (``next_glance=done``).
    """

    def __init__(self, min_interval: float, max_interval: float) -> None:
        self._min: float = min_interval
        self._max: float = max_interval

    async def wait(self, stop: asyncio.Event) -> bool:
        interval: float = self._next_interval()
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return True
        except asyncio.TimeoutError:
            return False

    def _next_interval(self) -> float:
        import random

        if self._min == self._max:
            return self._min
        return random.uniform(self._min, self._max)


class MentionNotifier(INotifier):
    """Wakes the scheduler when the bot is @mentioned.

    External code calls ``notify()`` when an ``<at>`` element targeting
    the bot is detected in an incoming message.  Consecutive mentions
    are collapsed — only one wake event is produced until the scheduler
    resets the notifier via ``reset()``.
    """

    def __init__(self) -> None:
        self._event: asyncio.Event = asyncio.Event()

    def notify(self) -> None:
        """Signal that a mention was received."""
        self._event.set()

    def reset(self) -> None:
        """Clear the mention flag. Called by the scheduler when it starts
        a new consultation so that only *new* mentions wake it next time."""
        self._event.clear()

    async def wait(self, stop: asyncio.Event) -> bool:
        mention_task = asyncio.create_task(self._event.wait())
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            [mention_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            mention_task.cancel()
            return True
        return False


class CombinedNotifier(INotifier):
    """Wakes when *any* child notifier fires (OR semantics)."""

    def __init__(self, *notifiers: INotifier) -> None:
        self._notifiers: Sequence[INotifier] = notifiers

    async def wait(self, stop: asyncio.Event) -> bool:
        tasks = [asyncio.create_task(n.wait(stop)) for n in self._notifiers]
        done, pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for t in pending:
            t.cancel()
        return any(t.result() for t in done if not t.cancelled())
