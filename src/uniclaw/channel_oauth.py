"""OAuth2 / authorization helpers for ZeroClaw messaging channels.

Supports:
  - Slack  — full OAuth2 Install to Workspace (obtains SLACK_BOT_TOKEN)
  - Discord — bot invite URL only (DISCORD_BOT_TOKEN is a static credential)
  - WhatsApp Business — Meta OAuth2 (obtains WHATSAPP_BUSINESS_TOKEN)
  - Lark/Feishu — credential verification (App ID + App Secret are the bot credentials)
"""

from __future__ import annotations

import logging
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=30)

# Discord bot permissions bitmask: Send Messages + Read Message History + View Channels
_DISCORD_PERMISSIONS = 68608


@dataclass
class ChannelOAuthClient:
    """Base class for channel OAuth2 clients."""

    channel_id: str
    name: str

    def supports_code_exchange(self) -> bool:
        """True if this channel supports exchanging an auth code for tokens."""
        return True

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Return the OAuth2 authorization URL to redirect the user to."""
        raise NotImplementedError(
            f"Channel '{self.channel_id}' does not support OAuth2 authorization URL"
        )

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, str]:
        """Exchange an authorization code for tokens.

        Returns a dict of env var name → value to write to channel_tokens.env.
        """
        raise NotImplementedError(f"Channel '{self.channel_id}' does not support code exchange")


@dataclass
class SlackOAuth(ChannelOAuthClient):
    """OAuth2 Install to Workspace flow for Slack.

    Obtains SLACK_BOT_TOKEN via https://slack.com/oauth/v2/authorize.
    Requires a Slack app with Bot Token Scopes and the redirect URI registered
    in the Slack app settings.
    """

    client_id: str = ""
    client_secret: str = ""

    # Scopes needed by ZeroClaw to operate as a Slack bot
    _SCOPES: str = (
        "app_mentions:read,channels:history,channels:read,"
        "chat:write,groups:history,groups:read,"
        "im:history,im:read,im:write,mpim:history,users:read"
    )

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        params = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "scope": self._SCOPES,
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return f"https://slack.com/oauth/v2/authorize?{params}"

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, str]:
        async with (
            aiohttp.ClientSession(timeout=_TIMEOUT) as session,
            session.post(
                "https://slack.com/api/oauth.v2.access",
                data={
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                auth=aiohttp.BasicAuth(self.client_id, self.client_secret),
            ) as resp,
        ):
            resp.raise_for_status()
            data: dict[str, Any] = await resp.json()

        if not data.get("ok"):
            error = data.get("error", "unknown_error")
            raise RuntimeError(f"Slack OAuth2 token exchange failed: {error}")

        bot_token = data.get("access_token", "")
        if not bot_token:
            raise RuntimeError("Slack OAuth2 response missing access_token")

        logger.info("Slack OAuth2 token exchange successful")
        return {
            "SLACK_BOT_TOKEN": bot_token,
            "ENABLE_SLACK": "true",
        }


@dataclass
class DiscordOAuth(ChannelOAuthClient):
    """Bot invite URL for Discord.

    Discord bot tokens are static credentials from the Discord developer portal
    and cannot be obtained via OAuth2. This client returns the bot invite URL
    so the bot can be authorized to join a guild; the DISCORD_BOT_TOKEN must
    still be copied manually from the developer portal.
    """

    client_id: str = ""

    def supports_code_exchange(self) -> bool:
        return False

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        params = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "scope": "bot",
                "permissions": _DISCORD_PERMISSIONS,
            }
        )
        return f"https://discord.com/api/oauth2/authorize?{params}"

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, str]:
        raise NotImplementedError(
            "Discord bot tokens cannot be obtained via OAuth2. "
            "Copy the Bot Token from https://discord.com/developers/applications "
            "and set DISCORD_BOT_TOKEN in your .env file."
        )


@dataclass
class WhatsAppBusinessOAuth(ChannelOAuthClient):
    """Meta OAuth2 flow for WhatsApp Business Cloud API.

    Obtains WHATSAPP_BUSINESS_TOKEN via Meta's OAuth2 dialog.
    Requires a Meta app registered at developers.facebook.com with
    whatsapp_business_messaging and whatsapp_business_management permissions.
    """

    app_id: str = ""
    app_secret: str = ""

    _SCOPES: str = "whatsapp_business_messaging,whatsapp_business_management"

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        params = urllib.parse.urlencode(
            {
                "client_id": self.app_id,
                "redirect_uri": redirect_uri,
                "scope": self._SCOPES,
                "state": state,
                "response_type": "code",
            }
        )
        return f"https://www.facebook.com/v18.0/dialog/oauth?{params}"

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, str]:
        # POST with form data instead of GET with query params: keeps the
        # app_secret out of the request URL so it cannot leak into log lines
        # produced by aiohttp.ClientResponseError (which includes the URL).
        async with (
            aiohttp.ClientSession(timeout=_TIMEOUT) as session,
            session.post(
                "https://graph.facebook.com/v18.0/oauth/access_token",
                data={
                    "client_id": self.app_id,
                    "client_secret": self.app_secret,
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            ) as resp,
        ):
            resp.raise_for_status()
            data: dict[str, Any] = await resp.json()

        access_token = data.get("access_token", "")
        if not access_token:
            raise RuntimeError("Meta OAuth2 response missing access_token")

        logger.info("WhatsApp Business OAuth2 token exchange successful")
        return {
            "WHATSAPP_BUSINESS_TOKEN": access_token,
            "ENABLE_WHATSAPP_BUSINESS": "true",
        }


@dataclass
class LarkOAuth(ChannelOAuthClient):
    """Credential verification for Lark/Feishu bots.

    Lark bots authenticate with App ID + App Secret (client credentials) directly —
    there is no user consent screen for bot apps. This client validates that the
    existing LARK_APP_ID and LARK_APP_SECRET are correct by calling Lark's tenant
    token endpoint, then writes ENABLE_LARK=true to channel_tokens.env.
    """

    app_id: str = ""
    app_secret: str = ""

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        raise NotImplementedError(
            "Lark bots do not use a user consent flow. "
            "Use POST /channels/lark/auth/oauth/callback to validate your credentials."
        )

    async def exchange_code(self, code: str, redirect_uri: str) -> dict[str, str]:
        """Validate Lark App ID + App Secret by fetching a tenant access token."""
        async with (
            aiohttp.ClientSession(timeout=_TIMEOUT) as session,
            session.post(
                "https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": self.app_id, "app_secret": self.app_secret},
            ) as resp,
        ):
            resp.raise_for_status()
            data: dict[str, Any] = await resp.json()

        if data.get("code", -1) != 0:
            msg = data.get("msg", "unknown error")
            raise RuntimeError(f"Lark credential validation failed: {msg}")

        logger.info("Lark credentials validated successfully")
        return {
            "ENABLE_LARK": "true",
        }


@dataclass
class ChannelOAuthRegistry:
    """Registry mapping channel IDs to their OAuth2 clients."""

    _clients: dict[str, ChannelOAuthClient] = field(default_factory=dict)

    def register(self, client: ChannelOAuthClient) -> None:
        self._clients[client.channel_id] = client

    def get(self, channel_id: str) -> ChannelOAuthClient | None:
        return self._clients.get(channel_id)

    def all_channel_ids(self) -> list[str]:
        return list(self._clients.keys())


def build_channel_oauth_registry(settings: Any) -> ChannelOAuthRegistry:
    """Build the channel OAuth2 registry from settings.

    Only registers channels for which credentials are configured.
    """
    registry = ChannelOAuthRegistry()

    slack_id = getattr(settings, "slack_client_id", "")
    slack_secret = settings.get_slack_client_secret() if slack_id else ""
    if slack_id and slack_secret:
        registry.register(
            SlackOAuth(
                channel_id="slack",
                name="Slack",
                client_id=slack_id,
                client_secret=slack_secret,
            )
        )

    discord_id = getattr(settings, "discord_client_id", "")
    if discord_id:
        registry.register(
            DiscordOAuth(
                channel_id="discord",
                name="Discord",
                client_id=discord_id,
            )
        )

    meta_id = getattr(settings, "meta_app_id", "")
    meta_secret = settings.get_meta_app_secret() if meta_id else ""
    if meta_id and meta_secret:
        registry.register(
            WhatsAppBusinessOAuth(
                channel_id="whatsapp_business",
                name="WhatsApp Business",
                app_id=meta_id,
                app_secret=meta_secret,
            )
        )

    lark_app_id = getattr(settings, "lark_app_id", "")
    lark_app_secret = settings.get_lark_app_secret() if lark_app_id else ""
    if lark_app_id and lark_app_secret:
        registry.register(
            LarkOAuth(
                channel_id="lark",
                name="Lark/Feishu",
                app_id=lark_app_id,
                app_secret=lark_app_secret,
            )
        )

    return registry
