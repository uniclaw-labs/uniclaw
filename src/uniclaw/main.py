"""Vehicle API Service — FastAPI wrapper around vehicle provider APIs."""

import asyncio
import hmac
import os
import re
import secrets
import time
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .channel_oauth import ChannelOAuthRegistry, build_channel_oauth_registry
from .config import Settings
from .errors import (
    ActionAlreadyInProgressError,
    AuthError,
    VehicleApiError,
    OtpTimeout,
    RateError,
)
from .logging import configure_logging, get_logger
from .models import ChargeLimitsRequest, ClimateStartRequest, OtpSubmit
from .oauth import TokenPayload, build_client_registry, create_access_token, verify_access_token
from .provider import VehicleProvider
from providers import DemoProvider, KiaProvider  # others imported lazily at startup
from .registry import ProviderNotFoundError, VehicleNotFoundError, VehicleRegistry

configure_logging()
logger = get_logger(__name__)

settings = Settings()
registry: VehicleRegistry | None = None

# OAuth2 state: built at startup once OAuth2 settings are confirmed available
_oauth_client_registry = None
# In-memory store for OAuth2 provider authorization state tokens (10-min TTL)
_oauth_states: dict[str, tuple[str, float]] = {}  # state → (provider_id, expires_at)

# Channel OAuth2 registry and state storage
_channel_oauth_registry: ChannelOAuthRegistry | None = None
_channel_oauth_states: dict[str, tuple[str, float]] = {}  # state → (channel_id, expires_at)

# Path for persisting channel OAuth2 tokens (same dir as vehicle session)
_CHANNEL_TOKENS_PATH = (
    Path(os.environ.get("TOKEN_PERSIST_PATH", "./vehicle_session.json")).parent
    / "channel_tokens.env"
)

limiter = Limiter(key_func=get_remote_address)
app = FastAPI(
    title="Vehicle API Service",
    version="0.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# ── Startup / Shutdown ──────────────────────────────────────────────


@app.on_event("startup")
async def startup():
    global registry, _oauth_client_registry, _channel_oauth_registry
    registry = VehicleRegistry()

    # Initialize OAuth2 client registry (only if JWT secret is configured)
    try:
        jwt_secret = settings.get_oauth_jwt_secret()
        if jwt_secret:
            _oauth_client_registry = build_client_registry(settings)
            logger.info("OAuth2 authorization server initialized")
    except Exception as e:
        logger.warning("OAuth2 not configured (no OAUTH_JWT_SECRET): %s", e)

    # Initialize channel OAuth2 registry
    _channel_oauth_registry = build_channel_oauth_registry(settings)
    configured = _channel_oauth_registry.all_channel_ids()
    if configured:
        logger.info("Channel OAuth2 configured for: %s", ", ".join(configured))

    # ── Kia Connect USA ─────────────────────────────────────────
    kia_username = settings.get_kia_username()
    if kia_username:
        kia = KiaProvider(
            username=kia_username,
            password=settings.get_password(),
            token_path=settings.token_persist_path,
            otp_notify=settings.get_kia_otp_notify_type(),
            vehicle_id_filter=settings.get_kia_vehicle_id(),
        )
        registry.register_provider("kia", kia)

    # ── BMW ─────────────────────────────────────────────────────
    if settings.bmw_username:
        from providers.bmw.adapter import BmwProvider
        registry.register_provider("bmw", BmwProvider(
            username=settings.bmw_username,
            password=settings.get_bmw_password(),
            region=settings.bmw_region,
        ))

    # ── Tesla ───────────────────────────────────────────────────
    tesla_token = settings.get_tesla_access_token()
    if tesla_token:
        from providers.tesla.adapter import TeslaProvider
        registry.register_provider("tesla", TeslaProvider(
            access_token=tesla_token,
        ))

    # ── Hyundai / Kia / Genesis (Extended) ──────────────────────
    if settings.hyundai_kia_username:
        from providers.hyundai_kia.adapter import HyundaiKiaProvider
        registry.register_provider("hyundai_kia", HyundaiKiaProvider(
            username=settings.hyundai_kia_username,
            password=settings.get_hyundai_kia_password(),
            brand=settings.hyundai_kia_brand,
            region=settings.hyundai_kia_region,
            pin=settings.get_hyundai_kia_pin(),
        ))

    # ── Renault ─────────────────────────────────────────────────
    if settings.renault_username:
        from providers.renault.adapter import RenaultProvider
        registry.register_provider("renault", RenaultProvider(
            username=settings.renault_username,
            password=settings.get_renault_password(),
            locale=settings.renault_locale,
            account_id=settings.renault_account_id or None,
        ))

    # ── Subaru ──────────────────────────────────────────────────
    if settings.subaru_username:
        from providers.subaru.adapter import SubaruProvider
        registry.register_provider("subaru", SubaruProvider(
            username=settings.subaru_username,
            password=settings.get_subaru_password(),
            device_id=settings.subaru_device_id,
            pin=settings.get_subaru_pin(),
            device_name=settings.subaru_device_name,
        ))

    # ── Volkswagen ──────────────────────────────────────────────
    if settings.volkswagen_username:
        from providers.volkswagen.adapter import VolkswagenProvider
        registry.register_provider("volkswagen", VolkswagenProvider(
            username=settings.volkswagen_username,
            password=settings.get_volkswagen_password(),
        ))

    # ── Mazda ───────────────────────────────────────────────────
    if settings.mazda_email:
        from providers.mazda.adapter import MazdaProvider
        registry.register_provider("mazda", MazdaProvider(
            email=settings.mazda_email,
            password=settings.get_mazda_password(),
            region=settings.mazda_region,
        ))

    # ── Porsche ─────────────────────────────────────────────────
    if settings.porsche_username:
        from providers.porsche.adapter import PorscheProvider
        registry.register_provider("porsche", PorscheProvider(
            username=settings.porsche_username,
            password=settings.get_porsche_password(),
        ))

    # ── Skoda ───────────────────────────────────────────────────
    if settings.skoda_username:
        from providers.skoda.adapter import SkodaProvider
        registry.register_provider("skoda", SkodaProvider(
            username=settings.skoda_username,
            password=settings.get_skoda_password(),
        ))

    # ── Jaguar / Land Rover ─────────────────────────────────────
    if settings.jlr_username:
        from providers.jlr.adapter import JlrProvider
        registry.register_provider("jlr", JlrProvider(
            username=settings.jlr_username,
            password=settings.get_jlr_password(),
        ))

    # ── Audi ────────────────────────────────────────────────────
    if settings.audi_username:
        from providers.audi.adapter import AudiProvider
        registry.register_provider("audi", AudiProvider(
            username=settings.audi_username,
            password=settings.get_audi_password(),
            country=settings.audi_country,
            spin=settings.get_audi_spin(),
        ))

    # ── Ford ────────────────────────────────────────────────────
    if settings.ford_username:
        from providers.ford.adapter import FordProvider
        registry.register_provider("ford", FordProvider(
            username=settings.ford_username,
            password=settings.get_ford_password(),
        ))

    # ── Chevrolet / GM (OnStar) ─────────────────────────────────
    if settings.onstar_username:
        from providers.onstar.adapter import OnStarProvider
        registry.register_provider("onstar", OnStarProvider(
            username=settings.onstar_username,
            password=settings.get_onstar_password(),
            pin=settings.get_onstar_pin(),
        ))

    # ── Mercedes-Benz ───────────────────────────────────────────
    if settings.mercedes_client_id:
        from providers.mercedes.adapter import MercedesProvider
        registry.register_provider("mercedes", MercedesProvider(
            client_id=settings.mercedes_client_id,
            client_secret=settings.get_mercedes_client_secret(),
            access_token=settings.get_mercedes_access_token(),
            refresh_token=settings.get_mercedes_refresh_token(),
        ))

    # ── Volvo ───────────────────────────────────────────────────
    if settings.volvo_username:
        from providers.volvo.adapter import VolvoProvider
        registry.register_provider("volvo", VolvoProvider(
            username=settings.volvo_username,
            password=settings.get_volvo_password(),
            vcc_api_key=settings.volvo_vcc_api_key,
        ))

    # ── Polestar ────────────────────────────────────────────────
    if settings.polestar_username:
        from providers.polestar.adapter import PolestarProvider
        registry.register_provider("polestar", PolestarProvider(
            username=settings.polestar_username,
            password=settings.get_polestar_password(),
        ))

    # ── Toyota ──────────────────────────────────────────────────
    if settings.toyota_username:
        from providers.toyota.adapter import ToyotaProvider
        registry.register_provider("toyota", ToyotaProvider(
            username=settings.toyota_username,
            password=settings.get_toyota_password(),
            region=settings.toyota_region,
        ))

    # ── Nissan ──────────────────────────────────────────────────
    if settings.nissan_username:
        from providers.nissan.adapter import NissanProvider
        registry.register_provider("nissan", NissanProvider(
            username=settings.nissan_username,
            password=settings.get_nissan_password(),
            region=settings.nissan_region,
        ))

    # ── Honda ───────────────────────────────────────────────────
    if settings.honda_username:
        from providers.honda.adapter import HondaProvider
        registry.register_provider("honda", HondaProvider(
            username=settings.honda_username,
            password=settings.get_honda_password(),
            region=settings.honda_region,
        ))

    # ── Stellantis ──────────────────────────────────────────────
    if settings.stellantis_username:
        from providers.stellantis.adapter import StellantisProvider
        registry.register_provider("stellantis", StellantisProvider(
            username=settings.stellantis_username,
            password=settings.get_stellantis_password(),
            brand=settings.stellantis_brand,
        ))

    # ── Rivian ──────────────────────────────────────────────────
    if settings.rivian_username:
        from providers.rivian.adapter import RivianProvider
        registry.register_provider("rivian", RivianProvider(
            username=settings.rivian_username,
            password=settings.get_rivian_password(),
        ))

    # ── CUPRA ───────────────────────────────────────────────────
    if settings.cupra_username:
        from providers.cupra.adapter import CupraProvider
        registry.register_provider("cupra", CupraProvider(
            username=settings.cupra_username,
            password=settings.get_cupra_password(),
        ))

    # ── SEAT ────────────────────────────────────────────────────
    if settings.seat_username:
        from providers.seat.adapter import SeatProvider
        registry.register_provider("seat", SeatProvider(
            username=settings.seat_username,
            password=settings.get_seat_password(),
        ))

    # ── Lucid ───────────────────────────────────────────────────
    if settings.lucid_username:
        from providers.lucid.adapter import LucidProvider
        registry.register_provider("lucid", LucidProvider(
            username=settings.lucid_username,
            password=settings.get_lucid_password(),
        ))

    # ── BYD ─────────────────────────────────────────────────────
    if settings.byd_username:
        from providers.byd.adapter import BydProvider
        registry.register_provider("byd", BydProvider(
            username=settings.byd_username,
            password=settings.get_byd_password(),
        ))

    # ── NIO ─────────────────────────────────────────────────────
    if settings.nio_username:
        from providers.nio.adapter import NioProvider
        registry.register_provider("nio", NioProvider(
            username=settings.nio_username,
            password=settings.get_nio_password(),
        ))

    # ── XPeng ───────────────────────────────────────────────────
    if settings.xpeng_username:
        from providers.xpeng.adapter import XpengProvider
        registry.register_provider("xpeng", XpengProvider(
            username=settings.xpeng_username,
            password=settings.get_xpeng_password(),
        ))

    # ── Demo ────────────────────────────────────────────────────
    if settings.demo_enabled:
        registry.register_provider("demo", DemoProvider())

    asyncio.create_task(_background_auth())


async def _background_auth():
    try:
        await registry.authenticate_all()
    except Exception as e:
        logger.error("Background authentication failed: %s", e)


@app.on_event("shutdown")
async def shutdown():
    if registry:
        await registry.close_all()


# ── Auth Dependency ─────────────────────────────────────────────────


def _extract_bearer(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    return auth_header[7:]


async def verify_token(request: Request) -> VehicleRegistry:
    """Verify bearer token — supports both OAuth2 JWT tokens and legacy static token."""
    token = _extract_bearer(request)

    # 1. Try legacy static token first (backward compat, constant-time compare)
    legacy_token = settings.get_vehicle_api_token()
    if legacy_token and hmac.compare_digest(token, legacy_token):
        return registry

    # 2. Try OAuth2 JWT token
    if _oauth_client_registry is not None:
        try:
            jwt_secret = settings.get_oauth_jwt_secret()
            verify_access_token(token, jwt_secret)
            return registry
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Access token expired")
        except jwt.InvalidTokenError:
            pass  # Fall through to 401

    raise HTTPException(status_code=401, detail="Invalid bearer token")


async def _require_scope(request: Request, scope: str) -> VehicleRegistry:
    """Verify bearer token and enforce a specific OAuth2 scope.

    Legacy static token holders have all scopes. JWT holders must have
    the requested scope explicitly.
    """
    token = _extract_bearer(request)

    # 1. Legacy static token → all scopes
    legacy_token = settings.get_vehicle_api_token()
    if legacy_token and hmac.compare_digest(token, legacy_token):
        return registry

    # 2. OAuth2 JWT → check scope
    if _oauth_client_registry is not None:
        try:
            jwt_secret = settings.get_oauth_jwt_secret()
            payload = verify_access_token(token, jwt_secret)
            if scope not in payload.scopes:
                raise HTTPException(
                    status_code=403,
                    detail=f"Insufficient scope — '{scope}' required",
                )
            return registry
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Access token expired")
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


# ── Error Handlers ──────────────────────────────────────────────────


@app.exception_handler(AuthError)
async def handle_auth_error(request: Request, exc: AuthError):
    return JSONResponse(
        status_code=401,
        content={
            "error": "auth_error",
            "message": str(exc),
            "hint": "Check /providers for auth status — OTP may be required",
        },
    )


@app.exception_handler(RateError)
async def handle_rate_error(request: Request, exc: RateError):
    return JSONResponse(
        status_code=429,
        content={
            "error": "rate_limited",
            "message": str(exc),
            "hint": "Vehicle API rate limit — wait and retry",
        },
    )


@app.exception_handler(ActionAlreadyInProgressError)
async def handle_action_in_progress(
    request: Request, exc: ActionAlreadyInProgressError
):
    return JSONResponse(
        status_code=409,
        content={
            "error": "action_in_progress",
            "message": str(exc),
            "hint": "A command is already running — wait for it to finish",
        },
    )


@app.exception_handler(VehicleNotFoundError)
async def handle_vehicle_not_found(request: Request, exc: VehicleNotFoundError):
    return JSONResponse(
        status_code=404,
        content={"error": "vehicle_not_found", "message": str(exc)},
    )


@app.exception_handler(ProviderNotFoundError)
async def handle_provider_not_found(
    request: Request, exc: ProviderNotFoundError
):
    return JSONResponse(
        status_code=404,
        content={"error": "provider_not_found", "message": str(exc)},
    )


@app.exception_handler(VehicleApiError)
async def handle_vehicle_error(request: Request, exc: VehicleApiError):
    return JSONResponse(
        status_code=502,
        content={"error": "vehicle_api_error", "message": str(exc)},
    )


# ── OAuth2 Token Endpoint ────────────────────────────────────────────


@app.post("/oauth/token")
@limiter.limit("10/minute")
async def oauth_token(
    request: Request,
    grant_type: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    scope: str = Form(default=""),
):
    """Issue an OAuth2 access token (Client Credentials Grant).

    Accepts: application/x-www-form-urlencoded
    Returns: standard OAuth2 token response
    """
    if grant_type != "client_credentials":
        return JSONResponse(
            status_code=400,
            content={"error": "unsupported_grant_type", "error_description": "Only client_credentials is supported"},
        )

    if _oauth_client_registry is None:
        return JSONResponse(
            status_code=503,
            content={"error": "server_error", "error_description": "OAuth2 not configured on this server"},
        )

    client = _oauth_client_registry.get(client_id)
    if client is None or not _oauth_client_registry.verify_secret(client, client_secret):
        return JSONResponse(
            status_code=401,
            content={"error": "invalid_client", "error_description": "Invalid client credentials"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Resolve requested scopes (default to all client scopes)
    if scope:
        requested = scope.split()
        invalid = [s for s in requested if s not in client.scopes]
        if invalid:
            return JSONResponse(
                status_code=400,
                content={"error": "invalid_scope", "error_description": f"Scope(s) not allowed: {' '.join(invalid)}"},
            )
        granted_scopes = requested
    else:
        granted_scopes = client.scopes

    try:
        jwt_secret = settings.get_oauth_jwt_secret()
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"error": "server_error", "error_description": "OAuth2 JWT secret not configured"},
        )

    from .oauth import TOKEN_EXPIRY_SECONDS
    token = create_access_token(client_id, granted_scopes, jwt_secret)
    logger.info("OAuth2 token issued to client '%s' with scopes: %s", client_id, granted_scopes)

    return JSONResponse(content={
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": TOKEN_EXPIRY_SECONDS,
        "scope": " ".join(granted_scopes),
    })


# ── Helpers ─────────────────────────────────────────────────────────


_VALID_VEHICLE_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")
_VALID_CHANNEL_ID = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


async def _get_provider(
    vehicle_id: str, reg: VehicleRegistry,
) -> VehicleProvider:
    """Resolve provider for a vehicle and ensure it's authenticated."""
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
    return provider


# ── Health ──────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "ok", "service": "vehicle-api"}


# ── Vehicle Endpoints ───────────────────────────────────────────────


@app.get("/vehicles")
@limiter.limit("30/minute")
async def vehicles_list(
    request: Request, reg: VehicleRegistry = Depends(_read_dep("vehicles:read"))
):
    return {
        "vehicles": [
            {
                "id": v.id,
                "name": v.name,
                "model": v.model,
                "year": v.year,
                "provider": v.provider_type,
            }
            for v in reg.list_vehicles()
        ]
    }


@app.get("/vehicles/{vehicle_id}/status")
@limiter.limit("30/minute")
async def vehicle_status(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_read_dep("vehicles:read"))
):
    provider = await _get_provider(vehicle_id, reg)
    return await provider.get_vehicle_status(vehicle_id)


@app.post("/vehicles/{vehicle_id}/refresh")
@limiter.limit("10/minute")
async def vehicle_refresh(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.refresh_vehicle_data(vehicle_id)
    return {
        "status": "ok",
        "message": "Vehicle data sync requested (may take 1-2 minutes)",
    }


@app.post("/vehicles/{vehicle_id}/lock")
@limiter.limit("10/minute")
async def vehicle_lock(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.lock(vehicle_id)
    return {"status": "ok", "message": "Lock command sent"}


@app.post("/vehicles/{vehicle_id}/unlock")
@limiter.limit("10/minute")
async def vehicle_unlock(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.unlock(vehicle_id)
    return {"status": "ok", "message": "Unlock command sent"}


@app.post("/vehicles/{vehicle_id}/climate/start")
@limiter.limit("10/minute")
async def vehicle_climate_start(
    request: Request,
    vehicle_id: str,
    body: ClimateStartRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.start_climate(
        vehicle_id=vehicle_id,
        temp=body.temp,
        defrost=body.defrost,
        heating=body.heating,
        duration=body.duration,
        steering_wheel_heat=body.steering_wheel_heat,
        driver_seat=body.driver_seat,
        passenger_seat=body.passenger_seat,
        left_rear_seat=body.left_rear_seat,
        right_rear_seat=body.right_rear_seat,
    )
    return {"status": "ok", "message": f"Climate started at {body.temp}\u00b0F"}


@app.post("/vehicles/{vehicle_id}/climate/stop")
@limiter.limit("10/minute")
async def vehicle_climate_stop(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.stop_climate(vehicle_id)
    return {"status": "ok", "message": "Climate stopped"}


@app.post("/vehicles/{vehicle_id}/charge/start")
@limiter.limit("10/minute")
async def vehicle_charge_start(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.start_charge(vehicle_id)
    return {"status": "ok", "message": "Charging started"}


@app.post("/vehicles/{vehicle_id}/charge/stop")
@limiter.limit("10/minute")
async def vehicle_charge_stop(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.stop_charge(vehicle_id)
    return {"status": "ok", "message": "Charging stopped"}


@app.post("/vehicles/{vehicle_id}/charge/limits")
@limiter.limit("10/minute")
async def vehicle_charge_limits(
    request: Request,
    vehicle_id: str,
    body: ChargeLimitsRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.set_charge_limits(
        vehicle_id=vehicle_id, ac=body.ac, dc=body.dc
    )
    return {
        "status": "ok",
        "message": f"Charge limits set \u2014 AC: {body.ac}%, DC: {body.dc}%",
    }


@app.get("/vehicles/{vehicle_id}/action/status")
@limiter.limit("30/minute")
async def vehicle_action_status(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_read_dep("vehicles:read"))
):
    provider = await _get_provider(vehicle_id, reg)
    finished = await provider.check_action_status(vehicle_id)
    return {"finished": finished}


# ── Provider Endpoints ──────────────────────────────────────────────


@app.get("/providers")
@limiter.limit("30/minute")
async def providers_list(
    request: Request, reg: VehicleRegistry = Depends(_providers_read_dep())
):
    return {"providers": reg.list_providers()}


@app.get("/providers/{provider_id}/auth/status")
@limiter.limit("30/minute")
async def provider_auth_status(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(_providers_read_dep())
):
    provider = reg.get_provider(provider_id)
    return provider.get_auth_status()


@app.post("/providers/{provider_id}/auth/login")
@limiter.limit("5/minute")
async def provider_auth_login(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(_providers_write_dep())
):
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


@app.post("/providers/{provider_id}/auth/otp")
@limiter.limit("5/minute")
async def provider_auth_otp(
    request: Request,
    provider_id: str,
    body: OtpSubmit,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    provider = reg.get_provider(provider_id)
    if not provider.otp_pending:
        raise HTTPException(status_code=400, detail="No OTP is pending")
    provider.submit_otp(body.code)
    # Give the login coroutine a moment to process the code
    await asyncio.sleep(2)
    if provider.authenticated:
        await provider.start_keepalive()
        await reg.discover_vehicles(provider_id)
        return {
            "status": "authenticated",
            "message": "OTP verified, login complete",
        }
    return {"status": "processing", "message": "OTP submitted, login in progress"}


# ── Provider OAuth2 Consent Flow Endpoints ───────────────────────────


@app.get("/providers/{provider_id}/auth/oauth/authorize")
@limiter.limit("5/minute")
async def provider_oauth_authorize(
    request: Request,
    provider_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return OAuth2 authorization URL for providers that support the consent flow (e.g. Mercedes)."""
    provider = reg.get_provider(provider_id)
    if not provider.supports_oauth2:
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{provider_id}' does not support OAuth2 authorization code flow",
        )
    # Generate a CSRF state token, store with 10-min expiry
    state = secrets.token_urlsafe(32)
    _oauth_states[state] = (provider_id, time.time() + 600)
    # Purge expired states
    expired = [s for s, (_, exp) in _oauth_states.items() if time.time() > exp]
    for s in expired:
        del _oauth_states[s]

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


@app.post("/providers/{provider_id}/auth/oauth/callback")
@limiter.limit("5/minute")
async def provider_oauth_callback(
    request: Request,
    provider_id: str,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Exchange an OAuth2 authorization code for provider tokens.

    Body: {"code": "<auth_code>", "state": "<state>"}
    """
    body = await request.json()
    code = body.get("code", "").strip()
    state = body.get("state", "").strip()

    if not code:
        raise HTTPException(status_code=400, detail="Missing 'code' in request body")

    # Validate state token (CSRF protection)
    if state:
        stored = _oauth_states.pop(state, None)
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
    except NotImplementedError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("OAuth2 code exchange failed for '%s': %s", provider_id, e)
        raise HTTPException(status_code=502, detail="OAuth2 code exchange failed — see server logs")

    if not success:
        raise HTTPException(status_code=401, detail="OAuth2 code exchange failed — check the code and try again")

    await reg.discover_vehicles(provider_id)
    return {"status": "authenticated", "provider_id": provider_id}


# ── Channel OAuth2 Endpoints ─────────────────────────────────────────


def _get_channel_redirect_uri(channel_id: str) -> str:
    base = settings.uniclaw_public_url.rstrip("/")
    return f"{base}/channels/{channel_id}/auth/oauth/callback"


def _write_channel_tokens(tokens: dict[str, str]) -> None:
    """Append or update channel token vars in channel_tokens.env."""
    import stat

    _CHANNEL_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Read existing lines, replace any keys that are being updated
    existing: list[str] = []
    if _CHANNEL_TOKENS_PATH.exists():
        existing = _CHANNEL_TOKENS_PATH.read_text().splitlines()
    updated_keys = set(tokens.keys())
    kept = [ln for ln in existing if not any(ln.startswith(f"export {k}=") for k in updated_keys)]
    new_lines = [f"export {k}={v}" for k, v in tokens.items()]
    _CHANNEL_TOKENS_PATH.write_text("\n".join(kept + new_lines) + "\n")
    # Group-readable (0o640) so zeroclaw user (same group) can source this file
    _CHANNEL_TOKENS_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP)


def _read_channel_tokens() -> dict[str, str]:
    """Read persisted channel token vars from channel_tokens.env."""
    if not _CHANNEL_TOKENS_PATH.exists():
        return {}
    result: dict[str, str] = {}
    for line in _CHANNEL_TOKENS_PATH.read_text().splitlines():
        line = line.strip()
        if line.startswith("export ") and "=" in line:
            _, rest = line.split(" ", 1)
            key, _, val = rest.partition("=")
            result[key.strip()] = val.strip()
    return result


@app.get("/channels/{channel_id}/auth/oauth/authorize")
@limiter.limit("5/minute")
async def channel_oauth_authorize(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return OAuth2 authorization URL for a messaging channel.

    Supports: slack, discord, whatsapp_business, lark.
    """
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    if _channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = _channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(
            status_code=404,
            detail=f"Channel '{channel_id}' is not configured or does not support OAuth2. "
                   "Set the required credentials (e.g. SLACK_CLIENT_ID) in your .env.",
        )

    redirect_uri = _get_channel_redirect_uri(channel_id)

    # Lark: credential verification only — no authorization URL
    if not channel.supports_code_exchange() or channel_id == "lark":
        try:
            channel.get_authorization_url(redirect_uri, "")
        except NotImplementedError as e:
            return {
                "channel_id": channel_id,
                "name": channel.name,
                "note": str(e),
                "next_step": (
                    f"POST /channels/{channel_id}/auth/oauth/callback with an empty body "
                    "to validate your credentials."
                ),
            }

    # Discord: invite URL only — no CSRF state needed
    if not channel.supports_code_exchange():
        auth_url = channel.get_authorization_url(redirect_uri, "")
        return {
            "channel_id": channel_id,
            "name": channel.name,
            "authorization_url": auth_url,
            "note": (
                "Open this URL to add the bot to your Discord server. "
                "The DISCORD_BOT_TOKEN must still be copied manually from "
                "https://discord.com/developers/applications and set in your .env."
            ),
        }

    # Slack / WhatsApp Business: full OAuth2 with CSRF state
    state = secrets.token_urlsafe(32)
    _channel_oauth_states[state] = (channel_id, time.time() + 600)
    # Purge expired states
    expired = [s for s, (_, exp) in _channel_oauth_states.items() if time.time() > exp]
    for s in expired:
        del _channel_oauth_states[s]

    auth_url = channel.get_authorization_url(redirect_uri, state)
    return {
        "channel_id": channel_id,
        "name": channel.name,
        "authorization_url": auth_url,
        "redirect_uri": redirect_uri,
        "state": state,
        "instructions": (
            f"1. Open authorization_url in your browser and authorize access.\n"
            f"2. You will be redirected to {redirect_uri}?code=...&state=...\n"
            f"3. If UniClaw is running locally, the callback is handled automatically.\n"
            f"4. After connecting, run: docker compose restart zeroclaw"
        ),
    }


@app.get("/channels/{channel_id}/auth/oauth/callback")
@limiter.limit("10/minute")
async def channel_oauth_callback_get(
    request: Request,
    channel_id: str,
    code: str = "",
    state: str = "",
    error: str = "",
):
    """Handle OAuth2 browser redirect callback (GET).

    This endpoint is called by the OAuth2 provider after the user authorizes.
    No authentication required — the CSRF state token provides security.
    """
    if error:
        raise HTTPException(status_code=400, detail=f"OAuth2 authorization denied: {error}")

    return await _process_channel_callback(channel_id, code, state)


@app.post("/channels/{channel_id}/auth/oauth/callback")
@limiter.limit("5/minute")
async def channel_oauth_callback_post(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Handle OAuth2 code exchange (POST — manual submission or Lark credential validation).

    Body: {"code": "<auth_code>", "state": "<state>"} (or empty for Lark)
    """
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    code = body.get("code", "").strip()
    state = body.get("state", "").strip()
    return await _process_channel_callback(channel_id, code, state)


async def _process_channel_callback(channel_id: str, code: str, state: str) -> dict:
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    """Shared logic for GET and POST channel OAuth2 callbacks."""
    if _channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = _channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail=f"Channel '{channel_id}' not configured")

    # Validate CSRF state (skip for Lark which has no state)
    if state:
        stored = _channel_oauth_states.pop(state, None)
        if stored is None or time.time() > stored[1]:
            raise HTTPException(status_code=400, detail="Invalid or expired state token")
        if stored[0] != channel_id:
            raise HTTPException(status_code=400, detail="State token does not match channel")
    elif channel.supports_code_exchange() and channel_id != "lark" and code:
        # State is optional but recommended — warn if missing
        logger.warning("Channel OAuth2 callback for '%s' received without state token", channel_id)

    redirect_uri = _get_channel_redirect_uri(channel_id)
    try:
        tokens = await channel.exchange_code(code, redirect_uri)
    except NotImplementedError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Channel OAuth2 exchange failed for '%s': %s", channel_id, e)
        raise HTTPException(status_code=502, detail="Channel OAuth2 exchange failed — see server logs")

    _write_channel_tokens(tokens)
    logger.info("Channel '%s' OAuth2 tokens stored", channel_id)

    return {
        "status": "connected",
        "channel_id": channel_id,
        "name": channel.name,
        "stored_vars": list(tokens.keys()),
        "next_step": "Restart ZeroClaw to activate: docker compose restart zeroclaw",
    }


@app.get("/channels/{channel_id}/auth/status")
@limiter.limit("30/minute")
async def channel_auth_status(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return the OAuth2 connection status for a channel."""
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    if _channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = _channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(
            status_code=404,
            detail=f"Channel '{channel_id}' is not configured. "
                   "Set the required credentials in your .env.",
        )

    existing = _read_channel_tokens()
    # Determine which env vars this channel would produce
    channel_vars = {
        "slack": ["SLACK_BOT_TOKEN", "ENABLE_SLACK"],
        "discord": ["DISCORD_BOT_TOKEN"],
        "whatsapp_business": ["WHATSAPP_BUSINESS_TOKEN", "ENABLE_WHATSAPP_BUSINESS"],
        "lark": ["ENABLE_LARK"],
    }
    expected_vars = channel_vars.get(channel_id, [])
    primary_var = expected_vars[0] if expected_vars else None
    connected = bool(primary_var and existing.get(primary_var))

    return {
        "channel_id": channel_id,
        "name": channel.name,
        "connected": connected,
        "token_vars": [v for v in expected_vars if existing.get(v)],
    }


# ── Entry Point ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "vehicle_service.main:app",
        host=settings.vehicle_service_host,
        port=settings.vehicle_service_port,
        reload=False,
    )
