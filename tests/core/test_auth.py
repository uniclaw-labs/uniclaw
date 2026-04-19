"""Tests for the AuthManager."""

from unittest.mock import AsyncMock

import pytest

from providers.kia.auth import AuthManager
from uniclaw.errors import AuthError


@pytest.fixture
def auth_mgr(mock_kia_client):
    mgr = AuthManager(
        username="test@example.com",
        password="testpass",
        vehicle_id="TEST123",
        token_path="/tmp/test_kia_session.json",
    )
    mgr.client = mock_kia_client
    return mgr


pytestmark = pytest.mark.asyncio


async def test_resume_saved_session(auth_mgr, mock_kia_client):
    """Should reuse saved session without OTP."""
    mock_kia_client.session_id = "saved-sid"
    await auth_mgr.ensure_authenticated()
    assert auth_mgr.authenticated is True
    mock_kia_client.login_with_password.assert_not_called()


async def test_refresh_token_fallback(auth_mgr, mock_kia_client):
    """When saved session fails, should try refresh token before OTP."""
    mock_kia_client.session_id = "expired-sid"
    mock_kia_client.get_vehicles = AsyncMock(
        side_effect=[AuthError("session expired"), mock_kia_client.vehicles]
    )
    mock_kia_client.refresh_with_token = AsyncMock(return_value=True)

    await auth_mgr.ensure_authenticated()
    assert auth_mgr.authenticated is True
    mock_kia_client.refresh_with_token.assert_called_once()
    mock_kia_client.login_with_password.assert_not_called()


async def test_refresh_session(auth_mgr, mock_kia_client):
    """refresh_session should use refresh token."""
    auth_mgr._authenticated = True
    mock_kia_client.refresh_with_token = AsyncMock(return_value=True)

    result = await auth_mgr.refresh_session()
    assert result is True
    assert auth_mgr.authenticated is True
    # Session persistence is skipped when no encryption key is configured.
    mock_kia_client.save_session.assert_not_called()


async def test_refresh_session_failure(auth_mgr, mock_kia_client):
    """When refresh fails, should mark unauthenticated."""
    auth_mgr._authenticated = True
    mock_kia_client.refresh_with_token = AsyncMock(return_value=False)

    result = await auth_mgr.refresh_session()
    assert result is False
    assert auth_mgr.authenticated is False


async def test_submit_otp(auth_mgr):
    """OTP submission should set the code and signal the event."""
    auth_mgr._otp_pending = True
    auth_mgr.submit_otp("123456")
    assert auth_mgr._otp_code == "123456"
    assert auth_mgr._otp_event.is_set()


async def test_submit_otp_brute_force(auth_mgr):
    """OTP should be rejected after max attempts."""
    auth_mgr._otp_pending = True
    auth_mgr._otp_attempts = 0
    for i in range(5):
        auth_mgr.submit_otp(f"00000{i}")
    with pytest.raises(AuthError, match="Too many OTP attempts"):
        auth_mgr.submit_otp("000006")


async def test_invalidate(auth_mgr, mock_kia_client):
    """Invalidate should clear authentication state."""
    auth_mgr._authenticated = True
    mock_kia_client.session_id = "some-sid"

    auth_mgr.invalidate()
    assert auth_mgr.authenticated is False
    assert mock_kia_client.session_id is None


async def test_get_status(auth_mgr, mock_kia_client):
    """Status should reflect current state."""
    auth_mgr._authenticated = True
    status = auth_mgr.get_status()
    assert status["authenticated"] is True
    assert status["vehicle_id"] == "TEST123"
    assert status["has_refresh_token"] is True
    assert status["otp_pending"] is False
