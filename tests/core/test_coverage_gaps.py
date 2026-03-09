"""Tests targeting specific coverage gaps across multiple modules.

Covers:
  - provider.py: base OAuth2 methods
  - oauth.py: ClientRegistry.verify_secret, list_clients
  - channel_oauth.py: base class, WhatsAppBusiness URL
  - main.py: verify_token edge cases, /oauth/token error paths, provider OAuth2 endpoints
  - mercedes adapter: OAuth2 methods
  - extensions vehicle_api: token manager refresh
"""

import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

from tests.conftest import AUTH_HEADER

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
        reg.register(OAuthClient(
            client_id="c1",
            client_secret_hash=hash_secret("s1"),
            name="Client One",
            scopes=["vehicles:read"],
        ))
        reg.register(OAuthClient(
            client_id="c2",
            client_secret_hash=hash_secret("s2"),
            name="Client Two",
            scopes=["vehicles:read", "vehicles:write"],
        ))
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
            headers=AUTH_HEADER,
            json={"code": "test-code"},
        )
        assert resp.status_code == 400

    async def test_callback_missing_code_returns_400(self, app_client):
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=AUTH_HEADER,
            json={"state": "abc"},
        )
        assert resp.status_code == 400
        assert "code" in resp.json()["detail"].lower()

    async def test_callback_invalid_state_returns_400(self, app_client):
        import uniclaw.main as main_mod
        main_mod.app.state.oauth_states["valid-state"] = ("kia", time.time() + 600)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=AUTH_HEADER,
            json={"code": "test-code", "state": "wrong-state"},
        )
        assert resp.status_code == 400

    async def test_callback_expired_state_returns_400(self, app_client):
        import uniclaw.main as main_mod
        main_mod.app.state.oauth_states["expired"] = ("kia", time.time() - 1)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=AUTH_HEADER,
            json={"code": "test-code", "state": "expired"},
        )
        assert resp.status_code == 400

    async def test_callback_state_mismatch_returns_400(self, app_client):
        import uniclaw.main as main_mod
        # State belongs to "mercedes" but callback is for "kia"
        main_mod.app.state.oauth_states["merc-state"] = ("mercedes", time.time() + 600)
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=AUTH_HEADER,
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
        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "static-token",
        }, clear=False):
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
            json=MagicMock(return_value={
                "access_token": "jwt-token-abc",
                "expires_in": 3600,
            }),
        )
        mock_post.return_value.raise_for_status = MagicMock()

        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "",
            "OAUTH_ALEXA_CLIENT_ID": "alexa",
            "OAUTH_ALEXA_CLIENT_SECRET": "secret",
        }, clear=False):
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
            json=MagicMock(return_value={
                "access_token": "cached-token",
                "expires_in": 3600,
            }),
        )
        mock_post.return_value.raise_for_status = MagicMock()

        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "",
            "OAUTH_ALEXA_CLIENT_ID": "alexa",
            "OAUTH_ALEXA_CLIENT_SECRET": "secret",
        }, clear=False):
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

        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "",
            "OAUTH_ALEXA_CLIENT_ID": "alexa",
            "OAUTH_ALEXA_CLIENT_SECRET": "secret",
        }, clear=False):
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
        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "static-token",
        }, clear=False):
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
        mock_resp.json = AsyncMock(return_value={
            "access_token": "gh-jwt-token",
            "expires_in": 3600,
        })
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_cls.return_value = mock_session

        with patch.dict(os.environ, {
            "VEHICLE_SERVICE_URL": "http://test:8100",
            "VEHICLE_API_TOKEN": "",
            "OAUTH_GOOGLE_HOME_CLIENT_ID": "gh",
            "OAUTH_GOOGLE_HOME_CLIENT_SECRET": "secret",
        }, clear=False):
            import importlib

            from extensions.google_home.src import vehicle_api as gh_api
            importlib.reload(gh_api)
            mgr = gh_api._token_manager
            assert mgr._use_oauth is True
            token = await mgr.get_token()
            assert token == "gh-jwt-token"
