"""Tests for vehicle command confirmation tokens."""

import pytest

from tests.conftest import WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio


async def _confirm_token(app_client, action: str, params: dict | None = None) -> str:
    intent = await app_client.post(
        "/vehicles/TEST123/intent",
        headers=WRITE_AUTH_HEADER,
        json={"action": action, "params": params or {}},
    )
    assert intent.status_code == 200
    intent_data = intent.json()

    approved = await app_client.post(
        f"/vehicles/TEST123/intent/{intent_data['intent_id']}/approve",
        headers=WRITE_AUTH_HEADER,
        json={"approval_method": intent_data["policy"]},
    )
    assert approved.status_code == 200
    return approved.json()["confirm_token"]


async def test_lock_requires_confirm_token_before_provider_call(app_client, mock_kia_client):
    resp = await app_client.post("/vehicles/TEST123/lock", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 412
    assert resp.json()["detail"] == "Confirmation token required"
    mock_kia_client.lock.assert_not_called()


async def test_refresh_does_not_require_confirm_token(app_client, mock_kia_client):
    resp = await app_client.post("/vehicles/TEST123/refresh", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 200
    mock_kia_client.request_vehicle_data_sync.assert_called_once_with("TEST123")


async def test_lock_accepts_single_use_confirm_token(app_client, mock_kia_client):
    token = await _confirm_token(app_client, "lock")

    resp = await app_client.post(
        "/vehicles/TEST123/lock",
        headers={**WRITE_AUTH_HEADER, "X-Confirm-Token": token},
    )
    replay = await app_client.post(
        "/vehicles/TEST123/lock",
        headers={**WRITE_AUTH_HEADER, "X-Confirm-Token": token},
    )

    assert resp.status_code == 200
    assert replay.status_code == 412
    assert replay.json()["detail"] == "Confirmation token already used"
    mock_kia_client.lock.assert_called_once_with("TEST123")


async def test_confirm_token_is_bound_to_action(app_client, mock_kia_client):
    token = await _confirm_token(app_client, "lock")

    resp = await app_client.post(
        "/vehicles/TEST123/unlock",
        headers={**WRITE_AUTH_HEADER, "X-Confirm-Token": token},
    )

    assert resp.status_code == 412
    assert resp.json()["detail"] == "Confirmation token mismatch"
    mock_kia_client.unlock.assert_not_called()


async def test_charge_limits_requires_step_up_policy(app_client, mock_kia_client):
    params = {"ac": 80, "dc": 90}
    token = await _confirm_token(app_client, "charge_limits", params=params)

    resp = await app_client.post(
        "/vehicles/TEST123/charge/limits",
        headers={**WRITE_AUTH_HEADER, "X-Confirm-Token": token},
        json=params,
    )

    assert resp.status_code == 200
    mock_kia_client.set_charge_limits.assert_called_once()
