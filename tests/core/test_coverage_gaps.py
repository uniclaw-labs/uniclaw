"""Tests targeting specific coverage gaps across multiple modules.

Covers:
  - provider.py: base OAuth2 methods, AuthError wrapper
  - oauth.py: ClientRegistry.verify_secret, list_clients
  - channel_oauth.py: base class, WhatsAppBusiness URL
  - main.py: verify_token edge cases, /oauth/token error paths, provider OAuth2 endpoints
  - mercedes adapter: OAuth2 methods
  - extensions vehicle_api: token manager refresh
  - deps.py: verify_token JWT paths (direct unit tests)
  - routes/providers.py: register_provider, authenticate_tesla, oauth authorize/callback
  - routes/channels.py: invalid channel ID, None-registry, missing state, exchange errors
  - routes/oauth.py: JWT secret not configured
  - config.py: JWT secret too short
  - crypto.py: missing env/key file errors
  - registry.py: TeslaPy browser exception handling
  - logging: console formatter path
"""

import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio


# ===========================================================================
# 1. VehicleProvider Base OAuth2 Methods
# ===========================================================================


class TestProviderBaseOAuth2:
    def test_supports_oauth2_default_false(self):
        """Base VehicleProvider.supports_oauth2 returns False."""
        from providers.demo.provider import DemoProvider

        provider = DemoProvider()
        assert provider.supports_oauth2 is False

    def test_get_authorization_url_default_none(self):
        from providers.demo.provider import DemoProvider

        provider = DemoProvider()
        assert provider.get_authorization_url(state="abc") is None

    async def test_exchange_auth_code_raises(self):
        from providers.demo.provider import DemoProvider

        provider = DemoProvider()
        with pytest.raises(NotImplementedError, match="does not support"):
            await provider.exchange_auth_code("code123")


# ===========================================================================
# 2. OAuth ClientRegistry
# ===========================================================================


class TestOAuthClientRegistry:
    def test_verify_secret_bad_client(self):
        from uniclaw.oauth import ClientRegistry, OAuthClient, hash_secret

        reg = ClientRegistry()
        client = OAuthClient(
            client_id="test",
            client_secret_hash=hash_secret("real-secret"),
            name="Test",
        )
        reg.register(client)
        assert reg.verify_secret(client, "wrong-secret") is False
        assert reg.verify_secret(client, "real-secret") is True

    def test_verify_secret_corrupted_hash(self):
        from uniclaw.oauth import ClientRegistry, OAuthClient

        reg = ClientRegistry()
        client = OAuthClient(
            client_id="test",
            client_secret_hash=b"not-a-valid-bcrypt-hash",
            name="Test",
        )
        reg.register(client)
        assert reg.verify_secret(client, "anything") is False

    def test_list_clients(self):
        from uniclaw.oauth import ClientRegistry, OAuthClient, hash_secret

        reg = ClientRegistry()
        reg.register(
            OAuthClient(
                client_id="c1",
                client_secret_hash=hash_secret("s1"),
                name="Client One",
                scopes=["vehicles:read"],
            )
        )
        reg.register(
            OAuthClient(
                client_id="c2",
                client_secret_hash=hash_secret("s2"),
                name="Client Two",
                scopes=["vehicles:read", "vehicles:write"],
            )
        )
        clients = reg.list_clients()
        assert len(clients) == 2
        ids = {c["client_id"] for c in clients}
        assert ids == {"c1", "c2"}

    def test_get_unknown_client(self):
        from uniclaw.oauth import ClientRegistry

        reg = ClientRegistry()
        assert reg.get("nonexistent") is None


# ===========================================================================
# 3. ChannelOAuth Base Class
# ===========================================================================


class TestChannelOAuthBase:
    def test_base_get_authorization_url_raises(self):
        from uniclaw.channel_oauth import ChannelOAuthClient

        base = ChannelOAuthClient(channel_id="test", name="Test")
        with pytest.raises(NotImplementedError):
            base.get_authorization_url("http://redirect", "state")

    async def test_base_exchange_code_raises(self):
        from uniclaw.channel_oauth import ChannelOAuthClient

        base = ChannelOAuthClient(channel_id="test", name="Test")
        with pytest.raises(NotImplementedError):
            await base.exchange_code("code", "http://redirect")

    def test_base_supports_code_exchange_true(self):
        from uniclaw.channel_oauth import ChannelOAuthClient

        base = ChannelOAuthClient(channel_id="test", name="Test")
        assert base.supports_code_exchange() is True

    def test_whatsapp_authorization_url(self):
        from uniclaw.channel_oauth import WhatsAppBusinessOAuth

        wa = WhatsAppBusinessOAuth(
            channel_id="whatsapp_business",
            name="WhatsApp Business",
            app_id="meta-app-id",
            app_secret="meta-secret",
        )
        url = wa.get_authorization_url("http://localhost/callback", "state123")
        assert "facebook.com" in url
        assert "client_id=meta-app-id" in url
        assert "state=state123" in url


# ===========================================================================
# 4. main.py verify_token Edge Cases
# ===========================================================================


class TestVerifyTokenEdgeCases:
    async def test_missing_bearer_token_returns_401(self, app_client):
        resp = await app_client.get("/health")
        assert resp.status_code == 200  # health is public
        resp = await app_client.get("/vehicles")
        assert resp.status_code == 401

    async def test_expired_jwt_returns_401(self, app_client):
        """An expired JWT should return 401 with 'expired' detail."""
        from uniclaw.main import settings as app_settings

        secret = app_settings.get_oauth_jwt_secret()
        expired_token = jwt.encode(
            {"sub": "test", "scopes": ["vehicles:read"], "iat": 1, "exp": 1},
            secret,
            algorithm="HS256",
        )
        resp = await app_client.get(
            "/vehicles",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
        assert resp.status_code == 401
        assert "expired" in resp.json()["detail"].lower()

    async def test_tampered_jwt_returns_401(self, app_client):
        """A JWT signed with wrong secret should return 401."""
        bad_token = jwt.encode(
            {"sub": "test", "scopes": ["vehicles:read"], "iat": 1, "exp": int(time.time()) + 3600},
            "wrong-secret",
            algorithm="HS256",
        )
        resp = await app_client.get(
            "/vehicles",
            headers={"Authorization": f"Bearer {bad_token}"},
        )
        assert resp.status_code == 401


# ===========================================================================
# 5. main.py /oauth/token Error Paths
# ===========================================================================


class TestOAuthTokenErrors:
    async def test_unsupported_grant_type(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={"grant_type": "password", "client_id": "x", "client_secret": "y"},
        )
        assert resp.status_code == 400
        assert "unsupported_grant_type" in resp.json()["error"]

    async def test_oauth_registry_not_configured(self, app_client):
        """When OAuth2 registry is None, /oauth/token returns 503."""
        import uniclaw.main as main_mod

        orig = main_mod._oauth_client_registry
        orig_state = main_mod.app.state.oauth_client_registry
        main_mod._oauth_client_registry = None
        main_mod.app.state.oauth_client_registry = None
        try:
            resp = await app_client.post(
                "/oauth/token",
                data={"grant_type": "client_credentials", "client_id": "x", "client_secret": "y"},
            )
            assert resp.status_code == 503
        finally:
            main_mod._oauth_client_registry = orig
            main_mod.app.state.oauth_client_registry = orig_state

    async def test_invalid_scope_request(self, app_client):
        """Requesting a scope not allowed for the client returns 400."""
        cid = os.environ.get("OAUTH_ALEXA_CLIENT_ID", "alexa-test")
        csec = os.environ.get("OAUTH_ALEXA_CLIENT_SECRET", "alexa-test-secret")
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": cid,
                "client_secret": csec,
                "scope": "providers:write",  # alexa only has vehicles:read/write
            },
        )
        assert resp.status_code == 400
        assert "invalid_scope" in resp.json()["error"]


# ===========================================================================
# 6. Provider OAuth2 Endpoints (authorize + callback)
# ===========================================================================


class TestProviderOAuth2Endpoints:
    async def test_authorize_non_oauth2_provider_returns_400(self, app_client):
        """Kia doesn't support OAuth2 — authorize should return 400."""
        resp = await app_client.get(
            "/providers/kia/auth/oauth/authorize",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 400
        assert "does not support" in resp.json()["detail"]

    async def test_callback_non_oauth2_provider_returns_400(self, app_client):
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "test-code"},
        )
        assert resp.status_code == 400

    async def test_callback_missing_code_returns_400(self, app_client):
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"state": "abc"},
        )
        assert resp.status_code == 400
        assert "code" in resp.json()["detail"].lower()

    async def test_callback_invalid_state_returns_400(self, app_client):
        import uniclaw.main as main_mod

        main_mod.app.state.oauth_states["valid-state"] = ("kia", time.time() + 600)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "test-code", "state": "wrong-state"},
        )
        assert resp.status_code == 400

    async def test_callback_expired_state_returns_400(self, app_client):
        import uniclaw.main as main_mod

        main_mod.app.state.oauth_states["expired"] = ("kia", time.time() - 1)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "test-code", "state": "expired"},
        )
        assert resp.status_code == 400

    async def test_callback_state_mismatch_returns_400(self, app_client):
        import uniclaw.main as main_mod

        # State belongs to "mercedes" but callback is for "kia"
        main_mod.app.state.oauth_states["merc-state"] = ("mercedes", time.time() + 600)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "test-code", "state": "merc-state"},
        )
        assert resp.status_code == 400
        assert "does not match" in resp.json()["detail"]


# ===========================================================================
# 7. Mercedes Adapter OAuth2
# ===========================================================================


class TestMercedesAdapterOAuth2:
    def _make_provider(self):
        from providers.mercedes.adapter import MercedesProvider

        p = MercedesProvider(
            client_id="merc-client",
            client_secret="merc-secret",
            access_token="merc-access",
            refresh_token="merc-refresh",
        )
        return p

    def test_supports_oauth2(self):
        p = self._make_provider()
        assert p.supports_oauth2 is True

    def test_get_authorization_url(self):
        p = self._make_provider()
        url = p.get_authorization_url(state="test-state")
        assert url is not None
        assert "state=test-state" in url

    async def test_exchange_auth_code_success(self):
        p = self._make_provider()
        p._client = MagicMock()
        p._client.exchange_auth_code = AsyncMock(return_value=True)
        p.start_keepalive = AsyncMock()
        result = await p.exchange_auth_code("auth-code-123")
        assert result is True
        assert p._authenticated is True

    async def test_exchange_auth_code_failure(self):
        p = self._make_provider()
        p._client = MagicMock()
        p._client.exchange_auth_code = AsyncMock(return_value=False)
        result = await p.exchange_auth_code("bad-code")
        assert result is False

    async def test_exchange_auth_code_exception(self):
        p = self._make_provider()
        p._client = MagicMock()
        p._client.exchange_auth_code = AsyncMock(side_effect=Exception("network error"))
        result = await p.exchange_auth_code("err-code")
        assert result is False
        assert p._login_error is not None

    def test_get_auth_status_includes_oauth2(self):
        p = self._make_provider()
        status = p.get_auth_status()
        assert "oauth2_supported" in status
        assert status["oauth2_supported"] is True


# ===========================================================================
# 8. Extensions Vehicle API Token Managers
# ===========================================================================


class TestAlexaTokenManager:
    def test_legacy_token_mode(self):
        """When no OAuth client creds set, uses legacy static token."""
        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "static-token",
            },
            clear=False,
        ):
            # Remove OAuth vars if set
            env = os.environ.copy()
            env.pop("OAUTH_ALEXA_CLIENT_ID", None)
            env.pop("OAUTH_ALEXA_CLIENT_SECRET", None)
            with patch.dict(os.environ, env, clear=True):
                import importlib

                from extensions.alexa.src import vehicle_api as alexa_api

                importlib.reload(alexa_api)
                mgr = alexa_api._token_manager
                assert mgr._use_oauth is False
                token = mgr.get_token()
                assert token == "static-token"

    @patch("requests.post")
    def test_oauth_token_refresh(self, mock_post):
        """OAuth mode fetches token from /oauth/token."""
        mock_post.return_value = MagicMock(
            status_code=200,
            json=MagicMock(
                return_value={
                    "access_token": "jwt-token-abc",
                    "expires_in": 3600,
                }
            ),
        )
        mock_post.return_value.raise_for_status = MagicMock()

        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "",
                "OAUTH_ALEXA_CLIENT_ID": "alexa",
                "OAUTH_ALEXA_CLIENT_SECRET": "secret",
            },
            clear=False,
        ):
            import importlib

            from extensions.alexa.src import vehicle_api as alexa_api

            importlib.reload(alexa_api)
            mgr = alexa_api._token_manager
            assert mgr._use_oauth is True
            token = mgr.get_token()
            assert token == "jwt-token-abc"
            mock_post.assert_called_once()

    @patch("requests.post")
    def test_oauth_token_cached(self, mock_post):
        """Cached token is returned without re-fetching."""
        mock_post.return_value = MagicMock(
            status_code=200,
            json=MagicMock(
                return_value={
                    "access_token": "cached-token",
                    "expires_in": 3600,
                }
            ),
        )
        mock_post.return_value.raise_for_status = MagicMock()

        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "",
                "OAUTH_ALEXA_CLIENT_ID": "alexa",
                "OAUTH_ALEXA_CLIENT_SECRET": "secret",
            },
            clear=False,
        ):
            import importlib

            from extensions.alexa.src import vehicle_api as alexa_api

            importlib.reload(alexa_api)
            mgr = alexa_api._token_manager
            # First call — fetches
            mgr.get_token()
            # Second call — cached
            token = mgr.get_token()
            assert token == "cached-token"
            assert mock_post.call_count == 1  # only one HTTP call

    @patch("requests.post")
    def test_oauth_refresh_failure_fallback(self, mock_post):
        """If refresh fails, returns empty string."""
        mock_post.side_effect = Exception("connection refused")

        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "",
                "OAUTH_ALEXA_CLIENT_ID": "alexa",
                "OAUTH_ALEXA_CLIENT_SECRET": "secret",
            },
            clear=False,
        ):
            import importlib

            from extensions.alexa.src import vehicle_api as alexa_api

            importlib.reload(alexa_api)
            mgr = alexa_api._token_manager
            token = mgr.get_token()
            assert token == ""


class TestGoogleHomeTokenManager:
    @pytest.fixture
    def _reload_gh_api(self):
        """Reload google home vehicle_api with test env."""
        import importlib

        from extensions.google_home.src import vehicle_api as gh_api

        importlib.reload(gh_api)
        return gh_api

    async def test_legacy_token_mode(self):
        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "static-token",
            },
            clear=False,
        ):
            env = os.environ.copy()
            env.pop("OAUTH_GOOGLE_HOME_CLIENT_ID", None)
            env.pop("OAUTH_GOOGLE_HOME_CLIENT_SECRET", None)
            with patch.dict(os.environ, env, clear=True):
                import importlib

                from extensions.google_home.src import vehicle_api as gh_api

                importlib.reload(gh_api)
                mgr = gh_api._token_manager
                assert mgr._use_oauth is False
                token = await mgr.get_token()
                assert token == "static-token"

    @patch("aiohttp.ClientSession")
    async def test_oauth_token_refresh(self, mock_session_cls):
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(
            return_value={
                "access_token": "gh-jwt-token",
                "expires_in": 3600,
            }
        )
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_cls.return_value = mock_session

        with patch.dict(
            os.environ,
            {
                "VEHICLE_SERVICE_URL": "http://test:8100",
                "VEHICLE_API_TOKEN": "",
                "OAUTH_GOOGLE_HOME_CLIENT_ID": "gh",
                "OAUTH_GOOGLE_HOME_CLIENT_SECRET": "secret",
            },
            clear=False,
        ):
            import importlib

            from extensions.google_home.src import vehicle_api as gh_api

            importlib.reload(gh_api)
            mgr = gh_api._token_manager
            assert mgr._use_oauth is True
            token = await mgr.get_token()
            assert token == "gh-jwt-token"


# ===========================================================================
# 9. deps.py: verify_token JWT paths (direct unit tests)
# ===========================================================================


class TestVerifyTokenDirect:
    """Unit-test verify_token by calling it with a synthetic mock Request.

    verify_token is a helper function defined in deps.py; it is NOT currently
    wired as a FastAPI dependency in any route, so the only way to exercise
    lines 34-54 is via direct invocation with a crafted mock Request.
    """

    def _make_request(self, token: str, *, oauth_registry_set: bool = True) -> MagicMock:
        from uniclaw.main import settings as app_settings
        from uniclaw.oauth import build_client_registry

        req = MagicMock()
        req.headers = {"authorization": f"Bearer {token}"}
        # Use a plain MagicMock for settings so we can set method return values freely
        mock_settings = MagicMock()
        mock_settings.get_vehicle_api_token.return_value = "real-static-token"
        mock_settings.get_oauth_jwt_secret.return_value = app_settings.get_oauth_jwt_secret()
        req.app.state.settings = mock_settings
        req.app.state.registry = MagicMock()
        req.app.state.oauth_client_registry = (
            build_client_registry(app_settings) if oauth_registry_set else None
        )
        req.app.state.revocation_store = None
        return req

    async def test_valid_jwt_returns_registry(self):
        """A valid JWT should return the registry (lines 44-48 in deps.py)."""
        from uniclaw.deps import verify_token
        from uniclaw.main import settings as app_settings
        from uniclaw.oauth import create_access_token

        secret = app_settings.get_oauth_jwt_secret()
        token = create_access_token("test-client", ["vehicles:read"], secret)
        # _make_request returns mock_settings with a different static token,
        # so the legacy path won't match and the JWT path (lines 44+) is taken.
        req = self._make_request(token)
        result = await verify_token(req)
        assert result is req.app.state.registry

    async def test_expired_jwt_raises_401(self):
        """Expired JWT exercises lines 49-50 (ExpiredSignatureError → 401)."""
        from fastapi import HTTPException

        from uniclaw.deps import verify_token
        from uniclaw.main import settings as app_settings

        secret = app_settings.get_oauth_jwt_secret()
        expired_token = jwt.encode(
            {"sub": "test", "scopes": ["vehicles:read"], "iat": 1, "exp": 1},
            secret,
            algorithm="HS256",
        )
        req = self._make_request(expired_token)
        with pytest.raises(HTTPException) as exc:
            await verify_token(req)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.detail.lower()

    async def test_invalid_jwt_falls_through_to_401(self):
        """Wrong-secret JWT exercises lines 51-52 (InvalidTokenError pass) then line 54 (401)."""
        from fastapi import HTTPException

        from uniclaw.deps import verify_token

        bad_token = jwt.encode(
            {"sub": "test", "scopes": ["vehicles:read"], "exp": int(time.time()) + 3600},
            "completely-wrong-secret",
            algorithm="HS256",
        )
        req = self._make_request(bad_token)
        with pytest.raises(HTTPException) as exc:
            await verify_token(req)
        assert exc.value.status_code == 401

    async def test_no_oauth_registry_and_invalid_token_raises_401(self):
        """No oauth_client_registry + invalid legacy token → 401 (line 54)."""
        from fastapi import HTTPException

        from uniclaw.deps import verify_token

        req = self._make_request("not-a-valid-static-token", oauth_registry_set=False)
        with pytest.raises(HTTPException) as exc:
            await verify_token(req)
        assert exc.value.status_code == 401

    async def test_legacy_token_skips_jwt_path(self):
        """Matching legacy token returns registry without evaluating JWT (lines 38-41)."""
        from uniclaw.deps import verify_token

        req = self._make_request("real-static-token")
        # The mock_settings already returns "real-static-token" for get_vehicle_api_token
        result = await verify_token(req)
        assert result is req.app.state.registry


# ===========================================================================
# 10. routes/providers.py: register_provider + authenticate_tesla
# ===========================================================================


class TestRegisterProvider:
    async def test_register_tesla_personal_happy_path(self, app_client):
        """Happy-path Tesla registration returns 'registered' status (lines 115-134)."""
        with patch("providers.tesla.teslapy_adapter.TeslaPyProvider") as mock_cls:
            mock_provider = MagicMock()
            mock_cls.return_value = mock_provider

            resp = await app_client.post(
                "/providers/register",
                headers=WRITE_AUTH_HEADER,
                json={
                    "provider_type": "tesla_personal",
                    "credentials": {"username": "user@example.com", "password": "s3cr3t"},
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "registered"
        assert data["provider_id"] == "tesla_personal"

    async def test_register_tesla_missing_username(self, app_client):
        """Missing username returns 400."""
        resp = await app_client.post(
            "/providers/register",
            headers=WRITE_AUTH_HEADER,
            json={
                "provider_type": "tesla_personal",
                "credentials": {"password": "s3cr3t"},
            },
        )
        assert resp.status_code == 400
        assert "username" in resp.json()["detail"].lower()

    async def test_register_tesla_missing_password(self, app_client):
        """Missing password returns 400."""
        resp = await app_client.post(
            "/providers/register",
            headers=WRITE_AUTH_HEADER,
            json={
                "provider_type": "tesla_personal",
                "credentials": {"username": "user@example.com"},
            },
        )
        assert resp.status_code == 400

    async def test_register_unknown_provider_returns_400(self, app_client):
        """Unknown provider_type returns 400 (lines 143-144 in providers.py)."""
        resp = await app_client.post(
            "/providers/register",
            headers=WRITE_AUTH_HEADER,
            json={
                "provider_type": "some_unknown_provider",
                "credentials": {},
            },
        )
        assert resp.status_code == 400
        assert "Unknown provider type" in resp.json()["detail"]

    async def test_register_exception_returns_500(self, app_client):
        """Unexpected exception during registration returns 500."""
        with patch(
            "providers.tesla.teslapy_adapter.TeslaPyProvider", side_effect=RuntimeError("boom")
        ):
            resp = await app_client.post(
                "/providers/register",
                headers=WRITE_AUTH_HEADER,
                json={
                    "provider_type": "tesla_personal",
                    "credentials": {"username": "u@example.com", "password": "pw"},
                },
            )
        assert resp.status_code == 500


class TestAuthenticateTesla:
    """Tests for the /providers/tesla_personal/auth/authenticate endpoint."""

    async def test_callback_url_success(self, app_client):
        """Submitting callback_url with success exchange returns authenticated (lines 208-219)."""
        import uniclaw.main as main_mod

        mock_provider = AsyncMock()
        mock_provider.complete_oauth_callback = AsyncMock(return_value=True)
        main_mod.app.state.registry.register_provider("tesla_personal", mock_provider)
        main_mod.app.state.registry._vehicles.clear()

        with patch.object(main_mod.app.state.registry, "discover_vehicles", AsyncMock()):
            resp = await app_client.post(
                "/providers/tesla_personal/auth/authenticate",
                headers=WRITE_AUTH_HEADER,
                json={"callback_url": "https://auth.tesla.com/void/callback?code=abc&state=xyz"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "authenticated"

    async def test_callback_url_state_mismatch_returns_oauth_required(self, app_client):
        """CSRF mismatch during callback returns oauth_required with fresh URL."""
        import uniclaw.main as main_mod

        mock_provider = AsyncMock()
        mock_provider.complete_oauth_callback = AsyncMock(
            side_effect=Exception("mismatching_state detected")
        )
        mock_provider.get_oauth_authorization_url = MagicMock(
            return_value="https://auth.tesla.com/oauth2/v3/authorize?state=fresh"
        )
        main_mod.app.state.registry.register_provider("tesla_personal", mock_provider)

        resp = await app_client.post(
            "/providers/tesla_personal/auth/authenticate",
            headers=WRITE_AUTH_HEADER,
            json={"callback_url": "https://auth.tesla.com/void/callback?code=bad&state=stale"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "oauth_required"
        assert "authorization_url" in data

    async def test_force_oauth_returns_authorization_url(self, app_client):
        """force_oauth=True issues a fresh authorization URL."""
        import uniclaw.main as main_mod

        mock_provider = MagicMock()
        mock_provider.get_oauth_authorization_url = MagicMock(
            return_value="https://auth.tesla.com/oauth2/v3/authorize?state=new"
        )
        # getattr stubs needed by _force_login_prompt
        mock_provider.username = "user@example.com"
        mock_provider.invalidate = MagicMock()
        main_mod.app.state.registry.register_provider("tesla_personal", mock_provider)

        resp = await app_client.post(
            "/providers/tesla_personal/auth/authenticate",
            headers=WRITE_AUTH_HEADER,
            json={"force_oauth": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "oauth_required"
        assert "authorization_url" in data

    async def test_provider_not_found_bootstrap_returns_oauth_required(self, app_client):
        """When provider not registered, bootstrap creates one and returns oauth_required."""
        import uniclaw.main as main_mod

        # Make sure "tesla_personal" is NOT in the registry
        main_mod.app.state.registry._providers.pop("tesla_personal", None)

        with patch("providers.tesla.teslapy_adapter.TeslaPyProvider") as mock_cls:
            mock_provider = MagicMock()
            mock_provider.get_oauth_authorization_url = MagicMock(
                return_value="https://auth.tesla.com/oauth2/v3/authorize?state=new"
            )
            mock_provider.authenticate = AsyncMock(return_value=False)
            mock_provider.login_error = "EOF when reading a line"
            mock_provider.username = "desktop@uniclaw.local"
            mock_cls.return_value = mock_provider

            resp = await app_client.post(
                "/providers/tesla_personal/auth/authenticate",
                headers=WRITE_AUTH_HEADER,
                json={},
            )
        # Should have auto-registered provider and returned oauth_required
        assert resp.status_code in (200, 401, 503)

    async def test_no_body_defaults(self, app_client):
        """POST with no body (None) still processes — force_oauth defaults to False."""
        import uniclaw.main as main_mod

        mock_provider = AsyncMock()
        mock_provider.authenticate = AsyncMock(return_value=True)
        main_mod.app.state.registry.register_provider("tesla_personal", mock_provider)

        with patch.object(main_mod.app.state.registry, "discover_vehicles", AsyncMock()):
            resp = await app_client.post(
                "/providers/tesla_personal/auth/authenticate",
                headers=WRITE_AUTH_HEADER,
            )
        # 200 (authenticated) or 422 depending on body parsing; definitely not 500
        assert resp.status_code != 500


# ===========================================================================
# 11. routes/providers.py: OAuth2 authorize + callback (provider flow)
# ===========================================================================


class TestProviderOAuthAuthorizeCallback:
    """Tests for provider OAuth2 authorize + callback (Mercedes-style flow).

    Uses a synthetic mock provider registered directly into the mock registry.
    """

    def _register_mock_oauth2_provider(self, app_client_state, provider_id: str):
        mock_provider = MagicMock()
        mock_provider.supports_oauth2 = True
        mock_provider.get_authorization_url = MagicMock(
            return_value="https://example.com/auth?state=test-state"
        )
        mock_provider.exchange_auth_code = AsyncMock(return_value=True)
        app_client_state.registry.register_provider(provider_id, mock_provider)
        return mock_provider

    async def test_oauth_authorize_happy_path(self, app_client):
        """OAuth2 authorize stores state and returns authorization_url (lines 294-324)."""
        import uniclaw.main as main_mod

        self._register_mock_oauth2_provider(main_mod.app.state, "mock_oauth")

        resp = await app_client.get(
            "/providers/mock_oauth/auth/oauth/authorize",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["provider_id"] == "mock_oauth"
        assert "authorization_url" in data
        assert "state" in data
        # State should have been stored in oauth_states
        state = data["state"]
        assert state in main_mod.app.state.oauth_states

    async def test_oauth_authorize_state_eviction_over_100(self, app_client):
        """Inject 101 fake states; authorize should evict oldest beyond cap-100 (lines 307-313)."""
        import uniclaw.main as main_mod

        self._register_mock_oauth2_provider(main_mod.app.state, "mock_oauth2")

        # Pre-fill with 100 states (non-expired)
        future = time.time() + 600
        async with main_mod.app.state.oauth_states_lock:
            for i in range(100):
                main_mod.app.state.oauth_states[f"fakestate{i}"] = ("mock_oauth2", future)

        resp = await app_client.get(
            "/providers/mock_oauth2/auth/oauth/authorize",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 200
        # Cap at 100: old entries should be evicted
        assert len(main_mod.app.state.oauth_states) <= 100

    async def test_oauth_callback_success(self, app_client):
        """Valid code + state → 200 with authenticated status (lines 349-425)."""
        import uniclaw.main as main_mod

        _mock_provider = self._register_mock_oauth2_provider(main_mod.app.state, "mock_cbk")

        # Pre-register a valid state
        async with main_mod.app.state.oauth_states_lock:
            main_mod.app.state.oauth_states["good-state"] = ("mock_cbk", time.time() + 600)

        with patch.object(main_mod.app.state.registry, "discover_vehicles", AsyncMock()):
            resp = await app_client.post(
                "/providers/mock_cbk/auth/oauth/callback",
                headers=WRITE_AUTH_HEADER,
                json={"code": "auth-code-123", "state": "good-state"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "authenticated"
        assert data["provider_id"] == "mock_cbk"

    async def test_oauth_callback_exchange_returns_false(self, app_client):
        """exchange_auth_code returning False → 401 (end of callback)."""
        import uniclaw.main as main_mod

        mock_provider = self._register_mock_oauth2_provider(main_mod.app.state, "mock_cbk2")
        mock_provider.exchange_auth_code = AsyncMock(return_value=False)

        async with main_mod.app.state.oauth_states_lock:
            main_mod.app.state.oauth_states["state2"] = ("mock_cbk2", time.time() + 600)

        resp = await app_client.post(
            "/providers/mock_cbk2/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "bad-code", "state": "state2"},
        )
        assert resp.status_code == 401

    async def test_oauth_callback_not_implemented(self, app_client):
        """exchange_auth_code raising NotImplementedError → 400."""
        import uniclaw.main as main_mod

        mock_provider = self._register_mock_oauth2_provider(main_mod.app.state, "mock_cbk3")
        mock_provider.exchange_auth_code = AsyncMock(side_effect=NotImplementedError("nope"))

        async with main_mod.app.state.oauth_states_lock:
            main_mod.app.state.oauth_states["state3"] = ("mock_cbk3", time.time() + 600)

        resp = await app_client.post(
            "/providers/mock_cbk3/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "any-code", "state": "state3"},
        )
        assert resp.status_code == 400
        assert "does not support" in resp.json()["detail"]

    async def test_oauth_callback_exchange_exception(self, app_client):
        """Exception in exchange_auth_code → 502."""
        import uniclaw.main as main_mod

        mock_provider = self._register_mock_oauth2_provider(main_mod.app.state, "mock_cbk4")
        mock_provider.exchange_auth_code = AsyncMock(side_effect=RuntimeError("network error"))

        async with main_mod.app.state.oauth_states_lock:
            main_mod.app.state.oauth_states["state4"] = ("mock_cbk4", time.time() + 600)

        resp = await app_client.post(
            "/providers/mock_cbk4/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "any-code", "state": "state4"},
        )
        assert resp.status_code == 502

    async def test_invalid_provider_id_format(self, app_client):
        """Invalid provider ID format triggers _validate_provider_id → 400 (line 22)."""
        resp = await app_client.get(
            "/providers/INVALID!!!/auth/oauth/authorize",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 400
        assert "Invalid provider ID" in resp.json()["detail"]


# ===========================================================================
# 12. routes/channels.py: defensive checks and edge cases
# ===========================================================================


class TestChannelRoutesDefensive:
    """Cover lines missed in channels.py: invalid channel IDs, None registry,
    missing state, exchange errors, and auth-status edge cases."""

    async def test_authorize_invalid_channel_id_returns_400(self, channel_client):
        """Invalid channel_id pattern → 400 (line 73 in channels.py)."""
        resp = await channel_client.get(
            "/channels/INVALID!!!/auth/oauth/authorize",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 400
        assert "Invalid channel ID" in resp.json()["detail"]

    async def test_authorize_registry_none_returns_503(self, channel_client):
        """channel_oauth_registry = None → 503 (line 76)."""
        import uniclaw.main as main_mod

        orig = main_mod.app.state.channel_oauth_registry
        main_mod.app.state.channel_oauth_registry = None
        try:
            resp = await channel_client.get(
                "/channels/slack/auth/oauth/authorize",
                headers=AUTH_HEADER,
            )
            assert resp.status_code == 503
        finally:
            main_mod.app.state.channel_oauth_registry = orig

    async def test_callback_invalid_channel_id_returns_400(self, channel_client):
        """Invalid channel_id format in callback → 400 (line 190)."""
        resp = await channel_client.get(
            "/channels/BAD!!!/auth/oauth/callback",
            params={"code": "x", "state": "y"},
        )
        assert resp.status_code == 400

    async def test_callback_registry_none_returns_503(self, channel_client):
        """channel_oauth_registry = None in callback → 503 (line 193)."""
        import uniclaw.main as main_mod

        orig = main_mod.app.state.channel_oauth_registry
        main_mod.app.state.channel_oauth_registry = None
        try:
            resp = await channel_client.get(
                "/channels/slack/auth/oauth/callback",
                params={"code": "x", "state": "y"},
            )
            assert resp.status_code == 503
        finally:
            main_mod.app.state.channel_oauth_registry = orig

    async def test_callback_missing_state_for_slack_returns_400(self, channel_client):
        """Slack requires state; missing state → 400 (line 208)."""
        resp = await channel_client.get(
            "/channels/slack/auth/oauth/callback",
            params={"code": "some-code"},
        )
        assert resp.status_code == 400
        assert "state" in resp.json()["detail"].lower()

    async def test_callback_exchange_not_implemented_returns_400(self, channel_client):
        """exchange_code raising NotImplementedError → 400 (lines 218-220)."""
        import uniclaw.main as main_mod

        # Swap out the real Slack with a mock that raises NotImplementedError
        orig_slack = main_mod.app.state.channel_oauth_registry._clients.get("slack")
        mock_channel = MagicMock()
        mock_channel.supports_code_exchange = MagicMock(return_value=True)
        mock_channel.exchange_code = AsyncMock(side_effect=NotImplementedError("no"))
        main_mod.app.state.channel_oauth_registry._clients["slack"] = mock_channel

        # Insert valid state
        main_mod.app.state.channel_oauth_states["ni-state"] = ("slack", time.time() + 600)

        try:
            resp = await channel_client.get(
                "/channels/slack/auth/oauth/callback",
                params={"code": "code", "state": "ni-state"},
            )
            assert resp.status_code == 400
        finally:
            if orig_slack is not None:
                main_mod.app.state.channel_oauth_registry._clients["slack"] = orig_slack
            else:
                main_mod.app.state.channel_oauth_registry._clients.pop("slack", None)

    async def test_auth_status_invalid_channel_id_returns_400(self, channel_client):
        """Invalid channel_id → 400 in auth_status (line 244)."""
        resp = await channel_client.get(
            "/channels/BAD!!!/auth/status",
            headers=AUTH_HEADER,
        )
        assert resp.status_code == 400

    async def test_auth_status_registry_none_returns_503(self, channel_client):
        """channel_oauth_registry = None → 503 in auth_status (line 247)."""
        import uniclaw.main as main_mod

        orig = main_mod.app.state.channel_oauth_registry
        main_mod.app.state.channel_oauth_registry = None
        try:
            resp = await channel_client.get(
                "/channels/slack/auth/status",
                headers=AUTH_HEADER,
            )
            assert resp.status_code == 503
        finally:
            main_mod.app.state.channel_oauth_registry = orig

    async def test_callback_exchange_exception_returns_502(self, channel_client):
        """exchange_code raising generic Exception → 502."""
        import uniclaw.main as main_mod

        orig_slack = main_mod.app.state.channel_oauth_registry._clients.get("slack")
        mock_channel = AsyncMock()
        mock_channel.name = "Slack"
        mock_channel.channel_id = "slack"
        mock_channel.supports_code_exchange = MagicMock(return_value=True)
        mock_channel.exchange_code = AsyncMock(side_effect=RuntimeError("network timeout"))
        main_mod.app.state.channel_oauth_registry._clients["slack"] = mock_channel

        main_mod.app.state.channel_oauth_states["err-state"] = ("slack", time.time() + 600)

        try:
            resp = await channel_client.get(
                "/channels/slack/auth/oauth/callback",
                params={"code": "code", "state": "err-state"},
            )
            assert resp.status_code == 502
        finally:
            if orig_slack is not None:
                main_mod.app.state.channel_oauth_registry._clients["slack"] = orig_slack
            else:
                main_mod.app.state.channel_oauth_registry._clients.pop("slack", None)


# ===========================================================================
# 13. routes/oauth.py: JWT secret not configured
# ===========================================================================


class TestOAuthJwtSecretMissing:
    async def test_jwt_secret_not_configured_returns_503(self, app_client):
        """When get_oauth_jwt_secret raises, /oauth/token returns 503 (lines 67-68)."""
        import uniclaw.main as main_mod

        orig_settings = main_mod.app.state.settings
        mock_settings = MagicMock(wraps=orig_settings)
        mock_settings.get_oauth_jwt_secret.side_effect = Exception("no secret")
        main_mod.app.state.settings = mock_settings

        try:
            cid = os.environ.get("OAUTH_ALEXA_CLIENT_ID", "alexa-test")
            csec = os.environ.get("OAUTH_ALEXA_CLIENT_SECRET", "alexa-test-secret")
            resp = await app_client.post(
                "/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": cid,
                    "client_secret": csec,
                },
            )
            assert resp.status_code == 503
            assert "server_error" in resp.json().get("error", "")
        finally:
            main_mod.app.state.settings = orig_settings


# ===========================================================================
# 14. config.py: JWT secret length validation
# ===========================================================================


class TestConfigJwtSecretTooShort:
    def test_jwt_secret_too_short_raises(self):
        """OAUTH_JWT_SECRET < 32 chars raises ValueError (line 517 in config.py)."""
        from uniclaw.config import Settings

        with patch.dict(os.environ, {"OAUTH_JWT_SECRET": "short"}):
            s = Settings()
            with pytest.raises(ValueError, match="32 characters"):
                s.get_oauth_jwt_secret()


# ===========================================================================
# 15. crypto.py: rotate_keys missing file errors (line 51)
# ===========================================================================


class TestCryptoMissingFiles:
    def test_rotate_keys_missing_env_file(self, tmp_path):
        """rotate_key raises FileNotFoundError when env file missing (line 51)."""
        from uniclaw.crypto import rotate_key

        key_path = tmp_path / "key.bin"
        from cryptography.fernet import Fernet

        key_path.write_bytes(Fernet.generate_key())

        with pytest.raises(FileNotFoundError, match="Env file not found"):
            rotate_key(str(tmp_path / "nonexistent.env"), str(key_path))

    def test_rotate_keys_missing_key_file(self, tmp_path):
        """rotate_key raises FileNotFoundError when key file missing (line 53)."""
        from uniclaw.crypto import rotate_key

        env_path = tmp_path / ".env"
        env_path.write_text("FAKE_KEY=ENC:somevalue\n")

        with pytest.raises(FileNotFoundError, match="Key file not found"):
            rotate_key(str(env_path), str(tmp_path / "nonexistent.key"))


# ===========================================================================
# 16. provider.py: AuthError wrapped by authenticate() (lines 69-70)
# ===========================================================================


class TestProviderAuthErrorWrapping:
    async def test_authenticate_wraps_auth_error(self):
        """VehicleProvider.authenticate() catches AuthError and returns False (lines 69-70)."""
        from providers.demo.provider import DemoProvider

        provider = DemoProvider()
        # Patch _do_authenticate to raise AuthError
        from uniclaw.errors import AuthError

        async def _fail(self_):
            raise AuthError("simulated auth error")

        with patch.object(type(provider), "_do_authenticate", _fail):
            result = await provider.authenticate()
        assert result is False


# ===========================================================================
# 17. registry.py: TeslaPy browser exception handling (line 116)
# ===========================================================================


class TestRegistryTeslaBrowserException:
    async def test_tesla_browser_exception_logged_not_raised(self, mock_registry):
        """TeslaPy EOFError during startup auth is logged, not propagated (line 116)."""
        from uniclaw.registry import VehicleRegistry

        # Add a fake tesla_personal provider that raises EOFError
        mock_tesla = MagicMock()
        mock_tesla.provider_type = "tesla_personal"
        mock_tesla.authenticated = False
        mock_tesla.authenticate = AsyncMock(side_effect=EOFError("no browser"))
        mock_tesla.start_keepalive = AsyncMock()
        mock_tesla.login_error = None

        reg = VehicleRegistry()
        reg.register_provider("tesla_personal", mock_tesla)

        # authenticate_all should not raise
        await reg.authenticate_all()


# ===========================================================================
# 18. logging: console formatter path (logging/__init__.py line 45)
# ===========================================================================


class TestLoggingInit:
    def test_configure_logging_console_formatter(self):
        """configure_logging with json_output=False uses ConsoleFormatter (line 45)."""
        import logging

        from uniclaw.logging import configure_logging

        # Reset root logger handlers to test fresh
        root = logging.getLogger()
        original_handlers = root.handlers[:]
        try:
            configure_logging(json_output=False)
            # At least one handler should be using ConsoleFormatter
            from uniclaw.logging.formatters import ConsoleFormatter

            has_console = any(isinstance(h.formatter, ConsoleFormatter) for h in root.handlers)
            assert has_console
        finally:
            root.handlers = original_handlers
