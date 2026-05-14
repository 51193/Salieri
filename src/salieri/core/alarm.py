"""Alarm clock — random-interval tick producer.

Produces ticks at random intervals within [min_interval, max_interval] seconds.
The alarm is a passive notifier: it signals "time to consider speaking" but
makes no decisions about whether to actually speak. That is the Scheduler's job.

Future extensions: sleep schedules, active-hours windows, adaptive intervals.
"""

from __future__ import annotations

import asyncio
import random

__all__ = ["AlarmClock"]


class AlarmClock:
    """Random-interval tick producer.

    Immutable after construction. Does not hold references to upper layers.
    """

    def __init__(self, min_interval: float, max_interval: float) -> None:
        if min_interval <= 0:
            raise ValueError("min_interval must be positive")
        if max_interval <= 0:
            raise ValueError("max_interval must be positive")
        if min_interval > max_interval:
            raise ValueError("min_interval must be <= max_interval")
        self._min: float = min_interval
        self._max: float = max_interval

    async def wait_tick(self, stop: asyncio.Event) -> bool:
        """Block until the next tick or until `stop` is set.

        Returns True if interrupted by stop, False if the interval elapsed normally.
        """
        interval = self._next_interval()
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return True
        except asyncio.TimeoutError:
            return False

    def _next_interval(self) -> float:
        if self._min == self._max:
            return self._min
        return random.uniform(self._min, self._max)
