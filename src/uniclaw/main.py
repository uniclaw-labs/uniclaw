"""Vehicle API Service — FastAPI wrapper around vehicle provider APIs."""

import asyncio
import hmac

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
from providers import DemoProvider, KiaProvider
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

    # Register Kia provider if configured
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

    # Register demo provider if enabled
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


async def _get_provider(
    vehicle_id: str, reg: VehicleRegistry,
) -> VehicleProvider:
    """Resolve provider for a vehicle and ensure it's authenticated."""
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
