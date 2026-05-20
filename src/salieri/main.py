"""Application entry point.

Wires the full pipeline:
  WS receiver -> Observer -> DB
  AlarmNotifier + MentionNotifier -> CombinedNotifier -> Scheduler
  Scheduler -> Brain -> MemoryBridge -> BotAction -> Satori send

The Scheduler runs a state machine: IDLE (wait for notification)
-> THINKING (consult LLM) -> WAITING (next_glance interval) -> ...

Usage:
  salieri            Start the evocation gateway
  salieri --init     Initialize project (DB + template files + register token)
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
from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.ws_client import SatoriWsClient
from salieri.config import Settings
from salieri.core.actions import ActionExecutor
from salieri.core.brain import Brain
from salieri.core.cursor import Cursor
from salieri.core.notifier import (
    AlarmNotifier,
    ColdStartNotifier,
    CombinedNotifier,
    MentionNotifier,
)
from salieri.core.observer import Observer
from salieri.core.prompt import PromptBuilder
from salieri.core.scheduler import Scheduler
from salieri.logging import configure_logging
from salieri.store.message_store import MessageStore

logger: logging.Logger = logging.getLogger("salieri")

_CHANNEL_ID: str = "861839927"


async def _init() -> None:
    settings = Settings()
    logger.info("cwd: %s", Path.cwd())

    await _init_db(settings)
    _init_template_files(settings)
    _print_init_summary()

    logger.info("waiting for user to review files and press Enter...")
    try:
        input("填写完成后按 Enter 继续，Ctrl+C 退出: ")
    except (EOFError, KeyboardInterrupt):
        print("\n已取消。填写好文件后再次运行 salieri --init 继续。")
        return

    settings = Settings()

    if settings.memory_bridge_token:
        logger.info("token already set, skipping registration")
        return

    if not settings.memory_bridge_admin_token:
        logger.warning(
            "MEMORY_BRIDGE_ADMIN_TOKEN 未设置，跳过注册。"
            "请在 .env 中填入后再次运行 salieri --init"
        )
        return

    memory_prompt: str | None = None
    memory_file = Path(settings.memory_prompt_file)
    if memory_file.is_file():
        memory_prompt = memory_file.read_text(encoding="utf-8").strip()
        logger.info("加载记忆指令: %s (%d chars)", memory_file, len(memory_prompt))

    try:
        token = await BridgeClient.register_token(
            settings, memory_prompt=memory_prompt,
        )
    except Exception as e:
        logger.error("token registration failed: %s", e)
        raise

    _update_env_token(token)
    logger.info("token saved to .env")


async def _init_db(settings: Settings) -> None:
    store = MessageStore(settings.db_path)
    await store.initialize()
    logger.info("database initialized: %s", settings.db_path)


def _init_template_files(settings: Settings) -> None:
    _ensure_env_file()
    _ensure_prompt("prompts/personality.md", "prompts/personality.example.md")
    _ensure_prompt("prompts/instruction.md", "prompts/instruction.example.md")
    _ensure_memory_prompt(settings.memory_prompt_file)


def _ensure_env_file() -> None:
    env_path = Path(".env")
    if env_path.is_file():
        logger.info(".env already exists, skipping")
        return
    content = """\
# ── Satori ──
SATORI_BASE_URL=http://localhost:5600
SATORI_TOKEN=
SATORI_PLATFORM=qq
SATORI_BOT_USER_ID=

# ── MemoryBridge ──
MEMORY_BRIDGE_URL=http://localhost:8000
MEMORY_BRIDGE_ADMIN_TOKEN=
MEMORY_BRIDGE_TOKEN=

# ── LLM ──
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=

# ── DeepSeek thinking mode ──
LLM_THINKING=false
LLM_REASONING_EFFORT=

# ── Embedding ──
EMBED_BASE_URL=
EMBED_API_KEY=
EMBED_DIMS=1024
EMBED_PROVIDER=openai
EMBED_MODEL=

# ── Memory/Session ──
SESSION_WINDOW_SIZE=10
MEMORY_LIMIT=5

# ── Alarm (seconds, idle/wake interval when bot is done) ──
ALARM_MIN_INTERVAL=1800
ALARM_MAX_INTERVAL=10800

# ── Next glance tiers (seconds) ──
NEXT_GLANCE_FAST_MIN=5
NEXT_GLANCE_FAST_MAX=10
NEXT_GLANCE_MIDDLE_MIN=30
NEXT_GLANCE_MIDDLE_MAX=60
NEXT_GLANCE_LONG_MIN=60
NEXT_GLANCE_LONG_MAX=120

# ── Context ──
CONTEXT_WINDOW_SIZE=10
MAX_STORED_MESSAGES=500

# ── Prompts ──
PERSONALITY_FILE=prompts/personality.md
INSTRUCTION_FILE=prompts/instruction.md
MEMORY_PROMPT_FILE=prompts/memory.md

# ── Database ──
DB_PATH=data/salieri.db
"""
    env_path.write_text(content, encoding="utf-8")
    logger.info(".env created from template")


def _ensure_prompt(target: str, source: str) -> None:
    target_path = Path(target)
    if target_path.is_file():
        logger.info("%s already exists, skipping", target)
        return
    source_path = Path(source)
    if source_path.is_file():
        target_path.write_text(source_path.read_text(encoding="utf-8"))
        logger.info("%s created from %s", target, source)
    else:
        logger.warning("%s not found, cannot create %s", source, target)


def _ensure_memory_prompt(memory_file: str) -> None:
    memory_path = Path(memory_file)
    if memory_path.is_file():
        logger.info("%s already exists, skipping", memory_path)
        return
    content = """\
你是记忆提取助手。从以下群聊对话中提取值得长期记住的信息：

提取规则：
1. 用户明确表达的偏好、习惯、个人信息
2. 对话中达成的共识或重要结论
3. 用户之间的关系信息（如"A是B的同事"）
4. 群聊中反复出现的梗、特定用语、内部笑话
5. 忽略闲聊、问候等无长期价值的内容
6. 每条记忆用简洁的一句话表达
"""
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    memory_path.write_text(content, encoding="utf-8")
    logger.info("%s created with default memory instruction", memory_path)


def _print_init_summary() -> None:
    print()
    print("请检查并填写以下文件中的配置项：")
    print()
    print("  .env")
    print("    - SATORI_TOKEN, SATORI_BOT_USER_ID")
    print("    - MEMORY_BRIDGE_ADMIN_TOKEN")
    print("    - LLM_BASE_URL, LLM_API_KEY, LLM_MODEL")
    print("    - EMBED_BASE_URL, EMBED_API_KEY, EMBED_MODEL")
    print()
    print("  prompts/personality.md      Bot 性格描述")
    print("  prompts/instruction.md      Bot 行为指令")
    print("  prompts/memory.md           记忆提取指令")
    print()


def _build_glance_tiers(settings: Settings) -> dict[str, tuple[float, float]]:
    return {
        "fast": (
            float(settings.next_glance_fast_min),
            float(settings.next_glance_fast_max),
        ),
        "middle": (
            float(settings.next_glance_middle_min),
            float(settings.next_glance_middle_max),
        ),
        "long": (
            float(settings.next_glance_long_min),
            float(settings.next_glance_long_max),
        ),
    }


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
    mention_notifier: MentionNotifier = MentionNotifier()
    cold_start_notifier: ColdStartNotifier = ColdStartNotifier(
        settings.context_window_size
    )

    observer: Observer = Observer(
        store,
        settings.max_stored_messages,
        on_receive=cold_start_notifier.on_message,
        on_mention=mention_notifier.notify,
        bot_user_id=settings.satori_bot_user_id,
    )

    satori: SatoriClient = SatoriClient(settings, store=store)

    bridge: BridgeClient = BridgeClient(settings)
    prompt_builder: PromptBuilder = PromptBuilder(
        settings.personality_file,
        settings.instruction_file,
        bot_user_id=settings.satori_bot_user_id,
    )
    brain: Brain = Brain(
        bridge=bridge,
        prompt_builder=prompt_builder,
    )
    executor: ActionExecutor = ActionExecutor(satori, _CHANNEL_ID)

    # ── Notifiers + Scheduler ──
    alarm_notifier: AlarmNotifier = AlarmNotifier(
        float(settings.alarm_min_interval),
        float(settings.alarm_max_interval),
    )
    combined_notifier: CombinedNotifier = CombinedNotifier(
        alarm_notifier, mention_notifier, cold_start_notifier
    )
    glance_tiers = _build_glance_tiers(settings)
    scheduler: Scheduler = Scheduler(
        brain=brain,
        store=store,
        cursor=cursor,
        executor=executor,
        notifier=combined_notifier,
        mention_notifier=mention_notifier,
        context_window_size=settings.context_window_size,
        glance_tiers=glance_tiers,
    )

    # ── WebSocket ──
    base: str = settings.satori_base_url.replace("http://", "ws://")
    wss_url: str = f"{base.rstrip('/')}/v1/events"
    ws: SatoriWsClient = SatoriWsClient(
        wss_url=wss_url, token=settings.satori_token, observer=observer
    )

    # ── Startup ──
    logger.info("warming up...")
    cursor.load()
    cursor_ts = cursor.get()
    recent = await satori.fetch_recent(_CHANNEL_ID, limit=settings.context_window_size)
    cold_messages = 0
    for msg in reversed(recent):
        await store.save(msg)
        # Count messages toward cold-start only on *first* run.
        # On restart, warmup messages are behind us — counting them would
        # fire cold-start but leave get_messages_after() with an empty
        # result set (cursor already past them).
        if cursor_ts is None:
            cold_start_notifier.on_message()
            cold_messages += 1
    if recent:
        if cursor_ts is None:
            # First run: keep cursor at None so get_recent() is used for
            # the initial consultation (includes warmup messages).
            pass
        else:
            # Restart: advance cursor past warmup to skip old DB messages
            # that would otherwise pollute get_messages_after().
            cursor.update(recent[0].timestamp)
    logger.info(
        "warmup: %d messages, cursor=%s, cold=%d",
        len(recent), cursor.get(), cold_messages,
    )

    ws.start()
    logger.info(
        "salieri ready — idle alarm %.0f–%.0fs, cold-start %d msgs (Ctrl+C to stop)",
        float(settings.alarm_min_interval),
        float(settings.alarm_max_interval),
        settings.context_window_size,
    )

    stop: asyncio.Event = asyncio.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: stop.set())
    loop.add_signal_handler(signal.SIGTERM, lambda: stop.set())

    await scheduler.run(stop)

    logger.info("shutting down...")
    await ws.stop()
    logger.info("salieri stopped")


def _update_env_token(token: str) -> None:
    """Write MEMORY_BRIDGE_TOKEN to the .env file."""
    import os

    env_path = Path(".env")
    if not env_path.is_file():
        raise SystemExit(1)

    lines: list[str] = env_path.read_text().splitlines(keepends=True)
    updated: bool = False
    for i, line in enumerate(lines):
        if line.startswith("MEMORY_BRIDGE_TOKEN="):
            lines[i] = f"MEMORY_BRIDGE_TOKEN={token}\n"
            updated = True
            break

    if not updated:
        lines.append(f"MEMORY_BRIDGE_TOKEN={token}\n")

    tmp_path = env_path.with_suffix(".env.tmp")
    tmp_path.write_text("".join(lines))
    os.replace(tmp_path, env_path)


def _print_help() -> None:
    print(f"Salieri v{__version__} — Autonomous evocation gateway for QQ group chat bot")
    print()
    print("Usage:")
    print("  salieri            Start the evocation gateway")
    print("  salieri --init     Initialize project (DB + template files + register token)")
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
            asyncio.run(_init())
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
