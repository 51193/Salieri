"""Application entry point.

Wires the full pipeline:
  WS receiver -> DB -> Cursor ->
  AlarmClock -> Scheduler -> Brain -> MemoryBridge -> BotAction -> Satori send

The AlarmClock produces ticks at configurable random intervals.
The Scheduler decides what to do on each tick (currently: always consult).
All blocking operations (think, sync) are interruptible via Ctrl+C.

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
from salieri.core.alarm import AlarmClock
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.observer import Observer
from salieri.core.prompt import PromptBuilder
from salieri.core.scheduler import Scheduler
from salieri.logging import configure_logging
from salieri.store.message_store import MessageStore

logger: logging.Logger = logging.getLogger("salieri")

# Target QQ group channel (hardcoded; future: IChannelSelector strategy)
_CHANNEL_ID: str = "861839927"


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
    executor: ActionExecutor = ActionExecutor(satori, _CHANNEL_ID)

    # ── Alarm + Scheduler ──
    alarm: AlarmClock = AlarmClock(
        float(settings.alarm_min_interval),
        float(settings.alarm_max_interval),
    )
    scheduler: Scheduler = Scheduler(
        brain=brain,
        store=store,
        cursor=cursor,
        executor=executor,
        context_window_size=settings.context_window_size,
    )

    # ── WebSocket ──
    base: str = settings.satori_base_url.replace("http://", "ws://")
    wss_url: str = f"{base.rstrip('/')}/v1/events"
    ws: SatoriWsClient = SatoriWsClient(
        wss_url=wss_url, token=settings.satori_token, observer=observer
    )

    # ── Startup ──
    logger.info("initializing MemoryBridge session...")
    await session_mgr.initialize()

    logger.info("warming up...")
    recent = await satori.fetch_recent(_CHANNEL_ID, limit=settings.context_window_size)
    for msg in reversed(recent):
        await store.save(msg)
    cursor.load()
    if cursor.get() is None and recent:
        cursor.set_initial(recent[0].timestamp)
    logger.info("warmup: %d messages, cursor=%s", len(recent), cursor.get())

    ws.start()
    brain.start_watchdog()
    logger.info(
        "salieri ready — alarm every %.0f–%.0fs (Ctrl+C to stop)",
        float(settings.alarm_min_interval),
        float(settings.alarm_max_interval),
    )

    stop: asyncio.Event = asyncio.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: stop.set())
    loop.add_signal_handler(signal.SIGTERM, lambda: stop.set())

    while not stop.is_set():
        if await alarm.wait_tick(stop):
            break
        await scheduler.tick(stop)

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
