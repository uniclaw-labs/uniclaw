"""Vehicle endpoints."""

import re

from fastapi import APIRouter, Depends, HTTPException, Request

from ..deps import _read_dep, _write_dep, get_provider, limiter
from ..models import ChargeLimitsRequest, ClimateStartRequest
from ..registry import VehicleNotFoundError, VehicleRegistry

_VALID_VEHICLE_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")

router = APIRouter(tags=["vehicles"])


@router.get("/vehicles")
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


@router.get("/vehicles/{vehicle_id}/status")
@limiter.limit("30/minute")
async def vehicle_status(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_read_dep("vehicles:read"))
):
    from tesla_fleet_api.exceptions import OAuthExpired
    provider = await get_provider(vehicle_id, reg)
    try:
        return await provider.get_vehicle_status(vehicle_id)
    except OAuthExpired:
        await provider.refresh_session()
        return await provider.get_vehicle_status(vehicle_id)


@router.post("/vehicles/{vehicle_id}/refresh")
@limiter.limit("10/minute")
async def vehicle_refresh(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.refresh_vehicle_data(vehicle_id)
    return {
        "status": "ok",
        "message": "Vehicle data sync requested (may take 1-2 minutes)",
    }


@router.post("/vehicles/{vehicle_id}/lock")
@limiter.limit("10/minute")
async def vehicle_lock(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.lock(vehicle_id)
    return {"status": "ok", "message": "Lock command sent"}


@router.post("/vehicles/{vehicle_id}/unlock")
@limiter.limit("10/minute")
async def vehicle_unlock(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.unlock(vehicle_id)
    return {"status": "ok", "message": "Unlock command sent"}


@router.post("/vehicles/{vehicle_id}/climate/start")
@limiter.limit("10/minute")
async def vehicle_climate_start(
    request: Request,
    vehicle_id: str,
    body: ClimateStartRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    provider = await get_provider(vehicle_id, reg)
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


@router.post("/vehicles/{vehicle_id}/climate/stop")
@limiter.limit("10/minute")
async def vehicle_climate_stop(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.stop_climate(vehicle_id)
    return {"status": "ok", "message": "Climate stopped"}


@router.post("/vehicles/{vehicle_id}/charge/start")
@limiter.limit("10/minute")
async def vehicle_charge_start(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.start_charge(vehicle_id)
    return {"status": "ok", "message": "Charging started"}


@router.post("/vehicles/{vehicle_id}/charge/stop")
@limiter.limit("10/minute")
async def vehicle_charge_stop(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_write_dep("vehicles:write"))
):
    provider = await get_provider(vehicle_id, reg)
    await provider.stop_charge(vehicle_id)
    return {"status": "ok", "message": "Charging stopped"}


@router.post("/vehicles/{vehicle_id}/charge/limits")
@limiter.limit("10/minute")
async def vehicle_charge_limits(
    request: Request,
    vehicle_id: str,
    body: ChargeLimitsRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    provider = await get_provider(vehicle_id, reg)
    await provider.set_charge_limits(
        vehicle_id=vehicle_id, ac=body.ac, dc=body.dc
    )
    return {
        "status": "ok",
        "message": f"Charge limits set \u2014 AC: {body.ac}%, DC: {body.dc}%",
    }


@router.get("/vehicles/{vehicle_id}/action/status")
@limiter.limit("30/minute")
async def vehicle_action_status(
    request: Request, vehicle_id: str, reg: VehicleRegistry = Depends(_read_dep("vehicles:read"))
):
    provider = await get_provider(vehicle_id, reg)
    finished = await provider.check_action_status(vehicle_id)
    return {"finished": finished}


@router.delete("/vehicles/{vehicle_id}")
@limiter.limit("10/minute")
async def vehicle_delete(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    if not vehicle_id or not _VALID_VEHICLE_ID.match(vehicle_id):
        raise HTTPException(status_code=400, detail="Invalid vehicle ID format")
    try:
        reg.remove_vehicle(vehicle_id)
    except VehicleNotFoundError:
        raise HTTPException(status_code=404, detail="Vehicle not found") from None
    return {"status": "ok", "message": "Vehicle removed"}
