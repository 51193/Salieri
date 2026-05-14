"""Tests for notifier abstractions."""

from __future__ import annotations

import asyncio

from salieri.core.notifier import (
    AlarmNotifier,
    ColdStartNotifier,
    CombinedNotifier,
    MentionNotifier,
)


class TestAlarmNotifier:
    async def test_wait_tick_fires(self) -> None:
        notifier = AlarmNotifier(0.05, 0.05)
        stop = asyncio.Event()
        interrupted = await notifier.wait(stop)
        assert interrupted is False

    async def test_wait_stop_interrupts(self) -> None:
        notifier = AlarmNotifier(10.0, 10.0)
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.02)
            stop.set()

        asyncio.create_task(stop_soon())
        interrupted = await notifier.wait(stop)
        assert interrupted is True


class TestMentionNotifier:
    async def test_wait_blocks_until_notified(self) -> None:
        notifier = MentionNotifier()
        stop = asyncio.Event()

        async def notify_soon() -> None:
            await asyncio.sleep(0.02)
            notifier.notify()

        asyncio.create_task(notify_soon())
        interrupted = await notifier.wait(stop)
        assert interrupted is False

    async def test_wait_stop_interrupts(self) -> None:
        notifier = MentionNotifier()
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.02)
            stop.set()

        asyncio.create_task(stop_soon())
        interrupted = await notifier.wait(stop)
        assert interrupted is True

    async def test_reset_clears_mention(self) -> None:
        notifier = MentionNotifier()
        notifier.notify()
        notifier.reset()
        stop = asyncio.Event()

        # Should block for a bit then we cancel
        wait_task = asyncio.create_task(notifier.wait(stop))
        await asyncio.sleep(0.05)
        assert not wait_task.done()
        stop.set()
        interrupted = await wait_task
        assert interrupted is True


class TestColdStartNotifier:
    async def test_fires_when_threshold_reached(self) -> None:
        notifier = ColdStartNotifier(3)
        stop = asyncio.Event()

        notifier.on_message()
        notifier.on_message()

        # Not yet at threshold — should not fire
        wait_task = asyncio.create_task(notifier.wait(stop))
        await asyncio.sleep(0.03)
        assert not wait_task.done()

        notifier.on_message()  # reaches 3
        interrupted = await asyncio.wait_for(wait_task, timeout=0.5)
        assert interrupted is False
        assert notifier._fired is True

    async def test_immediate_fire_when_count_exceeds_threshold(self) -> None:
        notifier = ColdStartNotifier(2)
        notifier.on_message()
        notifier.on_message()
        stop = asyncio.Event()
        interrupted = await notifier.wait(stop)
        assert interrupted is False

    async def test_blocks_after_fired(self) -> None:
        notifier = ColdStartNotifier(1)
        notifier.on_message()
        stop = asyncio.Event()
        first = await notifier.wait(stop)
        assert first is False

        # Second wait should block (already fired)
        second_task = asyncio.create_task(notifier.wait(stop))
        await asyncio.sleep(0.03)
        assert not second_task.done()
        stop.set()
        assert await second_task is True

    async def test_stop_during_accumulation(self) -> None:
        notifier = ColdStartNotifier(10)
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.02)
            stop.set()

        asyncio.create_task(stop_soon())
        interrupted = await notifier.wait(stop)
        assert interrupted is True

    async def test_negative_threshold_raises(self) -> None:
        import pytest

        with pytest.raises(ValueError, match="threshold must be positive"):
            ColdStartNotifier(0)

    async def test_on_message_after_fired_noop(self) -> None:
        notifier = ColdStartNotifier(1)
        notifier.on_message()
        stop = asyncio.Event()
        await notifier.wait(stop)
        assert notifier._count == 1
        # These should be no-ops
        notifier.on_message()
        notifier.on_message()
        assert notifier._count == 1

    async def test_combined_with_cold_start(self) -> None:
        cold = ColdStartNotifier(1)
        alarm = AlarmNotifier(5.0, 5.0)
        combined = CombinedNotifier(alarm, cold)
        stop = asyncio.Event()

        cold.on_message()
        interrupted = await combined.wait(stop)
        assert interrupted is False


class TestCombinedNotifier:
    async def test_wakes_on_first_notifier(self) -> None:
        a = AlarmNotifier(0.05, 0.05)
        m = MentionNotifier()
        combined = CombinedNotifier(a, m)
        stop = asyncio.Event()
        # Alarm fires first
        interrupted = await combined.wait(stop)
        assert interrupted is False

    async def test_wakes_on_mention(self) -> None:
        a = AlarmNotifier(5.0, 5.0)
        m = MentionNotifier()
        combined = CombinedNotifier(a, m)
        stop = asyncio.Event()

        async def notify_soon() -> None:
            await asyncio.sleep(0.02)
            m.notify()

        asyncio.create_task(notify_soon())
        interrupted = await combined.wait(stop)
        assert interrupted is False

    async def test_stop_propagates(self) -> None:
        a = AlarmNotifier(5.0, 5.0)
        m = MentionNotifier()
        combined = CombinedNotifier(a, m)
        stop = asyncio.Event()

        async def stop_soon() -> None:
            await asyncio.sleep(0.02)
            stop.set()

        asyncio.create_task(stop_soon())
        interrupted = await combined.wait(stop)
        assert interrupted is True
