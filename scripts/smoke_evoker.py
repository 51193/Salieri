"""E2E smoke test: Notifier + Scheduler with fake Brain and fake Sink.

Walks through the real system link:
  Notifier → Scheduler (state machine) → Brain (fake) →
  ActionExecutor (real) → MessageStore (:memory:, real)

Only the two edge adapters are replaced:
  - FakeEchoBrain instead of BridgeClient
  - FakeSink instead of SatoriClient

Runs for a fixed number of consultations, then verifies messages were sent.
No external services (Satori, MemoryBridge) needed.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import signal
import tempfile
import time
from unittest.mock import MagicMock

from salieri.core.action import BotAction
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.message import DomainMessage
from salieri.core.notifier import AlarmNotifier, CombinedNotifier, MentionNotifier
from salieri.core.ports import IBrain, IMessageSink, IPromptBuilder
from salieri.core.scheduler import Scheduler
from salieri.logging import configure_logging, structured_info
from salieri.store.message_store import MessageStore

logger: logging.Logger = logging.getLogger("salieri.smoke")

_MAX_CONSULTATIONS: int = 3
_ALARM_INTERVAL: float = 0.3
_CHANNEL_ID: str = "test-channel"


class FakeEchoBrain(IBrain):
    """Echoes the most recent non-empty message from context."""

    async def consult(
        self, system_prompt: str, user_context: str
    ) -> list[BotAction]:
        lines = [line for line in user_context.strip().split("\n") if line.strip()]
        if not lines:
            structured_info(logger, "fake brain: empty context")
            return [BotAction(type="next_glance", content="done")]

        last = lines[-1]
        echo = f"[echo] {last[:80]}"
        structured_info(logger, "fake brain: echoing", text=echo)
        return [
            BotAction(type="send", content=echo),
            BotAction(type="next_glance", content="fast"),
        ]

    async def get_session(self) -> dict[str, object]:
        return {}


class FakePromptBuilder(IPromptBuilder):
    """Minimal prompt builder for smoke testing."""

    def build(self, context: list[DomainMessage]) -> tuple[str, str]:
        parts: list[str] = []
        for msg in context:
            ts = time.strftime("%H:%M", time.localtime(msg.timestamp))
            parts.append(f"[{ts}] {msg.user_display_name}: {msg.content_text}")
        return ("system: you are a chat bot", "\n".join(parts))


class FakeSink(IMessageSink):
    """Records sent messages instead of actually sending."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(
        self, channel_id: str, content: str, referrer: dict[str, object] | None = None
    ) -> DomainMessage:
        self.sent.append((channel_id, content))
        structured_info(
            logger,
            "fake sink: sent",
            channel_id=channel_id,
            content=content[:60],
            total=len(self.sent),
        )
        return DomainMessage(
            message_id=f"fake_{len(self.sent)}",
            channel_id=channel_id,
            guild_id=None,
            user_id="bot",
            user_display_name="Bot",
            content_raw=content,
            content_text=content,
            timestamp=int(time.time()),
        )


async def main() -> None:
    configure_logging(logging.INFO)

    # ── Real infrastructure ────────────────────────────────────────────
    tmpdir = tempfile.mkdtemp(prefix="salieri_smoke_")
    cursor = Cursor(path=f"{tmpdir}/.cursor")
    store = MessageStore(f"{tmpdir}/salieri.db")
    await store.initialize()

    # ── Fake edge adapters ─────────────────────────────────────────────
    fake_sink = FakeSink()
    fake_brain = FakeEchoBrain()
    prompt_builder = FakePromptBuilder()
    session_mgr = MagicMock()
    session_mgr.handle_consult_error = MagicMock()

    # ── Real core pipeline ─────────────────────────────────────────────
    executor = ActionExecutor(fake_sink, _CHANNEL_ID)
    brain = Brain(
        bridge=fake_brain,
        prompt_builder=prompt_builder,
        session_manager=session_mgr,
        get_latest_snapshot=lambda: None,
        save_snapshot=lambda _json, _sha: True,
    )
    mention_notifier = MentionNotifier()
    alarm_notifier = AlarmNotifier(_ALARM_INTERVAL, _ALARM_INTERVAL)
    combined_notifier = CombinedNotifier(alarm_notifier, mention_notifier)
    scheduler = Scheduler(
        brain=brain,
        store=store,
        cursor=cursor,
        executor=executor,
        notifier=combined_notifier,
        mention_notifier=mention_notifier,
        context_window_size=10,
    )

    # ── Seed messages ──────────────────────────────────────────────────
    seed = [
        DomainMessage(
            message_id=f"seed_{i}",
            channel_id=_CHANNEL_ID,
            guild_id=None,
            user_id=f"user_{i}",
            user_display_name=f"User{i}",
            content_raw=f"test message {i}",
            content_text=f"test message {i}",
            timestamp=1000 + i,
        )
        for i in range(5)
    ]
    for msg in seed:
        await store.save(msg)

    logger.info("seed: %d messages saved", len(seed))

    # ── Signal handling ────────────────────────────────────────────────
    stop: asyncio.Event = asyncio.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: stop.set())

    # ── Run: limited by a stop timer (not consultation count; state machine
    #    handles its own loops) ──────────────────────────────────────────
    logger.info("starting smoke test (%.1fs alarm)", _ALARM_INTERVAL)

    async def stop_after(seconds: float) -> None:
        await asyncio.sleep(seconds)
        if not stop.is_set():
            logger.info("smoke: time limit reached, stopping")
            stop.set()

    stop_task = asyncio.create_task(stop_after(_ALARM_INTERVAL * _MAX_CONSULTATIONS * 2))
    await scheduler.run(stop)

    try:
        await stop_task
    except asyncio.CancelledError:
        pass

    # ── Verify ────────────────────────────────────────────────────────
    logger.info("smoke test done — messages sent: %d", len(fake_sink.sent))
    assert len(fake_sink.sent) >= 1, (
        f"expected at least 1 sent message, got {len(fake_sink.sent)}"
    )

    for i, (ch, content) in enumerate(fake_sink.sent):
        assert ch == _CHANNEL_ID, f"sink[{i}]: wrong channel {ch}"
        assert "[echo]" in content, f"sink[{i}]: missing [echo] in {content}"
        logger.info("  sent[%d]: %s", i, content[:60])

    logger.info("all assertions passed")

    # ── Cleanup ────────────────────────────────────────────────────────
    shutil.rmtree(tmpdir, ignore_errors=True)
    logger.info("tmpdir cleaned: %s", tmpdir)


if __name__ == "__main__":
    asyncio.run(main())
