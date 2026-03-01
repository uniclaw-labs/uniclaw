"""Vehicle API Service — FastAPI wrapper around vehicle provider APIs."""

import asyncio
import hmac
import re

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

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
from .provider import VehicleProvider
from providers import DemoProvider, KiaProvider  # others imported lazily at startup
from .registry import ProviderNotFoundError, VehicleNotFoundError, VehicleRegistry

configure_logging()
logger = get_logger(__name__)

settings = Settings()
registry: VehicleRegistry | None = None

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
    global registry
    registry = VehicleRegistry()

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


async def verify_token(request: Request) -> VehicleRegistry:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth_header[7:]
    if not hmac.compare_digest(token, settings.get_vehicle_api_token()):
        raise HTTPException(status_code=401, detail="Invalid bearer token")
    return registry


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


# ── Helpers ─────────────────────────────────────────────────────────


_VALID_VEHICLE_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")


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
    request: Request, reg: VehicleRegistry = Depends(verify_token)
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
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = await _get_provider(vehicle_id, reg)
    return await provider.get_vehicle_status(vehicle_id)


@app.post("/vehicles/{vehicle_id}/refresh")
@limiter.limit("10/minute")
async def vehicle_refresh(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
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
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.lock(vehicle_id)
    return {"status": "ok", "message": "Lock command sent"}


@app.post("/vehicles/{vehicle_id}/unlock")
@limiter.limit("10/minute")
async def vehicle_unlock(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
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
    reg: VehicleRegistry = Depends(verify_token),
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
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.stop_climate(vehicle_id)
    return {"status": "ok", "message": "Climate stopped"}


@app.post("/vehicles/{vehicle_id}/charge/start")
@limiter.limit("10/minute")
async def vehicle_charge_start(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = await _get_provider(vehicle_id, reg)
    await provider.start_charge(vehicle_id)
    return {"status": "ok", "message": "Charging started"}


@app.post("/vehicles/{vehicle_id}/charge/stop")
@limiter.limit("10/minute")
async def vehicle_charge_stop(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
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
    reg: VehicleRegistry = Depends(verify_token),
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
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = await _get_provider(vehicle_id, reg)
    finished = await provider.check_action_status(vehicle_id)
    return {"finished": finished}


# ── Provider Endpoints ──────────────────────────────────────────────


@app.get("/providers")
@limiter.limit("30/minute")
async def providers_list(
    request: Request, reg: VehicleRegistry = Depends(verify_token)
):
    return {"providers": reg.list_providers()}


@app.get("/providers/{provider_id}/auth/status")
@limiter.limit("30/minute")
async def provider_auth_status(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(verify_token)
):
    provider = reg.get_provider(provider_id)
    return provider.get_auth_status()


@app.post("/providers/{provider_id}/auth/login")
@limiter.limit("5/minute")
async def provider_auth_login(
    request: Request, provider_id: str, reg: VehicleRegistry = Depends(verify_token)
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
    reg: VehicleRegistry = Depends(verify_token),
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


# ── Entry Point ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "vehicle_service.main:app",
        host=settings.vehicle_service_host,
        port=settings.vehicle_service_port,
        reload=False,
    )
