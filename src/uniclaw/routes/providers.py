"""Provider management and OAuth2 consent flow endpoints."""

import asyncio
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from ..deps import _VALID_PROVIDER_ID, _providers_read_dep, _providers_write_dep, limiter
from ..logging import get_logger
from ..models import OtpSubmit
from ..registry import VehicleRegistry

logger = get_logger(__name__)

router = APIRouter(tags=["providers"])


def _validate_provider_id(provider_id: str) -> None:
    if not _VALID_PROVIDER_ID.match(provider_id):
        raise HTTPException(status_code=400, detail="Invalid provider ID format")


@router.get("/providers")
@limiter.limit("30/minute")
async def providers_list(
    request: Request, reg: VehicleRegistry = Depends(_providers_read_dep())
):
    return {"providers": reg.list_providers()}


@router.get("/providers/{provider_id}/auth/status")
@limiter.limit("30/minute")
async def provider_auth_status(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(_providers_read_dep())
):
    _validate_provider_id(provider_id)
    provider = reg.get_provider(provider_id)
    return provider.get_auth_status()


@router.post("/providers/{provider_id}/auth/login")
@limiter.limit("5/minute")
async def provider_auth_login(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(_providers_write_dep())
):
    _validate_provider_id(provider_id)
    provider = reg.get_provider(provider_id)
    success = await provider.authenticate()
    if success:
        # Discover vehicles after successful auth
        await reg.discover_vehicles(provider_id)
        return {"status": "authenticated"}
    if provider.otp_pending:
        return {
            "status": "otp_pending",
            "otp_destination": provider.otp_destination,
            "message": (
                f"OTP sent via {provider.otp_destination}. "
                f"Submit code to /providers/{provider_id}/auth/otp"
            ),
        }
    raise HTTPException(
        status_code=401, detail=provider.login_error or "Login failed"
    )


@router.post("/providers/{provider_id}/auth/otp")
@limiter.limit("5/minute")
async def provider_auth_otp(
    request: Request,
    provider_id: str,
    body: OtpSubmit,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    _validate_provider_id(provider_id)
    provider = reg.get_provider(provider_id)
    if not provider.otp_pending:
        raise HTTPException(status_code=400, detail="No OTP is pending")
    provider.submit_otp(body.code)
    # Poll for login completion — OTP verification + final auth may take a few seconds
    for _ in range(5):
        await asyncio.sleep(2)
        if provider.authenticated:
            await provider.start_keepalive()
            await reg.discover_vehicles(provider_id)
            return {
                "status": "authenticated",
                "message": "OTP verified, login complete",
            }
    return {"status": "processing", "message": "OTP submitted, login in progress"}


# ── Provider OAuth2 Consent Flow ──────────────────────────────────


@router.get("/providers/{provider_id}/auth/oauth/authorize")
@limiter.limit("5/minute")
async def provider_oauth_authorize(
    request: Request,
    provider_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return OAuth2 authorization URL for providers that support the consent flow (e.g. Mercedes)."""
    _validate_provider_id(provider_id)
    provider = reg.get_provider(provider_id)
    if not provider.supports_oauth2:
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{provider_id}' does not support OAuth2 authorization code flow",
        )
    # Generate a CSRF state token, store with 10-min expiry
    oauth_states = request.app.state.oauth_states
    state = secrets.token_urlsafe(32)
    oauth_states[state] = (provider_id, time.time() + 600)
    # Purge expired states and enforce hard cap to prevent memory exhaustion
    now = time.time()
    expired = [s for s, (_, exp) in oauth_states.items() if now > exp]
    for s in expired:
        del oauth_states[s]
    if len(oauth_states) > 100:
        oldest = sorted(oauth_states, key=lambda s: oauth_states[s][1])
        for s in oldest[: len(oauth_states) - 100]:
            del oauth_states[s]

    auth_url = provider.get_authorization_url(state=state)
    return {
        "provider_id": provider_id,
        "authorization_url": auth_url,
        "state": state,
        "instructions": (
            "Visit the authorization_url in your browser, authenticate, then "
            f"POST the returned 'code' to /providers/{provider_id}/auth/oauth/callback"
        ),
    }


@router.post("/providers/{provider_id}/auth/oauth/callback")
@limiter.limit("5/minute")
async def provider_oauth_callback(
    request: Request,
    provider_id: str,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Exchange an OAuth2 authorization code for provider tokens.

    Body: {"code": "<auth_code>", "state": "<state>"}
    """
    _validate_provider_id(provider_id)
    body = await request.json()
    code = body.get("code", "").strip()
    state = body.get("state", "").strip()

    if not code:
        raise HTTPException(status_code=400, detail="Missing 'code' in request body")
    if not state:
        raise HTTPException(status_code=400, detail="Missing 'state' in request body (CSRF protection)")

    # Validate state token (CSRF protection)
    oauth_states = request.app.state.oauth_states
    stored = oauth_states.pop(state, None)
    if stored is None or time.time() > stored[1]:
        raise HTTPException(status_code=400, detail="Invalid or expired state token")
    if stored[0] != provider_id:
        raise HTTPException(status_code=400, detail="State token does not match provider")

    provider = reg.get_provider(provider_id)
    if not provider.supports_oauth2:
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{provider_id}' does not support OAuth2 code exchange",
        )

    try:
        success = await provider.exchange_auth_code(code)
    except NotImplementedError:
        raise HTTPException(
            status_code=400, detail="This provider does not support OAuth2 code exchange"
        ) from None
    except Exception as e:
        logger.error("OAuth2 code exchange failed for '%s': %s", provider_id, e)
        raise HTTPException(status_code=502, detail="OAuth2 code exchange failed — see server logs") from e

    if not success:
        raise HTTPException(status_code=401, detail="OAuth2 code exchange failed — check the code and try again")

    await reg.discover_vehicles(provider_id)
    return {"status": "authenticated", "provider_id": provider_id}
