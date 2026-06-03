"""Tests for write-audit integration in auth dependencies."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from uniclaw.deps import _require_scope
from uniclaw.oauth import TokenPayload


@pytest.mark.asyncio
class TestRequireScopeAudit:
    async def test_jwt_write_scope_appends_audit_event(self, monkeypatch):
        req = MagicMock()
        req.headers = {"authorization": "Bearer jwt-token"}
        req.method = "POST"
        req.url.path = "/vehicles/veh-1/lock"

        mock_settings = MagicMock()
        mock_settings.get_vehicle_api_token.return_value = "legacy-token"
        mock_settings.get_oauth_jwt_secret.return_value = "jwt-secret"

        audit_log = MagicMock()
        notifier = MagicMock()
        req.app.state = SimpleNamespace(
            settings=mock_settings,
            registry=MagicMock(),
            oauth_client_registry=object(),
            revocation_store=None,
            audit_log=audit_log,
            write_notifier=notifier,
        )

        monkeypatch.setattr(
            "uniclaw.deps.verify_access_token",
            lambda token, secret, revocation: TokenPayload(
                client_id="desktop-test",
                scopes=["vehicles:write"],
                exp=9999999999,
                jti="jti-1",
                iat=1,
            ),
        )

        result = await _require_scope(req, "vehicles:write")

        assert result is req.app.state.registry
        audit_log.append_event.assert_called_once_with(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/veh-1/lock",
            token_type="oauth",
        )
        notifier.notify.assert_called_once()

    async def test_jwt_read_scope_does_not_append_audit_event(self, monkeypatch):
        req = MagicMock()
        req.headers = {"authorization": "Bearer jwt-token"}
        req.method = "GET"
        req.url.path = "/vehicles"

        mock_settings = MagicMock()
        mock_settings.get_vehicle_api_token.return_value = "legacy-token"
        mock_settings.get_oauth_jwt_secret.return_value = "jwt-secret"

        audit_log = MagicMock()
        req.app.state = SimpleNamespace(
            settings=mock_settings,
            registry=MagicMock(),
            oauth_client_registry=object(),
            revocation_store=None,
            audit_log=audit_log,
        )

        monkeypatch.setattr(
            "uniclaw.deps.verify_access_token",
            lambda token, secret, revocation: TokenPayload(
                client_id="desktop-test",
                scopes=["vehicles:read"],
                exp=9999999999,
                jti="jti-2",
                iat=1,
            ),
        )

        await _require_scope(req, "vehicles:read")
        audit_log.append_event.assert_not_called()

    async def test_write_scope_without_audit_log_does_not_fail(self, monkeypatch):
        req = MagicMock()
        req.headers = {"authorization": "Bearer jwt-token"}
        req.method = "POST"
        req.url.path = "/vehicles/veh-1/unlock"

        mock_settings = MagicMock()
        mock_settings.get_vehicle_api_token.return_value = "legacy-token"
        mock_settings.get_oauth_jwt_secret.return_value = "jwt-secret"

        req.app.state = SimpleNamespace(
            settings=mock_settings,
            registry=MagicMock(),
            oauth_client_registry=object(),
            revocation_store=None,
        )

        monkeypatch.setattr(
            "uniclaw.deps.verify_access_token",
            lambda token, secret, revocation: TokenPayload(
                client_id="desktop-test",
                scopes=["vehicles:write"],
                exp=9999999999,
                jti="jti-3",
                iat=1,
            ),
        )

        result = await _require_scope(req, "vehicles:write")
        assert result is req.app.state.registry
