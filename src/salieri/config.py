"""Configuration via pydantic-settings, loaded from .env and environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["Settings"]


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

    # ── Alarm (seconds, idle/wake) ──
    alarm_min_interval: int = 1800
    alarm_max_interval: int = 10800

    # ── Next glance tiers (seconds) ──
    next_glance_fast_min: int = 5
    next_glance_fast_max: int = 10
    next_glance_middle_min: int = 30
    next_glance_middle_max: int = 60
    next_glance_long_min: int = 60
    next_glance_long_max: int = 120

    # ── Context ──
    context_window_size: int = 50
    max_stored_messages: int = 500
    sync_watchdog_interval: int = 300

    # ── Prompts ──
    personality_file: str = "prompts/personality.md"
    instruction_file: str = "prompts/instruction.md"

    # ── LLM ──
    llm_model: str = "deepseek-chat"

    # ── Database ──
    db_path: str = "data/salieri.db"
