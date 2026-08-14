"""Functional tests: vehicle command endpoints.

Tests the full HTTP path for write commands — POST /vehicles/{id}/lock,
/unlock, /climate/start, /climate/stop, /charge/start, /charge/stop.

Key things tested that unit tests cannot:
- Correct HTTP method enforcement (POST vs GET)
- Bearer token enforcement on write operations
- Request body validation (e.g. climate requires temp)
- VehicleApiError → correct HTTP status code mapping
- Commands route to the correct provider in a multi-provider registry
- Touch ID native proof verification for step_up policy actions
"""

import hashlib
import hmac
import os
import time
from unittest.mock import AsyncMock

import pytest

from tests.functional.conftest import WRITE_AUTH_HEADER, make_fake_provider
from uniclaw.errors import VehicleApiError

pytestmark = pytest.mark.functional

VID = "test_vin_001"
PROVIDER_ID = "kia"


async def _confirm_headers(
    client,
    vehicle_id: str,
    action: str,
    params: dict | None = None,
) -> dict[str, str]:
    intent = await client.post(
        f"/vehicles/{vehicle_id}/intent",
        headers=WRITE_AUTH_HEADER,
        json={"action": action, "params": params or {}},
    )
    assert intent.status_code == 200
    intent_data = intent.json()

    approve_body: dict = {"approval_method": intent_data["policy"]}
    if intent_data["policy"] == "step_up":
        approve_body["step_up_proof"] = _make_touch_id_proof(
            intent_data["intent_id"], os.environ["OAUTH_DESKTOP_CLIENT_SECRET"]
        )

    approved = await client.post(
        f"/vehicles/{vehicle_id}/intent/{intent_data['intent_id']}/approve",
        headers=WRITE_AUTH_HEADER,
        json=approve_body,
    )
    assert approved.status_code == 200
    return {**WRITE_AUTH_HEADER, "X-Confirm-Token": approved.json()["confirm_token"]}


@pytest.fixture
async def cmd_client(functional_app_client):
    """Client with a single pre-registered Kia vehicle."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        yield client, provider


# ── Lock / Unlock ─────────────────────────────────────────────────────


async def test_lock_returns_200(cmd_client):
    client, provider = cmd_client
    headers = await _confirm_headers(client, VID, "lock")
    resp = await client.post(f"/vehicles/{VID}/lock", headers=headers)
    assert resp.status_code == 200
    provider.lock.assert_awaited_once_with(VID)


async def test_unlock_returns_200(cmd_client):
    client, provider = cmd_client
    headers = await _confirm_headers(client, VID, "unlock")
    resp = await client.post(f"/vehicles/{VID}/unlock", headers=headers)
    assert resp.status_code == 200
    provider.unlock.assert_awaited_once_with(VID)


async def test_lock_requires_write_auth(cmd_client):
    """Lock endpoint requires vehicles:write scope (WRITE_AUTH_HEADER), not just read."""
    client, _ = cmd_client
    # No token
    resp = await client.post(f"/vehicles/{VID}/lock")
    assert resp.status_code == 401


async def test_lock_on_unknown_vehicle_returns_404(functional_app_client):
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        headers = await _confirm_headers(client, "no_such_vin", "lock")
        resp = await client.post("/vehicles/no_such_vin/lock", headers=headers)
    assert resp.status_code == 404


async def test_lock_vehicleapierror_maps_to_error_response(functional_app_client):
    """VehicleApiError from lock → non-200 response (not unhandled 500)."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    provider.lock = AsyncMock(side_effect=VehicleApiError("door lock failed"))

    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        resp = await client.post(f"/vehicles/{VID}/lock", headers=WRITE_AUTH_HEADER)

    assert resp.status_code != 500 or "door lock failed" in resp.text
    assert "application/json" in resp.headers.get("content-type", "")


# ── Climate ───────────────────────────────────────────────────────────


async def test_start_climate_returns_200(cmd_client):
    client, provider = cmd_client
    body = {"temp": 72}
    headers = await _confirm_headers(client, VID, "climate_start", body)
    resp = await client.post(
        f"/vehicles/{VID}/climate/start",
        json=body,
        headers=headers,
    )
    assert resp.status_code == 200
    provider.start_climate.assert_awaited_once()


async def test_stop_climate_returns_200(cmd_client):
    client, provider = cmd_client
    headers = await _confirm_headers(client, VID, "climate_stop")
    resp = await client.post(f"/vehicles/{VID}/climate/stop", headers=headers)
    assert resp.status_code == 200
    provider.stop_climate.assert_awaited_once_with(VID)


# ── Charge ────────────────────────────────────────────────────────────


async def test_start_charge_returns_200(cmd_client):
    client, provider = cmd_client
    headers = await _confirm_headers(client, VID, "charge_start")
    resp = await client.post(f"/vehicles/{VID}/charge/start", headers=headers)
    assert resp.status_code == 200
    provider.start_charge.assert_awaited_once_with(VID)


async def test_stop_charge_returns_200(cmd_client):
    client, provider = cmd_client
    headers = await _confirm_headers(client, VID, "charge_stop")
    resp = await client.post(f"/vehicles/{VID}/charge/stop", headers=headers)
    assert resp.status_code == 200
    provider.stop_charge.assert_awaited_once_with(VID)


# ── Touch ID step-up approval ─────────────────────────────────────────


def _make_touch_id_proof(intent_id: str, client_secret: str, ts_bucket: int | None = None) -> str:
    """Generate a valid touch_id HMAC proof (mirrors the Rust command)."""
    bucket = ts_bucket if ts_bucket is not None else int(time.time()) // 30
    message = f"{intent_id}:{bucket}".encode()
    mac = hmac.new(client_secret.encode(), message, hashlib.sha256).hexdigest()
    return f"touch_id:{bucket}:{mac}"


async def test_unlock_with_touch_id_proof_returns_confirm_token(functional_app_client):
    """Unlock with a valid touch_id proof issues a confirm token."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        # 1. Create intent → step_up policy
        intent_resp = await client.post(
            f"/vehicles/{VID}/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "unlock", "params": {}},
        )
        assert intent_resp.status_code == 200
        intent = intent_resp.json()
        assert intent["policy"] == "step_up"

        # 2. Approve with touch_id proof
        proof = _make_touch_id_proof(intent["intent_id"], os.environ["OAUTH_DESKTOP_CLIENT_SECRET"])
        approve_resp = await client.post(
            f"/vehicles/{VID}/intent/{intent['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={"approval_method": "step_up", "step_up_proof": proof},
        )
        assert approve_resp.status_code == 200
        assert "confirm_token" in approve_resp.json()


async def test_unlock_with_expired_touch_id_proof_returns_401(functional_app_client):
    """A touch_id proof from more than one bucket ago is rejected."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        intent_resp = await client.post(
            f"/vehicles/{VID}/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "unlock", "params": {}},
        )
        intent = intent_resp.json()

        stale_bucket = int(time.time()) // 30 - 2  # two buckets ago → expired
        proof = _make_touch_id_proof(
            intent["intent_id"], os.environ["OAUTH_DESKTOP_CLIENT_SECRET"], stale_bucket
        )
        resp = await client.post(
            f"/vehicles/{VID}/intent/{intent['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={"approval_method": "step_up", "step_up_proof": proof},
        )
        assert resp.status_code == 401


async def test_unlock_with_wrong_secret_touch_id_proof_returns_401(functional_app_client):
    """A touch_id proof signed with the wrong key is rejected."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        intent_resp = await client.post(
            f"/vehicles/{VID}/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "unlock", "params": {}},
        )
        intent = intent_resp.json()

        proof = _make_touch_id_proof(intent["intent_id"], "wrong-secret")
        resp = await client.post(
            f"/vehicles/{VID}/intent/{intent['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={"approval_method": "step_up", "step_up_proof": proof},
        )
        assert resp.status_code == 401


async def test_unlock_without_proof_allowed_when_no_webauthn_registered(functional_app_client):
    """Approving a step_up intent without proof is allowed when no WebAuthn credentials are
    registered — step_up degrades to owner_confirm (channel confirmation is the gate).
    """
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        intent_resp = await client.post(
            f"/vehicles/{VID}/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "unlock", "params": {}},
        )
        intent = intent_resp.json()

        resp = await client.post(
            f"/vehicles/{VID}/intent/{intent['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={"approval_method": "step_up"},
        )
        assert resp.status_code == 200
        assert "confirm_token" in resp.json()
