"""WS smoke test: concurrent receive + periodic echo.

- WebSocket receives all messages → persists to DB (non-blocking)
- Timer fires every 5s → reads DB → echoes latest message (non-blocking)
- Receive and send run independently as concurrent tasks
"""

from __future__ import annotations

import asyncio
import logging
import signal

from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.ws_client import SatoriWsClient
from salieri.config import Settings
from salieri.core.observer import Observer
from salieri.logging import configure_logging, structured_info
from salieri.store.message_store import MessageStore


def _format_ts(ts: int) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(ts / 1000.0).strftime("%H:%M:%S")

logger: logging.Logger = logging.getLogger("salieri.smoke")


async def echo_loop(
    store: MessageStore,
    sink: SatoriClient,
    channel_id: str,
    interval: float,
    max_rounds: int,
    stop: asyncio.Event,
) -> None:
    """Periodically read the latest DB message and echo it back."""
    count: int = 0
    while not stop.is_set() and (max_rounds == 0 or count < max_rounds):
        await asyncio.sleep(interval)
        if stop.is_set():
            break
        count += 1

        recent = await store.get_recent(100)
        if not recent:
            structured_info(logger, "echo: no messages in DB yet", round=count)
            continue

        # Find last message with non-empty text
        for msg in reversed(recent):
            if msg.content_text.strip():
                break
        else:
            structured_info(logger, "echo: all messages empty", round=count)
            continue

        echo_text: str = (
            f"[{_format_ts(msg.timestamp)}] {msg.user_display_name}"
            f"({msg.user_id}): {msg.content_text}"
        )
        sent = await sink.send(channel_id, echo_text)
        msg_id: str = sent.message_id
        structured_info(
            logger,
            "echo: sent",
            round=count,
            msg_id=msg_id[-8:],
            from_user=msg.user_display_name,
            text=echo_text[:60],
        )

    structured_info(logger, "echo loop done", rounds=count)


async def main() -> None:
    settings: Settings = Settings()
    configure_logging(logging.INFO)

    channel_id: str = "861839927"

    # ── Setup ─────────────────────────────────────────────────────────
    store: MessageStore = MessageStore(settings.db_path)
    await store.initialize()
    observer: Observer = Observer(store, settings.max_stored_messages)
    sink: SatoriClient = SatoriClient(settings, store=store)

    base: str = settings.satori_base_url.replace("http://", "ws://")
    wss_url: str = f"{base.rstrip('/')}/v1/events"
    ws: SatoriWsClient = SatoriWsClient(
        wss_url=wss_url,
        token=settings.satori_token,
        observer=observer,
    )

    # ── Signals ───────────────────────────────────────────────────────
    stop: asyncio.Event = asyncio.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: stop.set())
    loop.add_signal_handler(signal.SIGTERM, lambda: stop.set())

    # ── Start concurrent tasks ────────────────────────────────────────
    ws.start()  # non-blocking — runs in background task

    logger.info("warming up (fetching initial history)...")
    recent = await sink.fetch_recent(channel_id, limit=10)
    for msg in reversed(recent):
        await store.save(msg)
    logger.info("warmup: %d messages in DB", len(recent))

    logger.info("starting echo loop (5s interval, 5 rounds)...")
    echo_task: asyncio.Task[None] = asyncio.create_task(
        echo_loop(store, sink, channel_id, interval=5.0, max_rounds=5, stop=stop)
    )

    # Wait for echo to finish or SIGINT
    await echo_task
    logger.info("echo task finished, stopping...")

    await ws.stop()
    logger.info("done")


if __name__ == "__main__":
    asyncio.run(main())
