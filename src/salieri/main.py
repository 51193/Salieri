"""Application entry point.

Wires the full pipeline:
  WS receiver -> DB -> Cursor -> incremental context ->
  PromptBuilder -> Brain -> MemoryBridge -> BotAction -> Satori send

All blocking operations (sleep, think, sync) are interruptible via Ctrl+C.

Usage:
  salieri            Start the evocation gateway
  salieri --init     Initialize the database (creates tables)
  salieri --version  Print version and exit
  salieri --help     Show this help
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from pathlib import Path

from salieri import __version__
from salieri.adapters.bridge.client import BridgeClient
from salieri.adapters.bridge.session import SessionManager
from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.ws_client import SatoriWsClient
from salieri.config import Settings
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.message import DomainMessage
from salieri.core.observer import Observer
from salieri.core.prompt import PromptBuilder
from salieri.logging import configure_logging, structured_info
from salieri.store.message_store import MessageStore

logger: logging.Logger = logging.getLogger("salieri")

CHANNEL_ID: str = "861839927"
EVOKE_INTERVAL: float = 15.0


async def _stopable_sleep(stop: asyncio.Event, seconds: float) -> bool:
    """Sleep, but return True immediately if `stop` is set."""
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
        return True
    except asyncio.TimeoutError:
        return False


async def _init_db() -> None:
    settings = Settings()
    logger.info("cwd: %s", Path.cwd())
    store = MessageStore(settings.db_path)
    await store.initialize()
    logger.info("database initialized: %s", settings.db_path)


async def run() -> None:
    settings: Settings = Settings()
    cursor: Cursor = Cursor()

    logger.info("salieri v%s starting", __version__)
    logger.info("cwd: %s", Path.cwd())

    if not Path(".env").is_file():
        logger.warning(".env not found in %s — using defaults/env", Path.cwd())

    db_path = Path(settings.db_path)
    if not db_path.is_file():
        logger.error("database not found: %s", db_path)
        logger.error("run 'salieri --init' first to create the database")
        raise SystemExit(1)

    store: MessageStore = MessageStore(settings.db_path)
    observer: Observer = Observer(store, settings.max_stored_messages)

    satori: SatoriClient = SatoriClient(settings, store=store)

    bridge: BridgeClient = BridgeClient(settings)
    session_mgr: SessionManager = SessionManager(bridge)
    prompt_builder: PromptBuilder = PromptBuilder(
        settings.personality_file, settings.instruction_file
    )
    brain: Brain = Brain(
        bridge=bridge,
        prompt_builder=prompt_builder,
        session_manager=session_mgr,
        get_latest_snapshot=store.get_latest_snapshot,
        save_snapshot=store.save_snapshot,
        watchdog_interval=settings.sync_watchdog_interval,
    )
    executor: ActionExecutor = ActionExecutor(satori, CHANNEL_ID)

    base: str = settings.satori_base_url.replace("http://", "ws://")
    wss_url: str = f"{base.rstrip('/')}/v1/events"
    ws: SatoriWsClient = SatoriWsClient(
        wss_url=wss_url, token=settings.satori_token, observer=observer
    )

    logger.info("initializing MemoryBridge session...")
    await session_mgr.initialize()

    logger.info("warming up...")
    recent = await satori.fetch_recent(CHANNEL_ID, limit=settings.context_window_size)
    for msg in reversed(recent):
        await store.save(msg)
    cursor.load()
    if cursor.get() is None and recent:
        cursor.set_initial(recent[0].message_id)
    logger.info("warmup: %d messages, cursor=%s", len(recent), cursor.get())

    ws.start()
    brain.start_watchdog()
    logger.info("salieri ready — evoking every %.0fs (Ctrl+C to stop)", EVOKE_INTERVAL)

    stop: asyncio.Event = asyncio.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: stop.set())
    loop.add_signal_handler(signal.SIGTERM, lambda: stop.set())

    while not stop.is_set():
        if await _stopable_sleep(stop, EVOKE_INTERVAL):
            break

        messages: list[DomainMessage] = []
        try:
            messages = await store.get_messages_after(
                cursor.get(), settings.context_window_size
            )
        except Exception:
            logger.exception("failed to read context")
            continue

        # think() is long (60s+) -- must be interruptible
        think_task = asyncio.create_task(brain.think(messages))
        stop_task = asyncio.create_task(stop.wait())
        done, pending = await asyncio.wait(
            [think_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            think_task.cancel()
            break
        actions = think_task.result()

        if actions:
            non_silent = [a for a in actions if a.type != "silent"]
            if non_silent:
                try:
                    await executor.execute(actions)
                except Exception:
                    logger.exception("action execution failed")
            else:
                structured_info(logger, "evoke: LLM chose silent")
        else:
            structured_info(logger, "evoke: no actions returned")

        if messages:
            cursor.update(messages[-1].message_id)

        # Sync delay (interruptible)
        await asyncio.sleep(settings.sync_delay)
        if stop.is_set():
            break

        # Sync session (interruptible)
        sync_task = asyncio.create_task(brain.sync_session())
        stop_task = asyncio.create_task(stop.wait())
        done, pending = await asyncio.wait(
            [sync_task, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            sync_task.cancel()

    logger.info("shutting down...")
    await brain.stop_watchdog()
    await ws.stop()
    logger.info("salieri stopped")


def _print_help() -> None:
    print(f"Salieri v{__version__} — Autonomous evocation gateway for QQ group chat bot")
    print()
    print("Usage:")
    print("  salieri            Start the evocation gateway")
    print("  salieri --init     Initialize the database (creates tables)")
    print("  salieri --version  Print version and exit")
    print("  salieri --help     Show this help")
    print()
    print("First time setup:")
    print("  bash scripts/setup.sh")
    print()
    print("Build & test:")
    print("  bash scripts/build.sh --check     # lint + typecheck + test")
    print("  bash scripts/build.sh --build     # build .pyz")


def main() -> None:
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--init":
            configure_logging()
            asyncio.run(_init_db())
            return
        if arg == "--version" or arg == "-V":
            print(f"salieri {__version__}")
            return
        if arg == "--help" or arg == "-h":
            _print_help()
            return
        print(f"unknown option: {arg}", file=sys.stderr)
        print("use --help for usage", file=sys.stderr)
        sys.exit(1)

    configure_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
