"""Tests for notifier abstractions."""

from __future__ import annotations

import asyncio

from salieri.core.notifier import AlarmNotifier, CombinedNotifier, MentionNotifier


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
