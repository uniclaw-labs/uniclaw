"""Functional tests: Tesla Fleet API PKCE OAuth2 endpoints.

Tests exercise the full HTTP path through FastAPI:

    GET  /providers/tesla_fleet/auth/oauth/url
    POST /providers/tesla_fleet/auth/oauth/callback

These tests verify:
- Missing credentials -> 400
- Valid config -> URL and state returned
- Callback with no code -> 400
- Callback with state mismatch -> 400 (CSRF guard)
- Successful callback -> tokens returned and provider registered
- Token exchange error -> 502
"""

from __future__ import annotations

import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from tests.functional.conftest import AUTH_HEADER
from uniclaw.oauth import JWT_AUDIENCE, JWT_ISSUER

pytestmark = pytest.mark.functional


def _make_providers_write_header() -> dict:
    """Build a Bearer token with providers:write scope for setup endpoints."""
    payload = {
        "sub": "setup-test",
        "scopes": ["providers:write"],
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    token = jwt.encode(payload, os.environ["OAUTH_JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


PROVIDERS_WRITE_AUTH_HEADER = _make_providers_write_header()


# -- App state access ---------------------------------------------------------


def _app():
    import uniclaw.main as main_mod

    return main_mod.app


# -- Fixtures -----------------------------------------------------------------


@pytest.fixture
async def client(functional_app_client):
    """App client with no providers registered (Tesla starts unconfigured)."""
    async with functional_app_client({}, {}) as c:
        yield c


def _set_tesla_creds(client_id="test-cid", client_secret="test-csec"):
    """Set Tesla credentials directly on the settings object."""
    settings = _app().state.settings
    settings.tesla_client_id = client_id
    settings.tesla_client_secret = client_secret


def _clear_tesla_creds():
    """Remove all Tesla credentials from settings."""
    settings = _app().state.settings
    settings.tesla_client_id = ""
    settings.tesla_client_secret = ""
    settings.tesla_client_id_encrypted = ""
    settings.tesla_client_secret_encrypted = ""


def _seed_oauth_state(state: str, code_verifier: str = "v", *, expires_in: float = 600.0) -> None:
    """Seed the Tesla Fleet OAuth state dict for callback tests."""
    _app().state.tesla_fleet_oauth_states[state] = (code_verifier, time.time() + expires_in)


# -- GET /providers/tesla_fleet/auth/oauth/url --------------------------------


class TestTeslaFleetOAuthUrl:
    async def test_returns_400_when_client_id_missing(self, client):
        """No TESLA_CLIENT_ID configured -> 400."""
        _clear_tesla_creds()
        resp = await client.get(
            "/providers/tesla_fleet/auth/oauth/url",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 400

    async def test_returns_authorization_url_and_state(self, client):
        """Valid config -> returns authorization_url, redirect_uri, state."""
        _set_tesla_creds()
        mock_auth = MagicMock()
        mock_auth.get_authorization_url.return_value = (
            "https://auth.tesla.com/oauth2/v3/authorize?client_id=test-cid&state=abc",
            "abc",
            "code_verifier_xyz",
        )

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth):
            resp = await client.get(
                "/providers/tesla_fleet/auth/oauth/url",
                headers=AUTH_HEADER,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert "authorization_url" in data
        assert data["authorization_url"].startswith("https://auth.tesla.com")
        assert "state" in data
        assert data["redirect_uri"] == "http://localhost:8085/callback"

    async def test_stashes_state_in_app_state(self, client):
        """State and code_verifier must be stored on app.state for CSRF check."""
        _set_tesla_creds()
        mock_auth = MagicMock()
        mock_auth.get_authorization_url.return_value = (
            "https://auth.tesla.com/oauth2/v3/authorize",
            "state_value_xyz",
            "verifier_abc",
        )

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth):
            await client.get("/providers/tesla_fleet/auth/oauth/url", headers=AUTH_HEADER)

        states = _app().state.tesla_fleet_oauth_states
        assert "state_value_xyz" in states
        verifier, expiry = states["state_value_xyz"]
        assert verifier == "verifier_abc"
        assert expiry > time.time()


# -- POST /providers/tesla_fleet/auth/oauth/callback --------------------------


class TestTeslaFleetOAuthCallback:
    async def test_returns_400_when_callback_url_missing(self, client):
        resp = await client.post(
            "/providers/tesla_fleet/auth/oauth/callback",
            json={},
            headers=PROVIDERS_WRITE_AUTH_HEADER,
        )
        assert resp.status_code == 400

    async def test_returns_400_when_no_code_in_callback(self, client):
        resp = await client.post(
            "/providers/tesla_fleet/auth/oauth/callback",
            json={"callback_url": "http://localhost:8085/callback?state=abc"},
            headers=PROVIDERS_WRITE_AUTH_HEADER,
        )
        assert resp.status_code == 400

    async def test_returns_400_on_state_mismatch(self, client):
        """CSRF guard: state in callback must match an issued state."""
        _seed_oauth_state("expected_state")
        resp = await client.post(
            "/providers/tesla_fleet/auth/oauth/callback",
            json={"callback_url": "http://localhost:8085/callback?code=abc&state=wrong_state"},
            headers=PROVIDERS_WRITE_AUTH_HEADER,
        )
        assert resp.status_code == 400
        assert "state mismatch" in resp.json()["detail"].lower()

    async def test_returns_400_on_expired_state(self, client):
        """State entries past their expiry are rejected."""
        _seed_oauth_state("old_state", expires_in=-1.0)
        resp = await client.post(
            "/providers/tesla_fleet/auth/oauth/callback",
            json={"callback_url": "http://localhost:8085/callback?code=abc&state=old_state"},
            headers=PROVIDERS_WRITE_AUTH_HEADER,
        )
        assert resp.status_code == 400
        assert "expired" in resp.json()["detail"].lower()

    async def test_legacy_static_token_accepted(self, client):
        """M3 revision: callback allows legacy token because PKCE (state + code_verifier)
        already prevents CSRF and replayed auth-code attacks.  The setup script
        (tesla_fleet_auth.py) uses the static API token before Desktop OAuth creds
        are available, so requiring a providers:write JWT here would break local setup.
        The endpoint must proceed past auth and fail at business logic, not at 401/403."""
        _set_tesla_creds()
        _seed_oauth_state("s_legacy", "v_legacy")
        resp = await client.post(
            "/providers/tesla_fleet/auth/oauth/callback",
            json={"callback_url": "http://localhost:8085/callback?code=c&state=s_legacy"},
            headers=AUTH_HEADER,
        )
        assert resp.status_code not in (401, 403), (
            "Legacy token should be accepted — auth is provided by PKCE state/verifier"
        )

    async def test_returns_502_on_token_exchange_failure(self, client):
        """FleetAPIAuthenticator raises -> 502 with detail."""
        _set_tesla_creds()
        _seed_oauth_state("s1", "v1")

        mock_auth = MagicMock()
        mock_auth.exchange_code_for_token = AsyncMock(side_effect=Exception("Tesla API down"))

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth):
            resp = await client.post(
                "/providers/tesla_fleet/auth/oauth/callback",
                json={"callback_url": "http://localhost:8085/callback?code=code1&state=s1"},
                headers=PROVIDERS_WRITE_AUTH_HEADER,
            )

        assert resp.status_code == 502

    async def test_returns_tokens_on_success(self, client):
        """Valid callback -> status=authenticated + access_token + refresh_token."""
        _set_tesla_creds()
        _seed_oauth_state("good_state", "verifier")

        mock_auth = MagicMock()
        mock_auth.exchange_code_for_token = AsyncMock(
            return_value={
                "access_token": "acc_123",
                "refresh_token": "ref_456",
            }
        )
        mock_provider = MagicMock()
        mock_provider.authenticate = AsyncMock(return_value=True)

        with (
            patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth),
            patch("providers.tesla.adapter.TeslaProvider", return_value=mock_provider),
        ):
            resp = await client.post(
                "/providers/tesla_fleet/auth/oauth/callback",
                json={
                    "callback_url": "http://localhost:8085/callback?code=auth_code&state=good_state"
                },
                headers=PROVIDERS_WRITE_AUTH_HEADER,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "authenticated"
        assert data["access_token"] == "acc_123"
        assert data["refresh_token"] == "ref_456"
        assert data["provider_id"] == "tesla_fleet"

    async def test_clears_csrf_state_after_success(self, client):
        """State entry must be popped after a successful exchange (single-use)."""
        _set_tesla_creds()
        _seed_oauth_state("clear_me", "v")

        mock_auth = MagicMock()
        mock_auth.exchange_code_for_token = AsyncMock(
            return_value={
                "access_token": "a",
                "refresh_token": "r",
            }
        )
        mock_provider = MagicMock()
        mock_provider.authenticate = AsyncMock(return_value=True)

        with (
            patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth),
            patch("providers.tesla.adapter.TeslaProvider", return_value=mock_provider),
        ):
            await client.post(
                "/providers/tesla_fleet/auth/oauth/callback",
                json={"callback_url": "http://localhost:8085/callback?code=c&state=clear_me"},
                headers=PROVIDERS_WRITE_AUTH_HEADER,
            )

        assert "clear_me" not in _app().state.tesla_fleet_oauth_states
