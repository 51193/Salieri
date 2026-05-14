"""Tests for PromptBuilder."""

from __future__ import annotations

import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

from salieri.core.message import DomainMessage
from salieri.core.prompt import PromptBuilder
from salieri.exceptions import ConfigError


@pytest.fixture
def prompt_files() -> Generator[tuple[str, str], None, None]:
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".md", delete=False
    ) as pf, tempfile.NamedTemporaryFile(
        mode="w", suffix=".md", delete=False
    ) as inf:
        pf.write("# Personality\nI am a test bot.")
        pf.flush()
        inf.write("# Instructions\nOutput JSON.")
        inf.flush()
        p: str = pf.name
        i: str = inf.name

    yield p, i

    Path(p).unlink(missing_ok=True)
    Path(i).unlink(missing_ok=True)


class TestPromptBuilder:
    def test_missing_personality_raises(self) -> None:
        with pytest.raises(ConfigError):
            PromptBuilder("/nonexistent/personality.md", "/tmp/fake_i.md")

    def test_missing_instruction_raises(self, prompt_files: tuple[str, str]) -> None:
        p, _ = prompt_files
        with pytest.raises(ConfigError):
            PromptBuilder(p, "/nonexistent/instruction.md")

    def test_build_returns_system_and_user(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        builder = PromptBuilder(p, i)
        system, user = builder.build([])
        assert "I am a test bot" in system
        assert "Output JSON" in system
        assert user == "(自上次检查以来没有新消息)"

    def test_build_with_context(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        builder = PromptBuilder(p, i)

        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id="u1",
                user_display_name="Alice",
                content_raw="hello",
                content_text="hello",
                timestamp=1700000000000,
            ),
        ]

        system, user = builder.build(msgs)
        assert "Alice" in user
        assert "u1" in user
        assert "uid:u1" in user
        assert "hello" in user


class TestFormatTimestamp:
    def test_format(self) -> None:
        from salieri.core.prompt import _format_timestamp

        result = _format_timestamp(1700049000000)
        assert ":" in result
