"""Tests for MessageStore SQLite persistence."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

from salieri.core.message import DomainMessage
from salieri.store.message_store import MessageStore


@pytest.fixture
def db_path() -> Generator[str, None, None]:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    yield path
    Path(path).unlink(missing_ok=True)


@pytest.fixture
async def store(db_path: str) -> MessageStore:
    s = MessageStore(db_path)
    await s.initialize()
    return s


def make_msg(
    message_id: str = "msg-1",
    channel_id: str = "ch-1",
    user_id: str = "u-1",
    content_raw: str = "hello",
    content_text: str = "hello",
    timestamp: int = 1000000,
    user_display_name: str = "TestUser",
) -> DomainMessage:
    return DomainMessage(
        message_id=message_id,
        channel_id=channel_id,
        guild_id="g-1",
        user_id=user_id,
        user_display_name=user_display_name,
        content_raw=content_raw,
        content_text=content_text,
        elements=[],
        timestamp=timestamp,
    )


class TestMessageStoreSave:
    async def test_save_and_retrieve(self, store: MessageStore) -> None:
        msg = make_msg()
        await store.save(msg)

        recent = await store.get_recent(10)
        assert len(recent) == 1
        assert recent[0].message_id == "msg-1"
        assert recent[0].content_text == "hello"

    async def test_duplicate_silently_ignored(self, store: MessageStore) -> None:
        await store.save(make_msg("dup"))
        await store.save(make_msg("dup"))

        recent = await store.get_recent(10)
        assert len(recent) == 1

    async def test_multiple_messages_ordered(self, store: MessageStore) -> None:
        await store.save(make_msg("a", timestamp=1, content_text="first"))
        await store.save(make_msg("b", timestamp=2, content_text="second"))
        await store.save(make_msg("c", timestamp=3, content_text="third"))

        recent = await store.get_recent(10)
        assert len(recent) == 3
        assert recent[0].content_text == "first"
        assert recent[1].content_text == "second"
        assert recent[2].content_text == "third"

    async def test_limit(self, store: MessageStore) -> None:
        for i in range(10):
            await store.save(make_msg(f"msg-{i}", timestamp=i))

        recent = await store.get_recent(5)
        assert len(recent) == 5
        assert recent[0].message_id == "msg-0"
        assert recent[4].message_id == "msg-4"


class TestPrune:
    async def test_prune_removes_oldest(self, store: MessageStore) -> None:
        for i in range(10):
            await store.save(make_msg(f"msg-{i}", timestamp=i))

        removed = await store.prune(5)
        assert removed == 5

        recent = await store.get_recent(10)
        assert len(recent) == 5
        ids = [m.message_id for m in recent]
        assert ids == ["msg-5", "msg-6", "msg-7", "msg-8", "msg-9"]

    async def test_prune_noop_when_under_limit(self, store: MessageStore) -> None:
        await store.save(make_msg("a"))
        removed = await store.prune(10)
        assert removed == 0


class TestSessionSnapshots:
    async def test_save_and_get_snapshot(self, store: MessageStore) -> None:
        await store.save_snapshot(
            '[{"role":"user","content":"hello"},{"role":"assistant","content":"hi"}]',
            "abc123",
        )
        snapshot = await store.get_latest_snapshot()
        assert snapshot is not None
        assert len(snapshot) == 2
        assert snapshot[0] == {"role": "user", "content": "hello"}
        assert snapshot[1] == {"role": "assistant", "content": "hi"}

    async def test_duplicate_sha_ignored(self, store: MessageStore) -> None:
        saved = await store.save_snapshot(
            '[{"role":"user","content":"x"}]', "dup_sha"
        )
        assert saved is True
        saved = await store.save_snapshot(
            '[{"role":"user","content":"x"}]', "dup_sha"
        )
        assert saved is False

    async def test_empty_snapshot(self, store: MessageStore) -> None:
        snapshot = await store.get_latest_snapshot()
        assert snapshot is None

    async def test_get_messages_after_cursor(self, store: MessageStore) -> None:
        await store.save(make_msg("a", content_text="first", timestamp=1))
        await store.save(make_msg("b", content_text="second", timestamp=2))
        await store.save(make_msg("c", content_text="third", timestamp=3))

        after = await store.get_messages_after("a", 10)
        assert len(after) == 2
        assert after[0].content_text == "second"
        assert after[1].content_text == "third"

    async def test_get_messages_after_none_cursor(self, store: MessageStore) -> None:
        await store.save(make_msg("a", timestamp=1))
        after = await store.get_messages_after(None, 10)
        assert len(after) == 1
