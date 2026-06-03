"""Unit tests for the WebAuthn step-up relying-party service.

Real platform-authenticator signing is unavailable in CI, so the cryptographic
``verify_*`` calls are monkeypatched. The tests focus on the security-critical
wiring the relying party owns: challenge issuance, single-use replay rejection,
credential persistence/encryption, origin/RP derivation, sign-count tracking,
and rejection of unregistered or wrong-origin credentials.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from uniclaw import webauthn as wa
from uniclaw.crypto import generate_key
from uniclaw.webauthn import (
    CredentialStore,
    WebAuthnCredential,
    WebAuthnError,
    WebAuthnService,
)


@dataclass
class _FakeRegVerification:
    credential_id: bytes
    credential_public_key: bytes
    sign_count: int


@dataclass
class _FakeAuthVerification:
    new_sign_count: int


def _service(tmp_path: Path, key_path: Path | None = None) -> WebAuthnService:
    store = CredentialStore(path=tmp_path / "creds.json", key_path=key_path)
    return WebAuthnService(
        store=store,
        rp_id="localhost",
        origins=["http://localhost:8100", "tauri://localhost"],
    )


def _register(service: WebAuthnService, monkeypatch, *, client_id="desktop", cred=b"cred-1"):
    monkeypatch.setattr(
        wa,
        "verify_registration_response",
        lambda **_: _FakeRegVerification(
            credential_id=cred, credential_public_key=b"pubkey", sign_count=0
        ),
    )
    service.begin_registration(client_id=client_id, user_name="owner")
    return service.finish_registration(
        client_id=client_id, credential={"id": "ignored"}, user_name="owner"
    )


class TestCredentialStore:
    def test_round_trip_plaintext(self, tmp_path):
        store = CredentialStore(path=tmp_path / "c.json")
        cred = WebAuthnCredential("id1", "pk", 3, "uid", "owner", 1000)
        store.add(cred)
        reloaded = CredentialStore(path=tmp_path / "c.json")
        assert reloaded.get("id1").public_key == "pk"

    def test_encrypted_at_rest(self, tmp_path):
        key_path = tmp_path / "enc.key"
        generate_key(key_path)
        store = CredentialStore(path=tmp_path / "c.json", key_path=key_path)
        store.add(WebAuthnCredential("id1", "pk", 0, "uid", "owner", 1))
        raw = (tmp_path / "c.json").read_text()
        assert raw.startswith("enc:")
        assert "pk" not in raw
        reloaded = CredentialStore(path=tmp_path / "c.json", key_path=key_path)
        assert reloaded.get("id1").public_key == "pk"

    def test_encrypted_store_without_key_raises(self, tmp_path):
        key_path = tmp_path / "enc.key"
        generate_key(key_path)
        CredentialStore(path=tmp_path / "c.json", key_path=key_path).add(
            WebAuthnCredential("id1", "pk", 0, "uid", "owner", 1)
        )
        keyless = CredentialStore(path=tmp_path / "c.json")
        with pytest.raises(WebAuthnError):
            keyless.list()

    def test_update_sign_count(self, tmp_path):
        store = CredentialStore(path=tmp_path / "c.json")
        store.add(WebAuthnCredential("id1", "pk", 0, "uid", "owner", 1))
        store.update_sign_count("id1", 7)
        assert CredentialStore(path=tmp_path / "c.json").get("id1").sign_count == 7


class TestFromEnv:
    def test_rp_id_and_origins(self, tmp_path):
        env = {
            "UNICLAW_PUBLIC_URL": "https://garage.example.com",
            "WEBAUTHN_EXTRA_ORIGINS": "tauri://localhost, https://tauri.localhost",
        }
        svc = WebAuthnService.from_env(env, credentials_path=tmp_path / "c.json", key_path=None)
        assert svc.rp_id == "garage.example.com"
        assert "https://garage.example.com" in svc.origins
        assert "tauri://localhost" in svc.origins
        assert "https://tauri.localhost" in svc.origins

    def test_default_extra_origins(self, tmp_path):
        env = {"UNICLAW_PUBLIC_URL": "http://localhost:8100"}
        svc = WebAuthnService.from_env(env, credentials_path=tmp_path / "c.json", key_path=None)
        assert svc.rp_id == "localhost"
        assert "tauri://localhost" in svc.origins


class TestRegistration:
    def test_begin_registration_emits_challenge(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        options = json.loads(svc.begin_registration(client_id="desktop", user_name="owner"))
        assert options["challenge"]
        assert options["rp"]["id"] == "localhost"

    def test_finish_registration_persists(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        cred_id = _register(svc, monkeypatch)
        assert svc.has_credentials()
        assert svc.store.get(cred_id) is not None
        assert svc.store.get(cred_id).sign_count == 0

    def test_finish_registration_replay_rejected(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        _register(svc, monkeypatch)
        # Challenge is single-use; a second finish without a new begin fails.
        with pytest.raises(WebAuthnError, match="No active WebAuthn challenge"):
            svc.finish_registration(client_id="desktop", credential={"id": "x"}, user_name="owner")

    def test_finish_registration_verification_failure(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)

        def _boom(**_):
            raise ValueError("bad origin")

        monkeypatch.setattr(wa, "verify_registration_response", _boom)
        svc.begin_registration(client_id="desktop", user_name="owner")
        with pytest.raises(WebAuthnError, match="Registration verification failed"):
            svc.finish_registration(client_id="desktop", credential={"id": "x"}, user_name="owner")


class TestAuthentication:
    def test_begin_without_credentials_rejected(self, tmp_path):
        svc = _service(tmp_path)
        with pytest.raises(WebAuthnError, match="No WebAuthn credentials"):
            svc.begin_authentication(client_id="desktop")

    def test_verify_assertion_success_updates_sign_count(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        cred_id = _register(svc, monkeypatch)
        monkeypatch.setattr(
            wa,
            "verify_authentication_response",
            lambda **_: _FakeAuthVerification(new_sign_count=5),
        )
        svc.begin_authentication(client_id="desktop")
        svc.verify_assertion(client_id="desktop", assertion={"id": cred_id})
        assert svc.store.get(cred_id).sign_count == 5

    def test_verify_assertion_unregistered_credential_rejected(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        _register(svc, monkeypatch)
        svc.begin_authentication(client_id="desktop")
        with pytest.raises(WebAuthnError, match="unregistered credential"):
            svc.verify_assertion(client_id="desktop", assertion={"id": "unknown"})

    def test_verify_assertion_without_challenge_rejected(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        cred_id = _register(svc, monkeypatch)
        # No begin_authentication → no challenge → replay/forgery rejected.
        with pytest.raises(WebAuthnError, match="No active WebAuthn challenge"):
            svc.verify_assertion(client_id="desktop", assertion={"id": cred_id})

    def test_verify_assertion_replay_rejected(self, tmp_path, monkeypatch):
        svc = _service(tmp_path)
        cred_id = _register(svc, monkeypatch)
        monkeypatch.setattr(
            wa,
            "verify_authentication_response",
            lambda **_: _FakeAuthVerification(new_sign_count=1),
        )
        svc.begin_authentication(client_id="desktop")
        svc.verify_assertion(client_id="desktop", assertion={"id": cred_id})
        # Same assertion replayed: the challenge was already consumed.
        with pytest.raises(WebAuthnError, match="No active WebAuthn challenge"):
            svc.verify_assertion(client_id="desktop", assertion={"id": cred_id})
