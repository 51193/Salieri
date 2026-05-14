"""Tests for SessionManager."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from salieri.adapters.bridge.session import SessionManager
from salieri.exceptions import BridgeAPIError, SessionExpiredError


class TestSessionManager:
    @pytest.fixture
    def mock_client(self) -> AsyncMock:
        client = AsyncMock()
        client.agent_id = "test-agent"
        client.session_id = "test-session"
        client.create_session = AsyncMock()
        return client

    @pytest.fixture
    def mock_get_snapshot(self) -> AsyncMock:
        return AsyncMock(return_value=None)

    @pytest.fixture
    def mock_save_snapshot(self) -> AsyncMock:
        return AsyncMock(return_value=True)

    async def test_initialize_creates_session(self, mock_client: AsyncMock) -> None:
        mgr = SessionManager(mock_client)
        await mgr.initialize()
        mock_client.create_session.assert_awaited_once()
        assert mgr.is_active is True

    async def test_handle_consult_error_session_expired_reconstructs(
        self,
        mock_client: AsyncMock,
        mock_get_snapshot: AsyncMock,
        mock_save_snapshot: AsyncMock,
    ) -> None:
        mgr = SessionManager(mock_client)
        await mgr.initialize()
        mock_client.create_session.reset_mock()

        error = SessionExpiredError("session not found")
        await mgr.handle_consult_error(
            error, mock_get_snapshot, mock_save_snapshot
        )

        assert mgr.is_active is True
        mock_client.create_session.assert_awaited_once()

    async def test_handle_consult_error_non_expiry_re_raises(
        self,
        mock_client: AsyncMock,
        mock_get_snapshot: AsyncMock,
        mock_save_snapshot: AsyncMock,
    ) -> None:
        mgr = SessionManager(mock_client)
        error = BridgeAPIError("other error")

        with pytest.raises(BridgeAPIError):
            await mgr.handle_consult_error(
                error, mock_get_snapshot, mock_save_snapshot
            )

    async def test_mark_expired_sets_inactive(
        self,
        mock_client: AsyncMock,
    ) -> None:
        mgr = SessionManager(mock_client)
        await mgr.initialize()
        assert mgr.is_active is True

        await mgr.mark_expired()
        assert mgr.is_active is False
