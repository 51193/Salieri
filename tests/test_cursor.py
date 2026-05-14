"""Tests for Cursor."""

from __future__ import annotations

from pathlib import Path

from salieri.core.cursor import Cursor


class TestCursor:
    def test_null_cursor_path_does_not_exist(self, tmp_path: Path) -> None:
        c = Cursor(path=str(tmp_path / ".cursor"))
        assert c.load() is None
        assert c.get() is None

    def test_set_initial_writes_cursor(self, tmp_path: Path) -> None:
        c = Cursor(path=str(tmp_path / ".cursor"))
        c.set_initial(12345)
        assert c.get() == 12345
        assert Path(tmp_path / ".cursor").exists()

    def test_set_initial_noop_when_cursor_exists(self, tmp_path: Path) -> None:
        c = Cursor(path=str(tmp_path / ".cursor"))
        c.set_initial(111)
        c.set_initial(222)
        assert c.get() == 111

    def test_update_overwrites_cursor(self, tmp_path: Path) -> None:
        c = Cursor(path=str(tmp_path / ".cursor"))
        c.set_initial(100)
        c.update(200)
        assert c.get() == 200

    def test_load_reads_existing_cursor(self, tmp_path: Path) -> None:
        path = tmp_path / ".cursor"
        path.write_text("98765")
        c = Cursor(path=str(path))
        result = c.load()
        assert result == 98765
        assert c.get() == 98765

    def test_stale_non_integer_cursor_resets(self, tmp_path: Path) -> None:
        path = tmp_path / ".cursor"
        path.write_text("not-an-int-uuid-abc-123")
        c = Cursor(path=str(path))
        result = c.load()
        assert result is None
        assert c.get() is None

    def test_empty_file_resets(self, tmp_path: Path) -> None:
        path = tmp_path / ".cursor"
        path.write_text("")
        c = Cursor(path=str(path))
        result = c.load()
        assert result is None
