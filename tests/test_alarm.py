"""Tests for AlarmClock."""

from __future__ import annotations

import asyncio
import time

import pytest

from salieri.core.alarm import AlarmClock


class TestAlarmClock:
    async def test_wait_tick_returns_false_when_interval_elapses(self) -> None:
        alarm = AlarmClock(0.05, 0.05)
        stop = asyncio.Event()

        t0 = time.monotonic()
        stopped = await alarm.wait_tick(stop)
        elapsed = time.monotonic() - t0

        assert stopped is False
        assert elapsed >= 0.04

    async def test_wait_tick_returns_true_when_stopped(self) -> None:
        alarm = AlarmClock(10.0, 10.0)
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.05)
            stop.set()

        asyncio.create_task(stop_soon())

        t0 = time.monotonic()
        stopped = await alarm.wait_tick(stop)
        elapsed = time.monotonic() - t0

        assert stopped is True
        assert elapsed < 1.0

    async def test_random_interval_within_bounds(self) -> None:
        alarm = AlarmClock(0.05, 0.15)
        stop = asyncio.Event()

        intervals: list[float] = []
        for _ in range(10):
            t0 = time.monotonic()
            stopped = await alarm.wait_tick(stop)
            intervals.append(time.monotonic() - t0)
            assert stopped is False

        for iv in intervals:
            assert 0.04 <= iv <= 0.20

    async def test_min_greater_than_max_raises(self) -> None:
        with pytest.raises(ValueError, match="min_interval must be <= max_interval"):
            AlarmClock(10.0, 5.0)

    async def test_negative_interval_raises(self) -> None:
        with pytest.raises(ValueError, match="min_interval must be positive"):
            AlarmClock(-1.0, 10.0)

    async def test_zero_interval_raises(self) -> None:
        with pytest.raises(ValueError, match="min_interval must be positive"):
            AlarmClock(0.0, 10.0)

    async def test_stop_already_set_returns_true_immediately(self) -> None:
        alarm = AlarmClock(10.0, 10.0)
        stop = asyncio.Event()
        stop.set()

        t0 = time.monotonic()
        stopped = await alarm.wait_tick(stop)
        elapsed = time.monotonic() - t0

        assert stopped is True
        assert elapsed < 0.5
