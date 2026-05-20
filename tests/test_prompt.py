"""Tests for PromptBuilder."""

from __future__ import annotations

import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

from salieri.core.elements import At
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


class TestBotMessagePrefix:
    def test_bot_messages_prefixed_with_marker(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        bot_uid = "bot123"
        builder = PromptBuilder(p, i, bot_user_id=bot_uid)

        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id=bot_uid,
                user_display_name="Salieri",
                content_raw="hi",
                content_text="hi",
                timestamp=1700000000000,
            ),
            DomainMessage(
                message_id="m2",
                channel_id="c1",
                guild_id=None,
                user_id="user1",
                user_display_name="Alice",
                content_raw="hello",
                content_text="hello",
                timestamp=1700000000001,
            ),
        ]

        _system, user = builder.build(msgs)
        lines = user.split("\n")
        assert lines[0].startswith(">> "), f"bot msg should start with >>, got: {lines[0]}"
        assert not lines[1].startswith(">> "), f"user msg should NOT start with >>, got: {lines[1]}"

    def test_no_prefix_when_bot_user_id_empty(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        builder = PromptBuilder(p, i)

        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id="someuser",
                user_display_name="Test",
                content_raw="x",
                content_text="x",
                timestamp=1700000000000,
            ),
        ]

        _system, user = builder.build(msgs)
        assert not user.startswith(">> ")


class TestMentionPrefix:
    def test_at_me_gets_mention_marker(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        bot_uid = "bot123"
        builder = PromptBuilder(p, i, bot_user_id=bot_uid)

        at_bot = At(id=bot_uid, name="Bot")
        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id="user1",
                user_display_name="Alice",
                content_raw="<at id='bot123'/> hello",
                content_text="hello",
                timestamp=1700000000000,
                elements=[at_bot],
            ),
        ]

        _system, user = builder.build(msgs)
        assert user.startswith("[@] "), f"should start with [@], got: {user[:60]}"

    def test_at_all_gets_mention_marker(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        bot_uid = "bot123"
        builder = PromptBuilder(p, i, bot_user_id=bot_uid)

        at_all = At(type="all")
        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id="user1",
                user_display_name="Alice",
                content_raw="<at type='all'/> hello",
                content_text="hello",
                timestamp=1700000000000,
                elements=[at_all],
            ),
        ]

        _system, user = builder.build(msgs)
        assert user.startswith("[@] "), f"should start with [@], got: {user[:60]}"

    def test_no_marker_when_not_mentioned(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        bot_uid = "bot123"
        builder = PromptBuilder(p, i, bot_user_id=bot_uid)

        at_other = At(id="other_user")
        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id="user1",
                user_display_name="Alice",
                content_raw="<at id='other_user'/> hello",
                content_text="hello",
                timestamp=1700000000000,
                elements=[at_other],
            ),
        ]

        _system, user = builder.build(msgs)
        assert not user.startswith("[@] "), f"should not have [@], got: {user[:60]}"

    def test_no_at_marker_on_own_message(self, prompt_files: tuple[str, str]) -> None:
        p, i = prompt_files
        bot_uid = "bot123"
        builder = PromptBuilder(p, i, bot_user_id=bot_uid)

        at_bot = At(id=bot_uid)
        msgs = [
            DomainMessage(
                message_id="m1",
                channel_id="c1",
                guild_id=None,
                user_id=bot_uid,
                user_display_name="Salieri",
                content_raw="reply",
                content_text="reply",
                timestamp=1700000000000,
                elements=[at_bot],
            ),
        ]

        _system, user = builder.build(msgs)
        assert user.startswith(">> "), f"bot own msg should only have >>, got: {user[:60]}"
        assert "[@]" not in user, "bot own msg should not have [@]"
