"""Vehicle endpoints."""

import hashlib
import hmac
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from ..confirmations import (
    create_confirmation_intent,
    get_confirmation_store,
    get_policy_engine,
    get_token_payload,
    issue_confirmation_token,
    require_vehicle_confirmation,
)
from ..deps import _read_dep, _write_dep, get_provider, limiter
from ..models import (
    ChargeLimitsRequest,
    ClimateStartRequest,
    VehicleIntentApproveRequest,
    VehicleIntentRequest,
)
from ..policy import PolicyRejection
from ..registry import VehicleNotFoundError, VehicleRegistry
from ..webauthn import WebAuthnError, get_webauthn_service

_VALID_VEHICLE_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")

router = APIRouter(tags=["vehicles"])


def _verify_touch_id_proof(proof: str, intent_id: str, client_secret: str) -> bool:
    """Verify a touch_id HMAC proof from the Tauri desktop command.

    Proof format: ``touch_id:{ts_bucket}:{hmac_sha256_hex}``
    where ``ts_bucket = unix_seconds // 30``.
    Accepts ±1 bucket (up to 90 s clock drift).
    """
    parts = proof.split(":", 2)
    if len(parts) != 3 or parts[0] != "touch_id":
        return False
    try:
        ts_bucket = int(parts[1])
    except ValueError:
        return False
    now_bucket = int(time.time()) // 30
    if abs(now_bucket - ts_bucket) > 1:
        return False
    message = f"{intent_id}:{ts_bucket}".encode()
    expected = hmac.new(client_secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts[2])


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
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_read_dep("vehicles:read")),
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
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    provider = await get_provider(vehicle_id, reg)
    await provider.refresh_vehicle_data(vehicle_id)
    return {
        "status": "ok",
        "message": "Vehicle data sync requested (may take 1-2 minutes)",
    }


@router.post("/vehicles/{vehicle_id}/intent")
@limiter.limit("10/minute")
async def vehicle_intent(
    request: Request,
    vehicle_id: str,
    body: VehicleIntentRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    payload = get_token_payload(request)
    engine = get_policy_engine(request)
    try:
        decision = engine.evaluate(
            client_id=payload.client_id,
            vehicle_id=vehicle_id,
            action=body.action,
        )
    except PolicyRejection as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(status_code=429, detail=exc.detail, headers=headers) from None
    except KeyError:
        raise HTTPException(status_code=400, detail="Unknown confirmation action") from None

    intent = create_confirmation_intent(
        client_id=payload.client_id,
        vehicle_id=vehicle_id,
        action=body.action,
        params=body.params,
        policy=decision.effective_policy,
    )
    get_confirmation_store(request).put_intent(intent)
    response = {
        "intent_id": intent.intent_id,
        "policy": intent.policy,
        "expires_in": max(0, intent.expires_at - int(time.time())),
        "status": "pending",
    }
    if decision.auto_approved:
        token = issue_confirmation_token(intent, request.app.state.settings.get_oauth_jwt_secret())
        response["confirm_token"] = token
        response["status"] = "auto_approved"
    return response


@router.post("/vehicles/{vehicle_id}/intent/{intent_id}/approve")
@limiter.limit("10/minute")
async def vehicle_intent_approve(
    request: Request,
    vehicle_id: str,
    intent_id: str,
    body: VehicleIntentApproveRequest | None = None,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    payload = get_token_payload(request)
    intent = get_confirmation_store(request).pop_intent(intent_id)
    if intent is None or intent.vehicle_id != vehicle_id:
        raise HTTPException(status_code=404, detail="Confirmation intent not found")
    if intent.client_id != payload.client_id:
        raise HTTPException(status_code=403, detail="Confirmation intent belongs to another client")
    if body and body.approval_method and body.approval_method != intent.policy:
        raise HTTPException(status_code=400, detail="Approval method does not satisfy policy")

    if intent.policy == "step_up":
        proof = body.step_up_proof if body else None
        # Touch ID native proof (desktop Tauri command)
        if proof and proof.startswith("touch_id:"):
            client_secret = request.app.state.settings.get_oauth_desktop_client_secret()
            if not client_secret:
                raise HTTPException(status_code=503, detail="Desktop client secret not configured")
            if not _verify_touch_id_proof(proof, intent_id, client_secret):
                raise HTTPException(status_code=401, detail="Touch ID proof invalid or expired")
        else:
            # WebAuthn path — only enforce when credentials are registered.
            # When no authenticator is configured the step_up requirement degrades
            # to owner_confirm (channel confirmation is the gate).
            service = get_webauthn_service(request)
            if service.has_credentials():
                if not proof:
                    raise HTTPException(status_code=401, detail="WebAuthn assertion required")
                try:
                    service.verify_assertion(client_id=payload.client_id, assertion=proof)
                except WebAuthnError as exc:
                    raise HTTPException(status_code=401, detail=str(exc)) from None

    get_policy_engine(request).record_approval(
        client_id=payload.client_id,
        vehicle_id=vehicle_id,
        action=intent.action,
    )
    token = issue_confirmation_token(intent, request.app.state.settings.get_oauth_jwt_secret())
    return {
        "confirm_token": token,
        "expires_in": 60,
        "policy": intent.policy,
        "status": "approved",
    }


@router.post("/vehicles/{vehicle_id}/lock")
@limiter.limit("10/minute")
async def vehicle_lock(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    await require_vehicle_confirmation(request, vehicle_id=vehicle_id, action="lock")
    provider = await get_provider(vehicle_id, reg)
    await provider.lock(vehicle_id)
    return {"status": "ok", "message": "Lock command sent"}


@router.post("/vehicles/{vehicle_id}/unlock")
@limiter.limit("10/minute")
async def vehicle_unlock(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    await require_vehicle_confirmation(request, vehicle_id=vehicle_id, action="unlock")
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
    await require_vehicle_confirmation(
        request,
        vehicle_id=vehicle_id,
        action="climate_start",
        params=body.model_dump(mode="json", exclude_unset=True),
    )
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
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    await require_vehicle_confirmation(request, vehicle_id=vehicle_id, action="climate_stop")
    provider = await get_provider(vehicle_id, reg)
    await provider.stop_climate(vehicle_id)
    return {"status": "ok", "message": "Climate stopped"}


@router.post("/vehicles/{vehicle_id}/charge/start")
@limiter.limit("10/minute")
async def vehicle_charge_start(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    await require_vehicle_confirmation(request, vehicle_id=vehicle_id, action="charge_start")
    provider = await get_provider(vehicle_id, reg)
    await provider.start_charge(vehicle_id)
    return {"status": "ok", "message": "Charging started"}


@router.post("/vehicles/{vehicle_id}/charge/stop")
@limiter.limit("10/minute")
async def vehicle_charge_stop(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    await require_vehicle_confirmation(request, vehicle_id=vehicle_id, action="charge_stop")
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
    await require_vehicle_confirmation(
        request,
        vehicle_id=vehicle_id,
        action="charge_limits",
        params=body.model_dump(mode="json", exclude_unset=True),
    )
    provider = await get_provider(vehicle_id, reg)
    await provider.set_charge_limits(vehicle_id=vehicle_id, ac=body.ac, dc=body.dc)
    return {
        "status": "ok",
        "message": f"Charge limits set \u2014 AC: {body.ac}%, DC: {body.dc}%",
    }


@router.get("/vehicles/{vehicle_id}/action/status")
@limiter.limit("30/minute")
async def vehicle_action_status(
    request: Request,
    vehicle_id: str,
    reg: VehicleRegistry = Depends(_read_dep("vehicles:read")),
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
