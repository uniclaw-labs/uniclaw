"""Vehicle API Service — FastAPI wrapper around vehicle provider APIs."""

import asyncio
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from providers import DemoProvider, KiaProvider  # others imported lazily at startup

from .audit import AuditLog
from .channel_oauth import build_channel_oauth_registry
from .config import Settings
from .confirmations import ConfirmationStore
from .deps import limiter
from .errors import (
    ActionAlreadyInProgressError,
    AuthError,
    RateError,
    VehicleApiError,
)
from .logging import configure_logging, get_logger
from .notify import build_write_notifier
from .oauth import build_client_registry
from .policy import PolicyEngine
from .registry import ProviderNotFoundError, VehicleNotFoundError, VehicleRegistry
from .revocation import RevocationStore
from .routes.channels import router as channels_router
from .routes.health import router as health_router
from .routes.oauth import router as oauth_router
from .routes.providers import router as providers_router
from .routes.vehicles import router as vehicles_router
from .routes.webauthn import router as webauthn_router

configure_logging()
logger = get_logger(__name__)

settings = Settings()
registry: VehicleRegistry | None = None

# OAuth2 state: built at startup once OAuth2 settings are confirmed available
_oauth_client_registry = None

# Channel OAuth2 registry
_channel_oauth_registry = None

# Path for persisting channel OAuth2 tokens (same dir as vehicle session)
_DATA_DIR = Path(os.environ.get("TOKEN_PERSIST_PATH", "./vehicle_session.json")).parent
_CHANNEL_TOKENS_PATH = _DATA_DIR / "channel_tokens.env"
_TESLA_TOKEN_CACHE_PATH = _DATA_DIR / "fleet_tokens.json"

app = FastAPI(
    title="Vehicle API Service",
    version="0.2.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Allow the Tauri desktop webview to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "tauri://localhost",  # macOS production
        "https://tauri.localhost",  # Windows / Linux production
        "http://localhost:1420",  # Tauri dev server
    ],
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'none'"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Cache-Control"] = "no-store"
    return response


# Include routers
app.include_router(health_router)
app.include_router(vehicles_router)
app.include_router(providers_router)
app.include_router(oauth_router)
app.include_router(channels_router)
app.include_router(webauthn_router)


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

    # Publish shared state to app.state for route handlers
    app.state.settings = settings
    app.state.registry = registry
    app.state.oauth_client_registry = _oauth_client_registry
    app.state.revocation_store = RevocationStore()
    app.state.confirmation_store = ConfirmationStore()
    app.state.policy_engine = PolicyEngine.from_env(dict(os.environ))
    app.state.audit_log = AuditLog(settings.audit_log_path)
    app.state.write_notifier = build_write_notifier(dict(os.environ))
    app.state.oauth_states = {}
    app.state.oauth_states_lock = asyncio.Lock()
    app.state.channel_oauth_registry = _channel_oauth_registry
    app.state.channel_oauth_states = {}
    app.state.channel_oauth_states_lock = asyncio.Lock()
    app.state.tesla_fleet_oauth_states = {}
    app.state.tesla_fleet_oauth_states_lock = asyncio.Lock()
    app.state.channel_tokens_path = _CHANNEL_TOKENS_PATH
    app.state.tesla_token_cache_path = str(_TESLA_TOKEN_CACHE_PATH)

    # ── Kia Connect USA ─────────────────────────────────────────
    kia_username = settings.get_kia_username()
    if kia_username:
        from uniclaw.crypto import load_key as _load_key

        _key_path = settings.secrets_key_path
        try:
            _enc_key: bytes | None = _load_key(_key_path)
        except Exception:
            _enc_key = None
        kia = KiaProvider(
            username=kia_username,
            password=settings.get_password(),
            token_path=settings.token_persist_path,
            otp_notify=settings.get_kia_otp_notify_type(),
            vehicle_id_filter=settings.get_kia_vehicle_id(),
            encryption_key=_enc_key,
        )
        registry.register_provider("kia", kia)

    # ── BMW ─────────────────────────────────────────────────────
    bmw_username = settings.get_bmw_username()
    if bmw_username:
        from providers.bmw.adapter import BmwProvider

        registry.register_provider(
            "bmw",
            BmwProvider(
                username=bmw_username,
                password=settings.get_bmw_password(),
                region=settings.bmw_region,
            ),
        )

    # ── Tesla ───────────────────────────────────────────────────
    # Fleet API (Business accounts — official)
    tesla_token = settings.get_tesla_access_token()
    tesla_refresh_token = settings.get_tesla_refresh_token()
    tesla_client_id = settings.get_tesla_client_id()
    tesla_client_secret = settings.get_tesla_client_secret()
    if tesla_token or (tesla_client_id and tesla_client_secret):
        from providers.tesla.adapter import TeslaProvider

        registry.register_provider(
            "tesla_fleet",
            TeslaProvider(
                access_token=tesla_token,
                refresh_token=tesla_refresh_token,
                client_id=tesla_client_id,
                client_secret=tesla_client_secret,
                fleet_region=settings.tesla_fleet_region,
                fleet_domain=settings.tesla_fleet_domain,
                token_cache_path=str(_TESLA_TOKEN_CACHE_PATH),
            ),
        )

    # Personal Account (TeslaPy — reverse-engineered)
    # TeslaPy uses cached tokens from local OAuth2 authentication (~/.teslapy/)
    # Only register if TESLA_USERNAME is configured — this prevents a stale
    # ~/.teslapy/ cache from silently re-enabling the provider after credentials
    # have been removed.
    from pathlib import Path

    tesla_username = settings.get_tesla_username()
    teslapy_cache_dir = Path.home() / ".teslapy"
    tesla_registered = False
    if tesla_username and teslapy_cache_dir.exists():
        # Find first .json file (username.json) in .teslapy directory
        cache_files = list(teslapy_cache_dir.glob("*.json"))
        if cache_files:
            cached_email = cache_files[0].stem  # filename without .json
            from providers.tesla.teslapy_adapter import TeslaPyProvider

            registry.register_provider(
                "tesla_personal",
                TeslaPyProvider(
                    username=cached_email,
                    password="",  # Not needed when token is cached
                ),
            )
            tesla_registered = True

    # Fallback: check environment variables when no cache-based provider was registered
    if not tesla_registered and tesla_username:
        from providers.tesla.teslapy_adapter import TeslaPyProvider

        registry.register_provider(
            "tesla_personal",
            TeslaPyProvider(
                username=tesla_username,
                password=settings.get_tesla_password(),
            ),
        )

    # ── Hyundai / Kia / Genesis (Extended) ──────────────────────
    hyundai_kia_username = settings.get_hyundai_kia_username()
    if hyundai_kia_username:
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        registry.register_provider(
            "hyundai_kia",
            HyundaiKiaProvider(
                username=hyundai_kia_username,
                password=settings.get_hyundai_kia_password(),
                brand=settings.hyundai_kia_brand,
                region=settings.hyundai_kia_region,
                pin=settings.get_hyundai_kia_pin(),
            ),
        )

    # ── Renault ─────────────────────────────────────────────────
    renault_username = settings.get_renault_username()
    if renault_username:
        from providers.renault.adapter import RenaultProvider

        registry.register_provider(
            "renault",
            RenaultProvider(
                username=renault_username,
                password=settings.get_renault_password(),
                locale=settings.renault_locale,
                account_id=settings.renault_account_id or None,
            ),
        )

    # ── Subaru ──────────────────────────────────────────────────
    subaru_username = settings.get_subaru_username()
    if subaru_username:
        from providers.subaru.adapter import SubaruProvider

        registry.register_provider(
            "subaru",
            SubaruProvider(
                username=subaru_username,
                password=settings.get_subaru_password(),
                device_id=settings.subaru_device_id,
                pin=settings.get_subaru_pin(),
                device_name=settings.subaru_device_name,
            ),
        )

    # ── Volkswagen ──────────────────────────────────────────────
    volkswagen_username = settings.get_volkswagen_username()
    if volkswagen_username:
        from providers.volkswagen.adapter import VolkswagenProvider

        registry.register_provider(
            "volkswagen",
            VolkswagenProvider(
                username=volkswagen_username,
                password=settings.get_volkswagen_password(),
            ),
        )

    # ── Mazda ───────────────────────────────────────────────────
    mazda_email = settings.get_mazda_email()
    if mazda_email:
        from providers.mazda.adapter import MazdaProvider

        registry.register_provider(
            "mazda",
            MazdaProvider(
                email=mazda_email,
                password=settings.get_mazda_password(),
                region=settings.mazda_region,
            ),
        )

    # ── Porsche ─────────────────────────────────────────────────
    porsche_username = settings.get_porsche_username()
    if porsche_username:
        from providers.porsche.adapter import PorscheProvider

        registry.register_provider(
            "porsche",
            PorscheProvider(
                username=porsche_username,
                password=settings.get_porsche_password(),
            ),
        )

    # ── Skoda ───────────────────────────────────────────────────
    skoda_username = settings.get_skoda_username()
    if skoda_username:
        from providers.skoda.adapter import SkodaProvider

        registry.register_provider(
            "skoda",
            SkodaProvider(
                username=skoda_username,
                password=settings.get_skoda_password(),
            ),
        )

    # ── Jaguar / Land Rover ─────────────────────────────────────
    jlr_username = settings.get_jlr_username()
    if jlr_username:
        from providers.jlr.adapter import JlrProvider

        registry.register_provider(
            "jlr",
            JlrProvider(
                username=jlr_username,
                password=settings.get_jlr_password(),
            ),
        )

    # ── Audi ────────────────────────────────────────────────────
    audi_username = settings.get_audi_username()
    if audi_username:
        from providers.audi.adapter import AudiProvider

        registry.register_provider(
            "audi",
            AudiProvider(
                username=audi_username,
                password=settings.get_audi_password(),
                country=settings.audi_country,
                spin=settings.get_audi_spin(),
            ),
        )

    # ── Ford ────────────────────────────────────────────────────
    ford_username = settings.get_ford_username()
    if ford_username:
        from providers.ford.adapter import FordProvider

        registry.register_provider(
            "ford",
            FordProvider(
                username=ford_username,
                password=settings.get_ford_password(),
            ),
        )

    # ── Chevrolet / GM (OnStar) ─────────────────────────────────
    onstar_username = settings.get_onstar_username()
    if onstar_username:
        from providers.onstar.adapter import OnStarProvider

        registry.register_provider(
            "onstar",
            OnStarProvider(
                username=onstar_username,
                password=settings.get_onstar_password(),
                pin=settings.get_onstar_pin(),
            ),
        )

    # ── Mercedes-Benz ───────────────────────────────────────────
    if settings.mercedes_client_id:
        from providers.mercedes.adapter import MercedesProvider

        registry.register_provider(
            "mercedes",
            MercedesProvider(
                client_id=settings.mercedes_client_id,
                client_secret=settings.get_mercedes_client_secret(),
                access_token=settings.get_mercedes_access_token(),
                refresh_token=settings.get_mercedes_refresh_token(),
            ),
        )

    # ── Volvo ───────────────────────────────────────────────────
    volvo_username = settings.get_volvo_username()
    if volvo_username:
        from providers.volvo.adapter import VolvoProvider

        registry.register_provider(
            "volvo",
            VolvoProvider(
                username=volvo_username,
                password=settings.get_volvo_password(),
                vcc_api_key=settings.get_volvo_vcc_api_key(),
            ),
        )

    # ── Polestar ────────────────────────────────────────────────
    polestar_username = settings.get_polestar_username()
    if polestar_username:
        from providers.polestar.adapter import PolestarProvider

        registry.register_provider(
            "polestar",
            PolestarProvider(
                username=polestar_username,
                password=settings.get_polestar_password(),
            ),
        )

    # ── Toyota ──────────────────────────────────────────────────
    toyota_username = settings.get_toyota_username()
    if toyota_username:
        from providers.toyota.adapter import ToyotaProvider

        registry.register_provider(
            "toyota",
            ToyotaProvider(
                username=toyota_username,
                password=settings.get_toyota_password(),
                region=settings.toyota_region,
            ),
        )

    # ── Nissan ──────────────────────────────────────────────────
    nissan_username = settings.get_nissan_username()
    if nissan_username:
        from providers.nissan.adapter import NissanProvider

        registry.register_provider(
            "nissan",
            NissanProvider(
                username=nissan_username,
                password=settings.get_nissan_password(),
                region=settings.nissan_region,
            ),
        )

    # ── Honda ───────────────────────────────────────────────────
    honda_username = settings.get_honda_username()
    if honda_username:
        from providers.honda.adapter import HondaProvider

        registry.register_provider(
            "honda",
            HondaProvider(
                username=honda_username,
                password=settings.get_honda_password(),
                region=settings.honda_region,
            ),
        )

    # ── Stellantis ──────────────────────────────────────────────
    stellantis_username = settings.get_stellantis_username()
    if stellantis_username:
        from providers.stellantis.adapter import StellantisProvider

        registry.register_provider(
            "stellantis",
            StellantisProvider(
                username=stellantis_username,
                password=settings.get_stellantis_password(),
                brand=settings.stellantis_brand,
            ),
        )

    # ── Rivian ──────────────────────────────────────────────────
    rivian_username = settings.get_rivian_username()
    if rivian_username:
        from providers.rivian.adapter import RivianProvider

        registry.register_provider(
            "rivian",
            RivianProvider(
                username=rivian_username,
                password=settings.get_rivian_password(),
            ),
        )

    # ── CUPRA ───────────────────────────────────────────────────
    cupra_username = settings.get_cupra_username()
    if cupra_username:
        from providers.cupra.adapter import CupraProvider

        registry.register_provider(
            "cupra",
            CupraProvider(
                username=cupra_username,
                password=settings.get_cupra_password(),
                client_id=settings.cupra_client_id
                or "3c756d46-f1ba-4d78-9f9a-cff0d5292d51@apps_vw-dilab_com",
            ),
        )

    # ── SEAT ────────────────────────────────────────────────────
    seat_username = settings.get_seat_username()
    if seat_username:
        from providers.seat.adapter import SeatProvider

        registry.register_provider(
            "seat",
            SeatProvider(
                username=seat_username,
                password=settings.get_seat_password(),
            ),
        )

    # ── Lucid ───────────────────────────────────────────────────
    lucid_username = settings.get_lucid_username()
    if lucid_username:
        from providers.lucid.adapter import LucidProvider

        registry.register_provider(
            "lucid",
            LucidProvider(
                username=lucid_username,
                password=settings.get_lucid_password(),
            ),
        )

    # ── BYD ─────────────────────────────────────────────────────
    byd_username = settings.get_byd_username()
    if byd_username:
        from providers.byd.adapter import BydProvider

        registry.register_provider(
            "byd",
            BydProvider(
                username=byd_username,
                password=settings.get_byd_password(),
                app_key=settings.byd_app_key,
                app_secret=settings.get_byd_app_secret(),
            ),
        )

    # ── NIO ─────────────────────────────────────────────────────
    nio_username = settings.get_nio_username()
    if nio_username:
        from providers.nio.adapter import NioProvider

        registry.register_provider(
            "nio",
            NioProvider(
                username=nio_username,
                password=settings.get_nio_password(),
                client_id=settings.nio_client_id,
                client_secret=settings.get_nio_client_secret(),
            ),
        )

    # ── XPeng ───────────────────────────────────────────────────
    xpeng_username = settings.get_xpeng_username()
    if xpeng_username:
        from providers.xpeng.adapter import XpengProvider

        registry.register_provider(
            "xpeng",
            XpengProvider(
                username=xpeng_username,
                password=settings.get_xpeng_password(),
                client_id=settings.xpeng_client_id,
                client_secret=settings.get_xpeng_client_secret(),
            ),
        )

    # ── Demo ────────────────────────────────────────────────────
    if settings.demo_enabled:
        registry.register_provider("demo", DemoProvider())

    app.state._background_auth_task = asyncio.create_task(_background_auth())


async def _background_auth():
    try:
        await registry.authenticate_all()
    except Exception as e:
        logger.error("Background authentication failed: %s", e)


@app.on_event("shutdown")
async def shutdown():
    if registry:
        await registry.close_all()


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
async def handle_action_in_progress(request: Request, exc: ActionAlreadyInProgressError):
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
async def handle_provider_not_found(request: Request, exc: ProviderNotFoundError):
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


# ── Entry Point ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "uniclaw.main:app",
        host=settings.vehicle_service_host,
        port=settings.vehicle_service_port,
        reload=False,
    )
