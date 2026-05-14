"""E2E smoke test: SimpleEvoker echoes a recent message every few seconds.

Uses a FakeBrain (no MemoryBridge needed) — just echoes the most recent message.
Runs for 3 cycles then exits.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from collections.abc import Awaitable, Callable

from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.serializer import serialize as serialize_elements
from salieri.config import Settings
from salieri.core.action import BotAction
from salieri.core.evoker import SimpleEvoker
from salieri.core.message import DomainMessage
from salieri.core.prompt import PromptBuilder
from salieri.core.ports import IChannelSelector
from salieri.logging import configure_logging, structured_info
from salieri.store.message_store import MessageStore

logger: logging.Logger = logging.getLogger("salieri.smoke")


class EchoChannelSelector(IChannelSelector):
    def select_targets(self) -> list[tuple[str, str]]:
        return [("", "861839927")]


ConsultFn = Callable[[list[DomainMessage], str], Awaitable[list[BotAction]]]


def make_fake_brain(sink: SatoriClient) -> ConsultFn:
    """Create a fake consult function that echoes the most recent message."""

    async def consult(context: list[DomainMessage], channel_id: str) -> list[BotAction]:
        if not context:
            structured_info(logger, "fake brain: no context, silent")
            return [BotAction(type="silent")]

        # Find the last message with non-empty text
        for msg in reversed(context):
            if msg.content_text.strip():
                latest = msg
                break
        else:
            structured_info(logger, "fake brain: all messages empty, silent")
            return [BotAction(type="silent")]

        echo_text: str = f"[复读] {latest.content_text}"

        # Actually send the message
        sent = await sink.send(channel_id, echo_text)
        msg_id: str = sent.message_id
        structured_info(
            logger,
            "fake brain: echoed",
            from_user=latest.user_display_name,
            text=echo_text[:60],
            sent_id=msg_id,
        )
        return [BotAction(type="send", content=echo_text)]

    return consult


async def main() -> None:
    settings: Settings = Settings()
    configure_logging(logging.DEBUG)

    # ── Infrastructure ────────────────────────────────────────────────
    store: MessageStore = MessageStore(settings.db_path)
    await store.initialize()

    satori_client: SatoriClient = SatoriClient(settings)
    prompt_builder: PromptBuilder = PromptBuilder(
        settings.personality_file, settings.instruction_file
    )
    channel_selector: EchoChannelSelector = EchoChannelSelector()

    # ── Warmup: fetch recent messages into store ──────────────────────
    logger.info("warming up: fetching recent messages...")
    recent = await satori_client.fetch_recent("861839927", limit=10)
    for msg in reversed(recent):
        await store.save(msg)
    logger.info("warmup complete: %d messages stored", len(recent))

    # ── Fake brain (no MemoryBridge) ──────────────────────────────────
    consult_fn = make_fake_brain(satori_client)

    # ── Evoker: fire every 5 seconds, max 3 times ────────────────────
    evoker: SimpleEvoker = SimpleEvoker(
        store=store,
        prompt_builder=prompt_builder,
        channel_selector=channel_selector,
        consult_fn=consult_fn,
        interval=5.0,
        context_size=settings.context_window_size,
        max_fires=3,
    )

    # ── Handle SIGINT ─────────────────────────────────────────────────
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    stop_event: asyncio.Event = asyncio.Event()

    def _signal_handler() -> None:
        logger.info("received SIGINT, stopping...")
        stop_event.set()

    loop.add_signal_handler(signal.SIGINT, _signal_handler)

    # ── Run ───────────────────────────────────────────────────────────
    logger.info("starting SimpleEvoker (3 cycles, 5s interval)")
    evoker.start()

    # Wait until max_fires reached or SIGINT
    while evoker.fire_count < 3 and not stop_event.is_set():
        await asyncio.sleep(0.5)

    logger.info("stopping evoker (fired %d times)", evoker.fire_count)
    await evoker.stop()
    logger.info("done")


if __name__ == "__main__":
    asyncio.run(main())
