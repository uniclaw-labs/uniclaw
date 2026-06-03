"""OAuth2 Authorization Server test suite.

Covers:
  - Client Credentials grant (/oauth/token)
  - JWT access token validation
  - Scope enforcement on vehicle and provider endpoints
  - Provider OAuth2 consent flow endpoints (authorize + callback)
  - Invalid/expired token handling
  - Bcrypt secret verification
"""

import os
import time

import jwt
import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio

# Read JWT secret from env so this works in both local and Docker test environments
_JWT_SECRET = os.environ.get("OAUTH_JWT_SECRET", "test-jwt-secret-32-chars-minimum!")
_CLIENT_ID = os.environ.get("OAUTH_ZEROCLAW_CLIENT_ID", "zeroclaw-test")
_CLIENT_SECRET = os.environ.get("OAUTH_ZEROCLAW_CLIENT_SECRET", "zeroclaw-test-secret")
_ALEXA_CLIENT_ID = os.environ.get("OAUTH_ALEXA_CLIENT_ID", "alexa-test")
_ALEXA_CLIENT_SECRET = os.environ.get("OAUTH_ALEXA_CLIENT_SECRET", "alexa-test-secret")
_COMMAND_ROUTER_CLIENT_ID = os.environ.get("OAUTH_COMMAND_ROUTER_CLIENT_ID", "command-router-test")
_COMMAND_ROUTER_CLIENT_SECRET = os.environ.get(
    "OAUTH_COMMAND_ROUTER_CLIENT_SECRET", "command-router-test-secret"
)
_DESKTOP_CLIENT_ID = os.environ.get("OAUTH_DESKTOP_CLIENT_ID", "desktop-test")
_DESKTOP_CLIENT_SECRET = os.environ.get("OAUTH_DESKTOP_CLIENT_SECRET", "desktop-test-secret")


# ===========================================================================
# 1. Token Issuance (/oauth/token)
# ===========================================================================


class TestOAuthTokenEndpoint:
    async def test_client_credentials_returns_token(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "Bearer"
        assert data["expires_in"] == 900
        assert "scope" in data

    async def test_returned_token_is_valid_jwt(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        # Decode using the settings object (same secret the server used)
        from uniclaw.main import settings as app_settings

        actual_secret = app_settings.get_oauth_jwt_secret()
        payload = jwt.decode(
            token, actual_secret, algorithms=["HS256"], audience="uniclaw-api", issuer="uniclaw"
        )
        assert payload["sub"] == _CLIENT_ID
        assert "scopes" in payload
        assert payload["exp"] > time.time()

    async def test_wrong_grant_type_returns_400(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "code": "some-code",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "unsupported_grant_type"

    async def test_wrong_secret_returns_401(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": "totally-wrong-secret",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_client"

    async def test_unknown_client_returns_401(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "nonexistent-client",
                "client_secret": "any-secret",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_client"

    async def test_restricted_scope_granted_to_alexa(self, app_client):
        """Alexa client should only get vehicles:read and vehicles:write scopes."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _ALEXA_CLIENT_ID,
                "client_secret": _ALEXA_CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        granted = set(resp.json()["scope"].split())
        assert "vehicles:read" in granted
        assert "vehicles:write" in granted
        # Alexa should NOT get providers:write
        assert "providers:write" not in granted

    async def test_zeroclaw_is_read_only(self, app_client):
        """ZeroClaw gets read scopes only; writes belong to command-router."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        granted = set(resp.json()["scope"].split())
        assert granted == {"vehicles:read", "providers:read"}

    async def test_zeroclaw_write_scope_request_returns_400(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "scope": "vehicles:write",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_scope"

    async def test_invalid_scope_request_returns_400(self, app_client):
        """Requesting a scope the client doesn't have should be rejected."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _ALEXA_CLIENT_ID,
                "client_secret": _ALEXA_CLIENT_SECRET,
                "scope": "providers:write",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_scope"

    async def test_subset_scope_request_honored(self, app_client):
        """Requesting a subset of allowed scopes should return only those scopes."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "scope": "vehicles:read",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["scope"] == "vehicles:read"


# ===========================================================================
# 2. JWT Token Access (using token on protected endpoints)
# ===========================================================================


class TestJwtTokenAccess:
    async def _get_token(self, app_client, client_id=_CLIENT_ID, secret=_CLIENT_SECRET, scope=""):
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
        }
        if scope:
            data["scope"] = scope
        resp = await app_client.post("/oauth/token", data=data)
        return resp.json()["access_token"]

    async def test_jwt_token_accesses_vehicles_endpoint(self, app_client):
        token = await self._get_token(app_client)
        resp = await app_client.get("/vehicles", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_expired_jwt_returns_401(self, app_client):
        # Manually craft an expired token
        payload = {
            "sub": _CLIENT_ID,
            "scopes": ["vehicles:read"],
            "iat": int(time.time()) - 7200,
            "exp": int(time.time()) - 3600,
        }
        expired_token = jwt.encode(payload, _JWT_SECRET, algorithm="HS256")
        resp = await app_client.get(
            "/vehicles", headers={"Authorization": f"Bearer {expired_token}"}
        )
        assert resp.status_code == 401

    async def test_tampered_jwt_returns_401(self, app_client):
        token = await self._get_token(app_client)
        # Corrupt the signature
        tampered = token[:-5] + "XXXXX"
        resp = await app_client.get("/vehicles", headers={"Authorization": f"Bearer {tampered}"})
        assert resp.status_code == 401

    async def test_read_only_token_rejected_on_write_endpoint(self, app_client):
        token = await self._get_token(app_client, scope="vehicles:read")
        resp = await app_client.post(
            "/vehicles/TEST123/lock",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403

    async def test_command_router_write_token_reaches_write_endpoint(self, app_client):
        token = await self._get_token(
            app_client,
            client_id=_COMMAND_ROUTER_CLIENT_ID,
            secret=_COMMAND_ROUTER_CLIENT_SECRET,
            scope="vehicles:write",
        )
        resp = await app_client.post(
            "/vehicles/TEST123/lock",
            headers={"Authorization": f"Bearer {token}"},
        )
        # 412 means scope passed and the confirmation-token gate was reached.
        assert resp.status_code != 403

    async def test_providers_read_scope_allows_list(self, app_client):
        token = await self._get_token(app_client, scope="providers:read")
        resp = await app_client.get("/providers", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_vehicles_read_scope_denied_on_provider_endpoints(self, app_client):
        token = await self._get_token(app_client, scope="vehicles:read")
        resp = await app_client.get("/providers", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403


# ===========================================================================
# 3. OAuth2 Module Unit Tests
# ===========================================================================


class TestOAuthModule:
    def test_create_and_verify_access_token(self):
        from uniclaw.oauth import create_access_token, verify_access_token

        token = create_access_token(
            client_id="test-client",
            scopes=["vehicles:read", "vehicles:write"],
            jwt_secret=_JWT_SECRET,
        )
        payload = verify_access_token(token, _JWT_SECRET)
        assert payload.client_id == "test-client"
        assert "vehicles:read" in payload.scopes
        assert "vehicles:write" in payload.scopes

    def test_expired_token_raises(self):
        from uniclaw.oauth import create_access_token, verify_access_token

        token = create_access_token(
            client_id="test-client",
            scopes=["vehicles:read"],
            jwt_secret=_JWT_SECRET,
            expires_in=-1,  # already expired
        )
        with pytest.raises(jwt.ExpiredSignatureError):
            verify_access_token(token, _JWT_SECRET)

    def test_wrong_secret_raises(self):
        from uniclaw.oauth import create_access_token, verify_access_token

        token = create_access_token("c", ["vehicles:read"], _JWT_SECRET)
        with pytest.raises(jwt.InvalidTokenError):
            verify_access_token(token, "wrong-secret")

    def test_bcrypt_verify_correct(self):
        from uniclaw.oauth import ClientRegistry, OAuthClient, hash_secret

        registry = ClientRegistry()
        client = OAuthClient(
            client_id="testc",
            client_secret_hash=hash_secret("my-secret"),
            name="Test",
        )
        registry.register(client)
        assert registry.verify_secret(client, "my-secret") is True
        assert registry.verify_secret(client, "wrong-secret") is False

    def test_has_scope_helper(self):
        from uniclaw.oauth import TokenPayload, has_scope

        payload = TokenPayload(client_id="c", scopes=["vehicles:read"], exp=9999999999)
        assert has_scope(payload, "vehicles:read") is True
        assert has_scope(payload, "vehicles:write") is False

    def test_build_client_registry_skips_empty(self):
        from unittest.mock import MagicMock

        from uniclaw.oauth import build_client_registry

        settings = MagicMock()
        settings.get_oauth_zeroclaw_client_id.return_value = ""
        settings.get_oauth_zeroclaw_client_secret.return_value = ""
        settings.get_oauth_alexa_client_id.return_value = "alexa"
        settings.get_oauth_alexa_client_secret.return_value = "secret"
        settings.get_oauth_google_home_client_id.return_value = ""
        settings.get_oauth_google_home_client_secret.return_value = ""
        settings.get_oauth_command_router_client_id.return_value = ""
        settings.get_oauth_command_router_client_secret.return_value = ""
        settings.get_oauth_desktop_client_id.return_value = ""
        settings.get_oauth_desktop_client_secret.return_value = ""

        registry = build_client_registry(settings)
        assert registry.get("alexa") is not None
        assert registry.get("zeroclaw") is None
        assert registry.get("") is None  # desktop was skipped (empty id)

    def test_build_client_registry_registers_command_router(self):
        from unittest.mock import MagicMock

        from uniclaw.oauth import build_client_registry

        settings = MagicMock()
        settings.get_oauth_zeroclaw_client_id.return_value = ""
        settings.get_oauth_zeroclaw_client_secret.return_value = ""
        settings.get_oauth_alexa_client_id.return_value = ""
        settings.get_oauth_alexa_client_secret.return_value = ""
        settings.get_oauth_google_home_client_id.return_value = ""
        settings.get_oauth_google_home_client_secret.return_value = ""
        settings.get_oauth_command_router_client_id.return_value = "cmd-router"
        settings.get_oauth_command_router_client_secret.return_value = "cr-secret"
        settings.get_oauth_desktop_client_id.return_value = ""
        settings.get_oauth_desktop_client_secret.return_value = ""

        registry = build_client_registry(settings)
        assert registry.get("cmd-router") is not None
        assert registry.get("cmd-router").name == "Command Router"

    def test_build_client_registry_command_router_scopes(self):
        from unittest.mock import MagicMock

        from uniclaw.oauth import build_client_registry

        settings = MagicMock()
        settings.get_oauth_zeroclaw_client_id.return_value = ""
        settings.get_oauth_zeroclaw_client_secret.return_value = ""
        settings.get_oauth_alexa_client_id.return_value = ""
        settings.get_oauth_alexa_client_secret.return_value = ""
        settings.get_oauth_google_home_client_id.return_value = ""
        settings.get_oauth_google_home_client_secret.return_value = ""
        settings.get_oauth_command_router_client_id.return_value = "cmd-router"
        settings.get_oauth_command_router_client_secret.return_value = "cr-secret"
        settings.get_oauth_desktop_client_id.return_value = ""
        settings.get_oauth_desktop_client_secret.return_value = ""

        registry = build_client_registry(settings)
        client = registry.get("cmd-router")
        assert client.scopes == ["vehicles:read", "vehicles:write"]

    def test_build_client_registry_skips_command_router_when_empty(self):
        from unittest.mock import MagicMock

        from uniclaw.oauth import build_client_registry

        settings = MagicMock()
        settings.get_oauth_zeroclaw_client_id.return_value = ""
        settings.get_oauth_zeroclaw_client_secret.return_value = ""
        settings.get_oauth_alexa_client_id.return_value = ""
        settings.get_oauth_alexa_client_secret.return_value = ""
        settings.get_oauth_google_home_client_id.return_value = ""
        settings.get_oauth_google_home_client_secret.return_value = ""
        settings.get_oauth_command_router_client_id.return_value = ""
        settings.get_oauth_command_router_client_secret.return_value = ""
        settings.get_oauth_desktop_client_id.return_value = ""
        settings.get_oauth_desktop_client_secret.return_value = ""

        registry = build_client_registry(settings)
        assert registry.get("cmd-router") is None
        assert registry.get("") is None

    def test_build_client_registry_registers_desktop(self):
        from unittest.mock import MagicMock

        from uniclaw.oauth import build_client_registry

        settings = MagicMock()
        settings.get_oauth_zeroclaw_client_id.return_value = ""
        settings.get_oauth_zeroclaw_client_secret.return_value = ""
        settings.get_oauth_alexa_client_id.return_value = ""
        settings.get_oauth_alexa_client_secret.return_value = ""
        settings.get_oauth_google_home_client_id.return_value = ""
        settings.get_oauth_google_home_client_secret.return_value = ""
        settings.get_oauth_command_router_client_id.return_value = ""
        settings.get_oauth_command_router_client_secret.return_value = ""
        settings.get_oauth_desktop_client_id.return_value = "desktop-app"
        settings.get_oauth_desktop_client_secret.return_value = "desk-secret"

        registry = build_client_registry(settings)
        assert registry.get("desktop-app") is not None
        assert registry.get("desktop-app").name == "Desktop App"


# ===========================================================================
# 5. Desktop OAuth2 Client
# ===========================================================================


class TestDesktopOAuthClient:
    """Desktop app OAuth2 client — full scope access, token issuance."""

    async def test_desktop_client_credentials_returns_token(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": _DESKTOP_CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "Bearer"
        assert data["expires_in"] == 900

    async def test_desktop_client_gets_all_scopes(self, app_client):
        """Desktop client should get all scopes."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": _DESKTOP_CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        granted = set(resp.json()["scope"].split())
        assert "vehicles:read" in granted
        assert "vehicles:write" in granted
        assert "providers:read" in granted
        assert "providers:write" in granted

    async def test_desktop_token_accesses_vehicles(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": _DESKTOP_CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        resp = await app_client.get("/vehicles", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_desktop_token_accesses_providers(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": _DESKTOP_CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        resp = await app_client.get("/providers", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_desktop_token_allows_write_operations(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": _DESKTOP_CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        resp = await app_client.post(
            "/vehicles/TEST123/lock",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code != 403

    async def test_desktop_wrong_secret_returns_401(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _DESKTOP_CLIENT_ID,
                "client_secret": "wrong-desktop-secret",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_client"


# ===========================================================================
# 6. Command Router OAuth2 Client
# ===========================================================================


class TestCommandRouterOAuthClient:
    """Command Router OAuth2 client — vehicles:read/write scopes only."""

    async def test_command_router_credentials_returns_token(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": _COMMAND_ROUTER_CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "Bearer"
        assert data["expires_in"] == 900

    async def test_command_router_gets_vehicle_scopes_only(self, app_client):
        """Command Router should get vehicles:read and vehicles:write but not providers scopes."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": _COMMAND_ROUTER_CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        granted = set(resp.json()["scope"].split())
        assert "vehicles:read" in granted
        assert "vehicles:write" in granted
        assert "providers:read" not in granted
        assert "providers:write" not in granted

    async def test_command_router_token_accesses_vehicles(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": _COMMAND_ROUTER_CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        resp = await app_client.get("/vehicles", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_command_router_token_denied_on_providers(self, app_client):
        """Command Router token should be denied on provider endpoints."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": _COMMAND_ROUTER_CLIENT_SECRET,
            },
        )
        token = resp.json()["access_token"]
        resp = await app_client.get("/providers", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403

    async def test_command_router_wrong_secret_returns_401(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": "wrong-command-router-secret",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_client"

    async def test_command_router_invalid_scope_request_returns_400(self, app_client):
        """Requesting providers:write scope should be rejected for command router."""
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _COMMAND_ROUTER_CLIENT_ID,
                "client_secret": _COMMAND_ROUTER_CLIENT_SECRET,
                "scope": "providers:write",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_scope"


# ===========================================================================
# 7. Provider OAuth2 Consent Flow
# ===========================================================================


class TestProviderOAuth2Flow:
    async def test_authorize_on_non_oauth2_provider_returns_400(self, app_client):
        resp = await app_client.get("/providers/kia/auth/oauth/authorize", headers=AUTH_HEADER)
        assert resp.status_code == 400

    async def test_callback_on_non_oauth2_provider_returns_400(self, app_client):
        resp = await app_client.post(
            "/providers/kia/auth/oauth/callback",
            headers=WRITE_AUTH_HEADER,
            json={"code": "some-code"},
        )
        assert resp.status_code == 400

    async def test_oauth_token_endpoint_requires_form_content_type(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        # JSON body is not acceptable for OAuth2 token endpoint — must be form-encoded
        assert resp.status_code in (400, 422)


# ===========================================================================
# Token revocation (jti claim + /oauth/revoke)
# ===========================================================================


def _decode(token: str) -> dict:
    return jwt.decode(
        token, _JWT_SECRET, algorithms=["HS256"], audience="uniclaw-api", issuer="uniclaw"
    )


class TestTokenRevocation:
    async def _issue(self, app_client, client_id, client_secret):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        assert resp.status_code == 200
        return resp.json()["access_token"]

    async def test_issued_token_carries_jti(self, app_client):
        token = await self._issue(app_client, _CLIENT_ID, _CLIENT_SECRET)
        payload = _decode(token)
        assert payload.get("jti")
        assert len(payload["jti"]) >= 16

    async def test_two_tokens_have_distinct_jti(self, app_client):
        t1 = await self._issue(app_client, _CLIENT_ID, _CLIENT_SECRET)
        t2 = await self._issue(app_client, _CLIENT_ID, _CLIENT_SECRET)
        assert _decode(t1)["jti"] != _decode(t2)["jti"]

    async def test_revoke_requires_auth(self, app_client):
        resp = await app_client.post("/oauth/revoke", json={"jti": "abc"})
        assert resp.status_code == 401

    async def test_revoke_requires_jti_or_client(self, app_client):
        resp = await app_client.post("/oauth/revoke", headers=WRITE_AUTH_HEADER, json={})
        assert resp.status_code == 400

    async def test_revoked_jti_rejected_on_protected_route(self, app_client):
        token = await self._issue(app_client, _DESKTOP_CLIENT_ID, _DESKTOP_CLIENT_SECRET)
        header = {"Authorization": f"Bearer {token}"}
        assert (await app_client.get("/vehicles", headers=header)).status_code == 200

        jti = _decode(token)["jti"]
        rev = await app_client.post("/oauth/revoke", headers=WRITE_AUTH_HEADER, json={"jti": jti})
        assert rev.status_code == 200
        assert (await app_client.get("/vehicles", headers=header)).status_code == 401

    async def test_revoke_client_invalidates_existing_tokens(self, app_client):
        token = await self._issue(app_client, _DESKTOP_CLIENT_ID, _DESKTOP_CLIENT_SECRET)
        header = {"Authorization": f"Bearer {token}"}
        assert (await app_client.get("/vehicles", headers=header)).status_code == 200

        rev = await app_client.post(
            "/oauth/revoke",
            headers=WRITE_AUTH_HEADER,
            json={"client_id": _DESKTOP_CLIENT_ID},
        )
        assert rev.status_code == 200
        assert (await app_client.get("/vehicles", headers=header)).status_code == 401


class TestTokenExpiry:
    async def test_issued_token_lifetime_is_15_minutes(self, app_client):
        resp = await app_client.post(
            "/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        payload = _decode(resp.json()["access_token"])
        assert payload["exp"] - payload["iat"] == 900

    def test_create_access_token_honors_expires_in(self):
        from uniclaw.oauth import create_access_token

        token = create_access_token("c", ["vehicles:read"], _JWT_SECRET, expires_in=120)
        payload = _decode(token)
        assert payload["exp"] - payload["iat"] == 120
