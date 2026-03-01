"""Vehicle API Service — FastAPI wrapper around vehicle provider APIs."""

import asyncio
import hmac
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .auth import AuthManager
from .config import Settings
from .errors import (
    ActionAlreadyInProgressError,
    AuthError,
    VehicleApiError,
    OtpTimeout,
    RateError,
)
from .kia_provider import SeatSetting
from .models import ChargeLimitsRequest, ClimateStartRequest, OtpSubmit

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

settings = Settings()
auth_manager: AuthManager | None = None

app = FastAPI(title="Vehicle API Service", version="0.1.0")


# ── Startup / Shutdown ──────────────────────────────────────────────


@app.on_event("startup")
async def startup():
    global auth_manager
    auth_manager = AuthManager(
        username=settings.kia_username,
        password=settings.get_password(),
        vehicle_id=settings.kia_vehicle_id,
        token_path=settings.token_persist_path,
        default_notify=settings.kia_otp_notify_type,
    )
    # Attempt login in background (may require OTP)
    asyncio.create_task(_background_login())


async def _background_login():
    try:
        await auth_manager.ensure_authenticated()
        if auth_manager.authenticated:
            logger.info("Background login succeeded")
            # Start the session keepalive loop
            asyncio.create_task(_session_keepalive())
        elif auth_manager.otp_pending:
            logger.info(
                "OTP required — waiting for code via /auth/otp endpoint"
            )
    except Exception as e:
        logger.error("Background login failed: %s", e)


REFRESH_INTERVAL_HOURS = 4


async def _session_keepalive():
    """Periodically refresh the session to prevent expiration."""
    while True:
        await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
        if not auth_manager:
            break
        logger.info("Running scheduled session refresh...")
        try:
            success = await auth_manager.refresh_session()
            if success:
                logger.info("Scheduled refresh succeeded — session extended")
            else:
                logger.warning("Scheduled refresh failed — session may expire")
        except Exception as e:
            logger.error("Scheduled refresh error: %s", e)


@app.on_event("shutdown")
async def shutdown():
    if auth_manager:
        await auth_manager.client.close()


# ── Auth Dependency ─────────────────────────────────────────────────


async def verify_token(request: Request):
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth_header[7:]
    if not hmac.compare_digest(token, settings.vehicle_api_token):
        raise HTTPException(status_code=401, detail="Invalid bearer token")
    return auth_manager


# ── Error Handlers ──────────────────────────────────────────────────


@app.exception_handler(AuthError)
async def handle_auth_error(request: Request, exc: AuthError):
    # Try to refresh before giving up
    logger.info("Auth error caught — attempting session refresh before invalidating")
    try:
        refreshed = await auth_manager.refresh_session()
        if refreshed:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "session_refreshed",
                    "message": "Session was expired but has been refreshed. Please retry your request.",
                },
            )
    except Exception:
        pass

    auth_manager.invalidate()
    return JSONResponse(
        status_code=401,
        content={
            "error": "auth_error",
            "message": str(exc),
            "hint": "Check /auth/status — OTP may be required",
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


@app.exception_handler(VehicleApiError)
async def handle_vehicle_error(request: Request, exc: VehicleApiError):
    return JSONResponse(
        status_code=502,
        content={"error": "vehicle_api_error", "message": str(exc)},
    )


# ── Health ──────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "ok", "service": "vehicle-api"}


# ── Auth Endpoints ──────────────────────────────────────────────────


@app.get("/auth/status")
async def auth_status(mgr: AuthManager = Depends(verify_token)):
    return mgr.get_status()


@app.post("/auth/login")
async def auth_login(mgr: AuthManager = Depends(verify_token)):
    """Trigger a login attempt. May initiate OTP flow."""
    success = await mgr.ensure_authenticated()
    if success:
        return {"status": "authenticated"}
    if mgr.otp_pending:
        return {
            "status": "otp_pending",
            "otp_destination": mgr.otp_destination,
            "message": f"OTP sent via {mgr.otp_destination}. Submit code to /auth/otp",
        }
    raise HTTPException(status_code=401, detail=mgr.login_error or "Login failed")


@app.post("/auth/otp")
async def auth_submit_otp(
    body: OtpSubmit, mgr: AuthManager = Depends(verify_token)
):
    """Submit an OTP code to complete authentication."""
    if not mgr.otp_pending:
        raise HTTPException(status_code=400, detail="No OTP is pending")
    mgr.submit_otp(body.code)
    # Give the login coroutine a moment to process the code
    await asyncio.sleep(2)
    if mgr.authenticated:
        # Start keepalive after successful OTP login
        asyncio.create_task(_session_keepalive())
        return {"status": "authenticated", "message": "OTP verified, login complete"}
    return {"status": "processing", "message": "OTP submitted, login in progress"}


# ── Vehicle Endpoints ───────────────────────────────────────────────


async def _require_auth(mgr: AuthManager) -> AuthManager:
    """Ensure authenticated before vehicle commands."""
    if not mgr.authenticated:
        success = await mgr.ensure_authenticated()
        if not success:
            if mgr.otp_pending:
                raise HTTPException(
                    status_code=401,
                    detail=f"OTP required — code sent via {mgr.otp_destination}. Submit to /auth/otp",
                )
            raise HTTPException(status_code=401, detail="Not authenticated")
    return mgr


@app.get("/vehicle/status")
async def vehicle_status(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    raw = await mgr.client.get_cached_vehicle_status(mgr.vehicle_id)

    # Parse the nested response into a flat, readable structure
    vs = _deep_get(raw, "lastVehicleInfo.vehicleStatusRpt.vehicleStatus", {})
    ev = vs.get("evStatus", {})
    loc = _deep_get(raw, "lastVehicleInfo.location.coord", {})
    climate = vs.get("climate", {})
    doors = vs.get("doorStatus", {})
    drv = _safe_list_get(ev.get("drvDistance", []), 0, {})
    range_info = drv.get("rangeByFuel", {})

    # Charge time remaining
    charge_times = ev.get("remainChargeTime", [])
    charge_minutes = None
    if charge_times:
        charge_minutes = _deep_get(charge_times[0], "timeInterval.value")

    # Charge limits
    target_soc = ev.get("targetSOC", [])
    ac_limit = dc_limit = None
    for soc in target_soc:
        if soc.get("plugType") == 0:
            dc_limit = soc.get("targetSOClevel")
        elif soc.get("plugType") == 1:
            ac_limit = soc.get("targetSOClevel")

    return {
        "battery_percent": ev.get("batteryStatus"),
        "is_charging": ev.get("batteryCharge"),
        "is_plugged_in": ev.get("batteryPlugin"),
        "battery_preconditioning": ev.get("batteryPrecondition"),
        "charge_remaining_minutes": charge_minutes,
        "charge_limits": {"ac": ac_limit, "dc": dc_limit},
        "ev_range_miles": _deep_get(range_info, "evModeRange.value"),
        "fuel_range_miles": _deep_get(range_info, "gasModeRange.value"),
        "total_range_miles": _deep_get(range_info, "totalAvailableRange.value"),
        "doors_locked": vs.get("doorLock"),
        "doors": {
            "front_left": doors.get("frontLeft"),
            "front_right": doors.get("frontRight"),
            "back_left": doors.get("backLeft"),
            "back_right": doors.get("backRight"),
            "trunk": doors.get("trunk"),
            "hood": doors.get("hood"),
        },
        "engine_on": vs.get("engine"),
        "climate_on": climate.get("airCtrl"),
        "climate_temp": _deep_get(climate, "airTemp.value"),
        "defrost_on": climate.get("defrost"),
        "location": {"lat": loc.get("lat"), "lon": loc.get("lon")},
        "odometer": _deep_get(
            raw, "vehicleConfig.vehicleDetail.vehicle.mileage"
        ),
        "battery_12v_percent": _deep_get(vs, "batteryStatus.stateOfCharge"),
        "tire_pressure_warning": _deep_get(vs, "tirePressure.all"),
        "low_fuel_light": vs.get("lowFuelLight"),
        "last_synced": _deep_get(vs, "syncDate.utc"),
    }


@app.post("/vehicle/refresh")
async def vehicle_refresh(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.request_vehicle_data_sync(mgr.vehicle_id)
    return {"status": "ok", "message": "Vehicle data sync requested (may take 1-2 minutes)"}


@app.post("/vehicle/lock")
async def vehicle_lock(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.lock(mgr.vehicle_id)
    return {"status": "ok", "message": "Lock command sent"}


@app.post("/vehicle/unlock")
async def vehicle_unlock(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.unlock(mgr.vehicle_id)
    return {"status": "ok", "message": "Unlock command sent"}


@app.post("/vehicle/climate/start")
async def vehicle_climate_start(
    body: ClimateStartRequest, mgr: AuthManager = Depends(verify_token)
):
    mgr = await _require_auth(mgr)
    await mgr.client.start_climate(
        vehicle_id=mgr.vehicle_id,
        set_temp=body.temp,
        defrost=body.defrost,
        climate=True,
        heating=body.heating,
        steering_wheel_heat=body.steering_wheel_heat,
        duration=body.duration,
        driver_seat=SeatSetting(body.driver_seat),
        passenger_seat=SeatSetting(body.passenger_seat),
        left_rear_seat=SeatSetting(body.left_rear_seat),
        right_rear_seat=SeatSetting(body.right_rear_seat),
    )
    return {"status": "ok", "message": f"Climate started at {body.temp}°F"}


@app.post("/vehicle/climate/stop")
async def vehicle_climate_stop(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.stop_climate(mgr.vehicle_id)
    return {"status": "ok", "message": "Climate stopped"}


@app.post("/vehicle/charge/start")
async def vehicle_charge_start(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.start_charge(mgr.vehicle_id)
    return {"status": "ok", "message": "Charging started"}


@app.post("/vehicle/charge/stop")
async def vehicle_charge_stop(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    await mgr.client.stop_charge(mgr.vehicle_id)
    return {"status": "ok", "message": "Charging stopped"}


@app.post("/vehicle/charge/limits")
async def vehicle_charge_limits(
    body: ChargeLimitsRequest, mgr: AuthManager = Depends(verify_token)
):
    mgr = await _require_auth(mgr)
    await mgr.client.set_charge_limits(
        vehicle_id=mgr.vehicle_id, ac_limit=body.ac, dc_limit=body.dc
    )
    return {
        "status": "ok",
        "message": f"Charge limits set — AC: {body.ac}%, DC: {body.dc}%",
    }


@app.get("/vehicle/action/status")
async def vehicle_action_status(mgr: AuthManager = Depends(verify_token)):
    mgr = await _require_auth(mgr)
    finished = await mgr.client.check_last_action_finished(mgr.vehicle_id)
    return {"finished": finished}


@app.get("/vehicle/list")
async def vehicle_list(mgr: AuthManager = Depends(verify_token)):
    """List all vehicles on the account (useful for finding your vehicle ID)."""
    mgr = await _require_auth(mgr)
    vehicles = await mgr.client.get_vehicles()
    return {
        "vehicles": [
            {
                "id": v.get("vehicleIdentifier"),
                "key": v.get("vehicleKey"),
                "name": v.get("nickName"),
                "model": v.get("modelName"),
                "year": v.get("modelYear"),
            }
            for v in vehicles
        ]
    }


# ── Helpers ─────────────────────────────────────────────────────────


def _deep_get(data: dict, path: str, default=None):
    """Safely traverse nested dicts: _deep_get(d, 'a.b.c') == d['a']['b']['c']."""
    keys = path.split(".")
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return default
        if data is None:
            return default
    return data


def _safe_list_get(lst: list, idx: int, default=None):
    try:
        return lst[idx]
    except (IndexError, TypeError):
        return default


# ── Entry Point ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "vehicle_service.main:app",
        host=settings.vehicle_service_host,
        port=settings.vehicle_service_port,
        reload=False,
    )
