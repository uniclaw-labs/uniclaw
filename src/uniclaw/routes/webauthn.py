"""WebAuthn step-up endpoints.

Registration captures a platform-authenticator credential during setup; the
assertion endpoints issue a challenge and verify the signed response that the
``step_up`` approval path consumes. All routes require ``vehicles:write`` — the
same authority that drives sensitive writes also manages the step-up factor.
"""

from fastapi import APIRouter, Depends, HTTPException, Request

from ..confirmations import get_token_payload
from ..deps import _write_dep
from ..models import WebAuthnFinishRequest
from ..registry import VehicleRegistry
from ..webauthn import WebAuthnError, get_webauthn_service

router = APIRouter(tags=["webauthn"], prefix="/webauthn")


@router.post("/register/begin")
async def webauthn_register_begin(
    request: Request,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    payload = get_token_payload(request)
    service = get_webauthn_service(request)
    options = service.begin_registration(
        client_id=payload.client_id,
        user_name=payload.client_id,
    )
    return {"options": options}


@router.post("/register/finish")
async def webauthn_register_finish(
    request: Request,
    body: WebAuthnFinishRequest,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    payload = get_token_payload(request)
    service = get_webauthn_service(request)
    try:
        credential_id = service.finish_registration(
            client_id=payload.client_id,
            credential=body.credential,
            user_name=payload.client_id,
        )
    except WebAuthnError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"status": "registered", "credential_id": credential_id}


@router.post("/authenticate/begin")
async def webauthn_authenticate_begin(
    request: Request,
    reg: VehicleRegistry = Depends(_write_dep("vehicles:write")),
):
    payload = get_token_payload(request)
    service = get_webauthn_service(request)
    try:
        options = service.begin_authentication(client_id=payload.client_id)
    except WebAuthnError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"options": options}
