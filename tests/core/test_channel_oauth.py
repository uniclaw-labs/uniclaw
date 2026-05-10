"""Channel OAuth2 test suite.

Covers:
  - Channel authorize endpoints (Slack, Discord, WhatsApp Business, Lark)
  - CSRF state token validation on callbacks
  - Token exchange (mocked external HTTP calls)
  - Token persistence (channel_tokens.env)
  - Channel auth status endpoint
  - Unconfigured channel returns 404
"""

import asyncio
import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio


# ── Fixtures ───────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _set_channel_oauth_env(tmp_path):
    """Set channel OAuth2 env vars and temp token storage for tests."""
    os.environ.setdefault("SLACK_CLIENT_ID", "test-slack-client-id")
    os.environ.setdefault("SLACK_CLIENT_SECRET", "test-slack-client-secret")
    os.environ.setdefault("DISCORD_CLIENT_ID", "test-discord-client-id")
    os.environ.setdefault("META_APP_ID", "test-meta-app-id")
    os.environ.setdefault("META_APP_SECRET", "test-meta-app-secret")
    os.environ.setdefault("LARK_APP_ID", "test-lark-app-id")
    os.environ.setdefault("LARK_APP_SECRET", "test-lark-app-secret")
    os.environ.setdefault("UNICLAW_PUBLIC_URL", "http://localhost:8100")

    yield

    # Clean up env vars we set
    for key in (
        "SLACK_CLIENT_ID",
        "SLACK_CLIENT_SECRET",
        "DISCORD_CLIENT_ID",
        "META_APP_ID",
        "META_APP_SECRET",
        "LARK_APP_ID",
        "LARK_APP_SECRET",
        "UNICLAW_PUBLIC_URL",
    ):
        os.environ.pop(key, None)


@pytest.fixture
async def channel_client(mock_registry, tmp_path):
    """Async test client with channel OAuth2 registry initialized."""
    from httpx import ASGITransport, AsyncClient

    import uniclaw.main as main_mod
    from uniclaw.channel_oauth import build_channel_oauth_registry
    from uniclaw.main import app
    from uniclaw.oauth import build_client_registry

    main_mod.registry = mock_registry
    main_mod._oauth_client_registry = build_client_registry(main_mod.settings)

    # Rebuild settings from env and initialize channel OAuth registry
    from uniclaw.config import Settings

    test_settings = Settings()
    main_mod._channel_oauth_registry = build_channel_oauth_registry(test_settings)

    # Sync app.state for route handlers
    app.state.settings = main_mod.settings
    app.state.registry = mock_registry
    app.state.oauth_client_registry = main_mod._oauth_client_registry
    app.state.channel_oauth_registry = main_mod._channel_oauth_registry
    if not hasattr(app.state, "channel_oauth_states"):
        app.state.channel_oauth_states = {}
    if not hasattr(app.state, "channel_oauth_states_lock"):
        app.state.channel_oauth_states_lock = asyncio.Lock()
    if not hasattr(app.state, "oauth_states"):
        app.state.oauth_states = {}
    if not hasattr(app.state, "oauth_states_lock"):
        app.state.oauth_states_lock = asyncio.Lock()

    # Use tmp_path for token storage so tests don't pollute real files
    orig_path = getattr(app.state, "channel_tokens_path", main_mod._CHANNEL_TOKENS_PATH)
    app.state.channel_tokens_path = tmp_path / "channel_tokens.env"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    main_mod._oauth_client_registry = None
    main_mod._channel_oauth_registry = None
    main_mod.app.state.channel_oauth_states.clear()
    main_mod.app.state.channel_tokens_path = orig_path


# ===========================================================================
# 1. Authorize Endpoints
# ===========================================================================


class TestChannelOAuthAuthorize:
    async def test_slack_authorize_returns_url(self, channel_client):
        resp = await channel_client.get("/channels/slack/auth/oauth/authorize", headers=AUTH_HEADER)
        assert resp.status_code == 200
        data = resp.json()
        assert data["channel_id"] == "slack"
        assert data["name"] == "Slack"
        assert "slack.com/oauth/v2/authorize" in data["authorization_url"]
        assert "client_id=test-slack-client-id" in data["authorization_url"]
        assert "state" in data
        assert "redirect_uri" in data

    async def test_discord_authorize_returns_invite_url(self, channel_client):
        resp = await channel_client.get(
            "/channels/discord/auth/oauth/authorize", headers=AUTH_HEADER
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["channel_id"] == "discord"
        assert "discord.com" in data["authorization_url"]
        assert "client_id=test-discord-client-id" in data["authorization_url"]
        assert "note" in data
        # Discord has no code exchange, so no state token
        assert "state" not in data

    async def test_whatsapp_business_authorize_returns_url(self, channel_client):
        resp = await channel_client.get(
            "/channels/whatsapp_business/auth/oauth/authorize", headers=AUTH_HEADER
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["channel_id"] == "whatsapp_business"
        assert "facebook.com" in data["authorization_url"]
        assert "state" in data

    async def test_lark_authorize_returns_instructions(self, channel_client):
        resp = await channel_client.get("/channels/lark/auth/oauth/authorize", headers=AUTH_HEADER)
        assert resp.status_code == 200
        data = resp.json()
        assert data["channel_id"] == "lark"
        assert "note" in data or "next_step" in data

    async def test_unconfigured_channel_returns_404(self, channel_client):
        resp = await channel_client.get(
            "/channels/nonexistent/auth/oauth/authorize", headers=AUTH_HEADER
        )
        assert resp.status_code == 404

    async def test_authorize_requires_auth(self, channel_client):
        resp = await channel_client.get("/channels/slack/auth/oauth/authorize")
        assert resp.status_code in (401, 403)


# ===========================================================================
# 2. Callback / Token Exchange
# ===========================================================================


class TestChannelOAuthCallback:
    async def test_callback_invalid_state_returns_400(self, channel_client):
        resp = await channel_client.get(
            "/channels/slack/auth/oauth/callback",
            params={"code": "test-code", "state": "invalid-state"},
        )
        assert resp.status_code == 400
        assert "state" in resp.json()["detail"].lower()

    async def test_callback_expired_state_returns_400(self, channel_client):
        import uniclaw.main as main_mod

        # Insert an expired state
        main_mod.app.state.channel_oauth_states["expired-state"] = ("slack", time.time() - 1)
        resp = await channel_client.get(
            "/channels/slack/auth/oauth/callback",
            params={"code": "test-code", "state": "expired-state"},
        )
        assert resp.status_code == 400

    async def test_callback_state_mismatch_returns_400(self, channel_client):
        import uniclaw.main as main_mod

        # State belongs to slack, but callback is for discord
        main_mod.app.state.channel_oauth_states["cross-state"] = ("slack", time.time() + 600)
        resp = await channel_client.get(
            "/channels/whatsapp_business/auth/oauth/callback",
            params={"code": "test-code", "state": "cross-state"},
        )
        assert resp.status_code == 400

    async def test_callback_error_param_returns_400(self, channel_client):
        resp = await channel_client.get(
            "/channels/slack/auth/oauth/callback",
            params={"error": "access_denied"},
        )
        assert resp.status_code == 400
        assert "denied" in resp.json()["detail"].lower()

    async def test_discord_callback_not_supported(self, channel_client):
        resp = await channel_client.post(
            "/channels/discord/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "test-code"},
        )
        assert resp.status_code in (400, 502)

    @patch("uniclaw.channel_oauth.aiohttp.ClientSession")
    async def test_slack_callback_stores_tokens(self, mock_session_cls, channel_client):
        import uniclaw.main as main_mod

        # Set up valid state
        main_mod.app.state.channel_oauth_states["valid-slack-state"] = ("slack", time.time() + 600)

        # Mock Slack token exchange response
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(
            return_value={
                "ok": True,
                "access_token": "xoxb-test-bot-token-12345",
            }
        )
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_cls.return_value = mock_session

        resp = await channel_client.get(
            "/channels/slack/auth/oauth/callback",
            params={"code": "test-auth-code", "state": "valid-slack-state"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "connected"
        assert data["channel_id"] == "slack"
        assert "SLACK_BOT_TOKEN" in data["stored_vars"]

        # Verify token was persisted (values are single-quoted for shell safety)
        content = main_mod.app.state.channel_tokens_path.read_text()
        assert "SLACK_BOT_TOKEN='xoxb-test-bot-token-12345'" in content
        assert "ENABLE_SLACK='true'" in content

    @patch("uniclaw.channel_oauth.aiohttp.ClientSession")
    async def test_meta_callback_stores_tokens(self, mock_session_cls, channel_client):
        import uniclaw.main as main_mod

        # Set up valid state
        main_mod.app.state.channel_oauth_states["valid-meta-state"] = (
            "whatsapp_business",
            time.time() + 600,
        )

        # Mock Meta token exchange response
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(
            return_value={
                "access_token": "EAAtest-meta-token-67890",
            }
        )
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        # M7 in security audit: WhatsApp Business exchanges code via POST (not GET)
        # so the app_secret travels in the request body, not the query string.
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_cls.return_value = mock_session

        resp = await channel_client.get(
            "/channels/whatsapp_business/auth/oauth/callback",
            params={"code": "meta-auth-code", "state": "valid-meta-state"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "connected"
        assert "WHATSAPP_BUSINESS_TOKEN" in data["stored_vars"]

        content = main_mod.app.state.channel_tokens_path.read_text()
        assert "WHATSAPP_BUSINESS_TOKEN='EAAtest-meta-token-67890'" in content

    @patch("uniclaw.channel_oauth.aiohttp.ClientSession")
    async def test_lark_callback_validates_credentials(self, mock_session_cls, channel_client):

        # Mock Lark tenant token response
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(
            return_value={
                "code": 0,
                "msg": "ok",
                "tenant_access_token": "t-test-lark-token",
                "expire": 7200,
            }
        )
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = AsyncMock()
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_cls.return_value = mock_session

        resp = await channel_client.post(
            "/channels/lark/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "connected"
        assert "ENABLE_LARK" in data["stored_vars"]


# ===========================================================================
# 3. Auth Status
# ===========================================================================


class TestChannelAuthStatus:
    async def test_status_not_connected(self, channel_client):
        resp = await channel_client.get("/channels/slack/auth/status", headers=AUTH_HEADER)
        assert resp.status_code == 200
        data = resp.json()
        assert data["channel_id"] == "slack"
        assert data["connected"] is False
        assert data["token_vars"] == []

    @patch("uniclaw.channel_oauth.aiohttp.ClientSession")
    async def test_status_connected_after_token_stored(self, mock_session_cls, channel_client):
        import uniclaw.main as main_mod

        # Write a token directly
        main_mod.app.state.channel_tokens_path.parent.mkdir(parents=True, exist_ok=True)
        main_mod.app.state.channel_tokens_path.write_text(
            "export SLACK_BOT_TOKEN=xoxb-stored-token\nexport ENABLE_SLACK=true\n"
        )

        resp = await channel_client.get("/channels/slack/auth/status", headers=AUTH_HEADER)
        assert resp.status_code == 200
        data = resp.json()
        assert data["connected"] is True
        assert "SLACK_BOT_TOKEN" in data["token_vars"]

    async def test_status_unconfigured_channel_returns_404(self, channel_client):
        resp = await channel_client.get("/channels/nonexistent/auth/status", headers=AUTH_HEADER)
        assert resp.status_code == 404


# ===========================================================================
# 4. Channel OAuth Module Unit Tests
# ===========================================================================


class TestChannelOAuthModule:
    def test_build_registry_only_registers_configured(self):
        """Registry only includes channels with credentials."""
        from uniclaw.channel_oauth import build_channel_oauth_registry

        # Mock settings with only Slack configured
        mock_settings = MagicMock()
        mock_settings.slack_client_id = "test-id"
        mock_settings.get_slack_client_secret.return_value = "test-secret"
        mock_settings.discord_client_id = ""
        mock_settings.meta_app_id = ""
        mock_settings.lark_app_id = ""
        mock_settings.lark_app_secret = ""

        registry = build_channel_oauth_registry(mock_settings)
        assert registry.get("slack") is not None
        assert registry.get("discord") is None
        assert registry.get("whatsapp_business") is None
        assert registry.get("lark") is None

    def test_slack_authorization_url(self):
        from uniclaw.channel_oauth import SlackOAuth

        slack = SlackOAuth(channel_id="slack", name="Slack", client_id="cid", client_secret="csec")
        url = slack.get_authorization_url("http://localhost/callback", "mystate")
        assert "slack.com/oauth/v2/authorize" in url
        assert "client_id=cid" in url
        assert "state=mystate" in url
        assert "redirect_uri=http" in url

    def test_discord_does_not_support_code_exchange(self):
        from uniclaw.channel_oauth import DiscordOAuth

        discord = DiscordOAuth(channel_id="discord", name="Discord", client_id="cid")
        assert discord.supports_code_exchange() is False
        url = discord.get_authorization_url("http://localhost/callback", "state")
        assert "discord.com" in url

    def test_lark_raises_on_authorization_url(self):
        from uniclaw.channel_oauth import LarkOAuth

        lark = LarkOAuth(channel_id="lark", name="Lark", app_id="aid", app_secret="asec")
        with pytest.raises(NotImplementedError):
            lark.get_authorization_url("http://localhost/callback", "state")

    def test_write_and_read_channel_tokens(self, tmp_path):
        """Test the token persistence helpers."""
        from uniclaw.routes.channels import _read_channel_tokens, _write_channel_tokens

        token_path = tmp_path / "test_tokens.env"

        # Write tokens
        _write_channel_tokens(token_path, {"SLACK_BOT_TOKEN": "xoxb-test", "ENABLE_SLACK": "true"})
        tokens = _read_channel_tokens(token_path)
        assert tokens["SLACK_BOT_TOKEN"] == "xoxb-test"
        assert tokens["ENABLE_SLACK"] == "true"

        # Update existing key
        _write_channel_tokens(token_path, {"SLACK_BOT_TOKEN": "xoxb-updated"})
        tokens = _read_channel_tokens(token_path)
        assert tokens["SLACK_BOT_TOKEN"] == "xoxb-updated"
        assert tokens["ENABLE_SLACK"] == "true"  # kept from previous write
