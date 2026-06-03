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


def _enrol_webauthn_credential(tmp_path, monkeypatch, *, cred_id=b"step-up-cred"):
    """Register a WebAuthn credential on the app under the write client id."""
    from dataclasses import dataclass

    from uniclaw import webauthn as wa
    from uniclaw.main import app

    @dataclass
    class _Reg:
        credential_id: bytes
        credential_public_key: bytes
        sign_count: int

    service = wa.WebAuthnService(
        store=wa.CredentialStore(path=tmp_path / "creds.json"),
        rp_id="test",
        origins=["http://test"],
    )
    monkeypatch.setattr(
        wa,
        "verify_registration_response",
        lambda **_: _Reg(credential_id=cred_id, credential_public_key=b"pk", sign_count=0),
    )
    service.begin_registration(client_id="desktop-test", user_name="owner")
    credential_id = service.finish_registration(
        client_id="desktop-test", credential={"id": "x"}, user_name="owner"
    )
    app.state.webauthn_service = service
    return service, credential_id


async def test_step_up_approve_requires_webauthn_once_enrolled(
    app_client, mock_kia_client, tmp_path, monkeypatch
):
    _enrol_webauthn_credential(tmp_path, monkeypatch)
    try:
        intent = await app_client.post(
            "/vehicles/TEST123/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "charge_limits", "params": {"ac": 80, "dc": 90}},
        )
        intent_data = intent.json()
        assert intent_data["policy"] == "step_up"

        resp = await app_client.post(
            f"/vehicles/TEST123/intent/{intent_data['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={"approval_method": "step_up"},
        )

        assert resp.status_code == 401
        assert "WebAuthn assertion required" in resp.json()["detail"]
    finally:
        from uniclaw.main import app

        app.state.webauthn_service = None


async def test_step_up_approve_accepts_valid_assertion(
    app_client, mock_kia_client, tmp_path, monkeypatch
):
    from dataclasses import dataclass

    from uniclaw import webauthn as wa

    _service, credential_id = _enrol_webauthn_credential(tmp_path, monkeypatch)

    @dataclass
    class _Auth:
        new_sign_count: int

    monkeypatch.setattr(wa, "verify_authentication_response", lambda **_: _Auth(new_sign_count=1))
    try:
        intent = await app_client.post(
            "/vehicles/TEST123/intent",
            headers=WRITE_AUTH_HEADER,
            json={"action": "charge_limits", "params": {"ac": 80, "dc": 90}},
        )
        intent_data = intent.json()

        _service.begin_authentication(client_id="desktop-test")
        import json as _json

        resp = await app_client.post(
            f"/vehicles/TEST123/intent/{intent_data['intent_id']}/approve",
            headers=WRITE_AUTH_HEADER,
            json={
                "approval_method": "step_up",
                "step_up_proof": _json.dumps({"id": credential_id}),
            },
        )

        assert resp.status_code == 200
        assert resp.json()["confirm_token"]
    finally:
        from uniclaw.main import app

        app.state.webauthn_service = None
