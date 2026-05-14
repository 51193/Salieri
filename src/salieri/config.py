"""Configuration via pydantic-settings, loaded from .env and environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Satori ──
    satori_base_url: str = "http://localhost:5600"
    satori_token: str = ""
    satori_platform: str = "qq"
    satori_bot_user_id: str = ""

    # ── MemoryBridge ──
    memory_bridge_url: str = "http://localhost:8000"
    memory_bridge_token: str = ""

    # ── Identity ──
    agent_id: str = "salieri-bot"
    agent_session_id: str = "default"

    # ── Evocation (seconds) ──
    evocation_long_min: int = 1800
    evocation_long_max: int = 7200
    evocation_window_min: int = 300
    evocation_window_max: int = 900
    evocation_short_min: int = 30
    evocation_short_max: int = 180

    # ── Context ──
    context_window_size: int = 50
    context_window_min: int = 10
    max_stored_messages: int = 500
    sync_watchdog_interval: int = 300
    sync_delay: int = 3

    # ── Prompts ──
    personality_file: str = "prompts/personality.md"
    instruction_file: str = "prompts/instruction.md"

    # ── LLM ──
    llm_model: str = "deepseek-chat"

    # ── Database ──
    db_path: str = "data/salieri.db"
