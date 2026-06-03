"""Shared dependencies and helpers for route handlers."""

import hmac
import re
import time

import jwt
from fastapi import HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from .logging import get_logger
from .oauth import verify_access_token
from .provider import VehicleProvider
from .registry import VehicleRegistry

logger = get_logger(__name__)

limiter = Limiter(key_func=get_remote_address)

_VALID_VEHICLE_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")
_VALID_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
_VALID_CHANNEL_ID = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


def _append_write_audit(request: Request, *, actor: str, scope: str, token_type: str) -> None:
    """Best-effort write audit append; never blocks request flow."""
    state_dict = getattr(request.app.state, "__dict__", {})
    if "audit_log" not in state_dict:
        return
    audit_log = state_dict.get("audit_log")
    if audit_log is None:
        return
    try:
        audit_log.append_event(
            actor=actor,
            scope=scope,
            method=request.method,
            path=request.url.path,
            token_type=token_type,
        )
    except Exception as e:
        logger.warning("Failed to append write audit event: %s", e)

    if "write_notifier" not in state_dict:
        return
    notifier = state_dict.get("write_notifier")
    if notifier is None:
        return
    try:
        from .notify import WriteNotificationEvent

        notifier.notify(
            WriteNotificationEvent(
                actor=actor,
                scope=scope,
                method=request.method,
                path=request.url.path,
                token_type=token_type,
                ts=int(time.time()),
            )
        )
    except Exception as e:
        logger.warning("Failed to dispatch write notification: %s", e)


def _extract_bearer(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    return auth_header[7:]


async def verify_token(request: Request) -> VehicleRegistry:
    """Verify bearer token — supports both OAuth2 JWT tokens and legacy static token."""
    token = _extract_bearer(request)
    settings = request.app.state.settings
    registry = request.app.state.registry

    # 1. Try legacy static token first (backward compat, constant-time compare)
    legacy_token = settings.get_vehicle_api_token()
    if legacy_token and hmac.compare_digest(token, legacy_token):
        return registry

    # 2. Try OAuth2 JWT token
    if request.app.state.oauth_client_registry is not None:
        try:
            jwt_secret = settings.get_oauth_jwt_secret()
            revocation = getattr(request.app.state, "revocation_store", None)
            verify_access_token(token, jwt_secret, revocation)
            return registry
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Access token expired") from None
        except jwt.InvalidTokenError:
            pass  # Fall through to 401

    raise HTTPException(status_code=401, detail="Invalid bearer token")


async def _require_scope(request: Request, scope: str) -> VehicleRegistry:
    """Verify bearer token and enforce a specific OAuth2 scope.

    Legacy static token holders are restricted to read-only scopes.
    JWT holders must have the requested scope explicitly.
    """
    token = _extract_bearer(request)
    settings = request.app.state.settings
    registry = request.app.state.registry

    # 1. Legacy static token → read-only scopes only
    legacy_token = settings.get_vehicle_api_token()
    if legacy_token and hmac.compare_digest(token, legacy_token):
        if scope.endswith(":write"):
            raise HTTPException(
                status_code=403,
                detail=f"Legacy token does not grant write scope '{scope}'",
            )
        _append_write_audit(request, actor="legacy-static-token", scope=scope, token_type="legacy")
        return registry

    # 2. OAuth2 JWT → check scope
    if request.app.state.oauth_client_registry is not None:
        try:
            jwt_secret = settings.get_oauth_jwt_secret()
            revocation = getattr(request.app.state, "revocation_store", None)
            payload = verify_access_token(token, jwt_secret, revocation)
            if scope not in payload.scopes:
                raise HTTPException(
                    status_code=403,
                    detail=f"Insufficient scope — '{scope}' required",
                )
            if scope.endswith(":write"):
                _append_write_audit(
                    request,
                    actor=payload.client_id,
                    scope=scope,
                    token_type="oauth",
                )
            return registry
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Access token expired") from None
        except jwt.InvalidTokenError:
            pass

    raise HTTPException(status_code=401, detail="Invalid bearer token")


def _read_dep(scope: str = "vehicles:read"):
    async def dep(request: Request) -> VehicleRegistry:
        return await _require_scope(request, scope)

    return dep


def _write_dep(scope: str = "vehicles:write"):
    async def dep(request: Request) -> VehicleRegistry:
        return await _require_scope(request, scope)

    return dep


def _providers_read_dep():
    async def dep(request: Request) -> VehicleRegistry:
        return await _require_scope(request, "providers:read")

    return dep


def _providers_write_dep():
    async def dep(request: Request) -> VehicleRegistry:
        return await _require_scope(request, "providers:write")

    return dep


def _providers_otp_dep():
    """Allow legacy static token in addition to providers:write JWT.

    Used for two endpoint families with equivalent external security controls:
    - OTP submission: code arrives via the same trusted channel (Telegram/email)
      that issued it; endpoint is rate-limited to 5/minute.
    - Tesla Fleet OAuth callback: protected by PKCE state (CSRF) and
      code_verifier; requiring a JWT here would block the setup script
      (tesla_fleet_auth.py) which runs before Desktop OAuth creds exist.

    In both cases, legacy token holders who can already read vehicle state are
    trusted to complete their own auth.
    """

    async def dep(request: Request) -> VehicleRegistry:
        token = _extract_bearer(request)
        settings = request.app.state.settings
        registry = request.app.state.registry
        legacy_token = settings.get_vehicle_api_token()
        if legacy_token and hmac.compare_digest(token, legacy_token):
            _append_write_audit(
                request,
                actor="legacy-static-token",
                scope="providers:write",
                token_type="legacy",
            )
            return registry
        return await _require_scope(request, "providers:write")

    return dep


async def get_provider(
    vehicle_id: str,
    reg: VehicleRegistry,
) -> VehicleProvider:
    """Resolve provider for a vehicle and ensure it's authenticated.

    If the provider's session has expired (AuthError on first use), attempts
    a single refresh before giving up — keeps sessions alive without OTP.
    """
    if not vehicle_id or not _VALID_VEHICLE_ID.match(vehicle_id):
        raise HTTPException(status_code=400, detail="Invalid vehicle ID format")
    provider = reg.get_provider_for_vehicle(vehicle_id)
    if not provider.authenticated:
        success = await provider.authenticate()
        if not success:
            if provider.otp_pending:
                raise HTTPException(
                    status_code=401,
                    detail=(
                        f"OTP required — code sent via {provider.otp_destination}. "
                        f"Submit to /providers/{provider.provider_type}/auth/otp"
                    ),
                )
            raise HTTPException(status_code=401, detail="Not authenticated")
    # Ensure keepalive is running (may have been missed if OTP completed
    # after the initial 2-second poll in the OTP route)
    await provider.start_keepalive()
    return provider
