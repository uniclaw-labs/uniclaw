"""Provider management and OAuth2 consent flow endpoints."""

import asyncio
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from ..deps import (
    _VALID_PROVIDER_ID,
    _providers_otp_dep,
    _providers_read_dep,
    _providers_write_dep,
    limiter,
)
from ..logging import get_logger
from ..models import OtpSubmit, ProviderRegistrationRequest, TeslaAuthRequest
from ..registry import ProviderNotFoundError, VehicleRegistry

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
    reg: VehicleRegistry = Depends(_providers_otp_dep()),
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


# ── Dynamic Provider Registration ──────────────────────────────────


@router.post("/providers/register")
@limiter.limit("5/minute")
async def register_provider(
    request: Request,
    body: ProviderRegistrationRequest,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Dynamically register and authenticate a provider with the given credentials.

    Used by SetupWizard to register providers like Tesla (Personal Account) that
    require browser-based OAuth2 authentication.
    """
    provider_type = body.provider_type
    credentials = body.credentials

    try:
        if provider_type == "tesla_personal":
            from providers.tesla.teslapy_adapter import TeslaPyProvider

            username = credentials.get("username", "")
            password = credentials.get("password", "")

            if not username or not password:
                raise HTTPException(
                    status_code=400, detail="Tesla credentials require username and password"
                )

            # Register the provider with credentials
            provider = TeslaPyProvider(username=username, password=password)
            reg.register_provider("tesla_personal", provider)

            # For Tesla Personal Account, we don't authenticate immediately here because:
            # 1. TeslaPy requires browser-based OAuth which won't work in headless Docker
            # 2. The credentials are already set on the provider instance
            # 3. When the app is fully running, the user can authenticate through the UI

            return {
                "status": "registered",
                "provider_id": "tesla_personal",
                "message": "Credentials saved. Full authentication will happen when app completes setup."
            }

        else:
            raise HTTPException(status_code=400, detail=f"Unknown provider type: {provider_type}")

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Provider registration failed for %s: %s", provider_type, e)
        raise HTTPException(status_code=500, detail="Provider registration failed — see server logs") from e


@router.post("/providers/tesla_personal/auth/authenticate")
@limiter.limit("5/minute")
async def authenticate_tesla(
    request: Request,
    body: TeslaAuthRequest | None = None,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Trigger Tesla Personal (TeslaPy) authentication.

    This endpoint attempts to authenticate the Tesla Personal provider.
    TeslaPy's OAuth2 flow requires browser interaction, so it will fail
    in headless environments (Docker). Use this endpoint from the desktop
    app where browser access is available.
    """
    settings = request.app.state.settings

    try:
        from pathlib import Path

        try:
            provider = reg.get_provider("tesla_personal")
        except ProviderNotFoundError:
            from providers.tesla.teslapy_adapter import TeslaPyProvider

            bootstrap_username = ""
            try:
                bootstrap_username = (settings.get_tesla_username() or "").strip()
            except Exception:
                bootstrap_username = ""

            if not bootstrap_username:
                cache_dir = Path.home() / ".teslapy"
                cache_files = sorted(cache_dir.glob("*.json")) if cache_dir.exists() else []
                if cache_files:
                    bootstrap_username = cache_files[0].stem

            if not bootstrap_username:
                bootstrap_username = "desktop@uniclaw.local"

            bootstrap_password = ""
            try:
                bootstrap_password = settings.get_tesla_password() or ""
            except Exception:
                bootstrap_password = ""

            provider = TeslaPyProvider(username=bootstrap_username, password=bootstrap_password)
            reg.register_provider("tesla_personal", provider)
            logger.info(
                "Auto-registered tesla_personal provider for clean-start auth flow (username=%s)",
                bootstrap_username,
            )

        logger.info("Triggering Tesla Personal authentication...")
        force_oauth = bool(body.force_oauth) if body else False

        def _fresh_tesla_authorization_url() -> str:
            try:
                return provider.get_oauth_authorization_url()
            except Exception:
                from pathlib import Path

                username = str(getattr(provider, "username", "") or "").strip()
                if username:
                    cache_file = Path.home() / ".teslapy" / f"{username}.json"
                    cache_file.unlink(missing_ok=True)
                try:
                    provider.invalidate()
                except Exception:
                    pass
                return provider.get_oauth_authorization_url()

        def _force_login_prompt(authorization_url: str) -> str:
            parts = urlsplit(authorization_url)
            query = dict(parse_qsl(parts.query, keep_blank_values=True))
            query["prompt"] = "login"
            query["max_age"] = "0"
            return urlunsplit(
                (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
            )

        try:
            # Callback submission flow: desktop app pastes full callback URL
            if body and body.callback_url:
                try:
                    success = await provider.complete_oauth_callback(body.callback_url)
                except Exception as callback_error:
                    callback_error_text = str(callback_error).lower()
                    if "mismatching_state" in callback_error_text or "csrf" in callback_error_text:
                        logger.warning(
                            "Tesla OAuth callback state mismatch detected; issuing fresh authorization URL"
                        )
                        authorization_url = provider.get_oauth_authorization_url()
                        return {
                            "status": "oauth_required",
                            "message": (
                                "Tesla OAuth session expired or callback state mismatched. "
                                "Please retry sign-in with the fresh authorization URL."
                            ),
                            "authorization_url": authorization_url,
                            "provider_id": "tesla_personal",
                        }
                    raise

                if success:
                    logger.info("Tesla Personal OAuth callback exchange successful")
                    await reg.discover_vehicles("tesla_personal")
                    return {
                        "status": "authenticated",
                        "message": "Tesla authentication successful",
                        "provider_id": "tesla_personal"
                    }

            # Optional explicit re-auth flow
            if force_oauth:
                authorization_url = _force_login_prompt(_fresh_tesla_authorization_url())
                return {
                    "status": "oauth_required",
                    "message": "Open authorization_url in browser, sign in to Tesla, then submit the full callback URL.",
                    "authorization_url": authorization_url,
                    "provider_id": "tesla_personal",
                }

            # Default flow: reuse existing cached token/session when available
            success = await provider.authenticate()

            if success:
                logger.info("Tesla Personal authentication successful")
                await reg.discover_vehicles("tesla_personal")
                return {
                    "status": "authenticated",
                    "message": "Tesla authentication successful",
                    "provider_id": "tesla_personal",
                }

            error_msg = provider.login_error or "Authentication failed"
            if "EOF when reading a line" in error_msg or "browser-based authentication" in error_msg:
                authorization_url = provider.get_oauth_authorization_url()
                return {
                    "status": "oauth_required",
                    "message": "Open authorization_url in browser, sign in to Tesla, then submit the full callback URL.",
                    "authorization_url": authorization_url,
                    "provider_id": "tesla_personal",
                }

            logger.warning("Tesla authentication failed: %s", error_msg)
            raise HTTPException(status_code=401, detail=error_msg)

        except EOFError:
            # In headless environment, TeslaPy can't open a browser
            # Check if we already have a cached token from a previous auth
            cache_file = Path.home() / ".teslapy" / f"{provider.username}.json"

            if cache_file.exists():
                logger.info("Found cached Tesla token, attempting with cache...")
                success = await provider.authenticate()
                if success:
                    logger.info("Tesla authenticated using cached token")
                    await reg.discover_vehicles("tesla_personal")
                    return {
                        "status": "authenticated",
                        "message": "Tesla authenticated using cached token",
                        "provider_id": "tesla_personal"
                    }

            # No cached token available
            logger.warning("Tesla OAuth requires browser - no cached token found")
            raise HTTPException(
                status_code=503,
                detail="Tesla OAuth2 authentication requires browser interaction. "
                       "To authenticate: 1) Run 'python -m teslapy --username <email>' locally to complete OAuth, "
                       "2) The token will be cached in ~/.teslapy/, 3) Then authentication will work in the app."
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Tesla authentication error: %s", e)
        raise HTTPException(status_code=500, detail="Authentication failed — see server logs") from e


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
    state = secrets.token_urlsafe(32)
    async with request.app.state.oauth_states_lock:
        oauth_states = request.app.state.oauth_states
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
    async with request.app.state.oauth_states_lock:
        stored = request.app.state.oauth_states.pop(state, None)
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
