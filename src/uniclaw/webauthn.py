"""Relying-party WebAuthn for step-up approval of sensitive vehicle writes.

This is a *real* relying party, not a local-only gesture: a registered platform
authenticator (Touch ID / Windows Hello / a security key) must produce a signed
assertion over a server-issued challenge before a ``step_up`` confirmation intent
can be approved. The signature is verified against the credential public key
captured at registration, so possession of an OAuth token alone is never enough
to drive a step-up action.

State model:
- Credentials persist to a small JSON file in the secrets directory, Fernet
  encrypted with the same key as the rest of the at-rest secret store when a key
  is present (plaintext fallback in headless setups — the stored values are
  public keys + sign counts, not secrets, but the encrypted-at-rest default
  keeps the threat model uniform).
- Challenges live in memory keyed by OAuth ``client_id`` with a short TTL; a
  challenge is single-use and cleared on success or expiry.

RP id / origins resolve from ``UNICLAW_PUBLIC_URL`` (via ``endpoints.public_url``)
plus optional extra origins (the Tauri webview origins) so the desktop app's
platform authenticator path is accepted without weakening verification.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import endpoints

CHALLENGE_TTL_SECONDS = 120
RP_NAME = "UniClaw"
# Tauri webview origins the desktop app presents to the platform authenticator.
_DEFAULT_EXTRA_ORIGINS = ("tauri://localhost", "https://tauri.localhost")


class WebAuthnError(Exception):
    """A WebAuthn registration or assertion could not be verified."""


@dataclass
class WebAuthnCredential:
    """A persisted platform-authenticator credential (public material only)."""

    credential_id: str  # base64url
    public_key: str  # base64url
    sign_count: int
    user_id: str  # base64url
    user_name: str
    created_at: int


@dataclass
class _PendingChallenge:
    challenge: bytes
    expires_at: int


@dataclass
class CredentialStore:
    """Persistence for registered credentials, optionally Fernet-encrypted."""

    path: Path
    key_path: Path | None = None
    _credentials: list[WebAuthnCredential] = field(default_factory=list)
    _loaded: bool = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.path.exists():
            return
        raw = self.path.read_text().strip()
        if not raw:
            return
        data = self._maybe_decrypt(raw)
        try:
            records = json.loads(data)
        except (ValueError, json.JSONDecodeError):
            return
        self._credentials = [WebAuthnCredential(**rec) for rec in records]

    def _save(self) -> None:
        payload = json.dumps([asdict(c) for c in self._credentials])
        blob = self._maybe_encrypt(payload)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(blob)
        self.path.chmod(0o600)

    def _fernet_key(self) -> bytes | None:
        if not self.key_path or not self.key_path.exists():
            return None
        from .crypto import load_key

        return load_key(self.key_path)

    def _maybe_encrypt(self, plaintext: str) -> str:
        key = self._fernet_key()
        if key is None:
            return plaintext
        from .crypto import encrypt_value

        return "enc:" + encrypt_value(plaintext, key)

    def _maybe_decrypt(self, stored: str) -> str:
        if not stored.startswith("enc:"):
            return stored
        key = self._fernet_key()
        if key is None:
            raise WebAuthnError("WebAuthn credential store is encrypted but no key is available")
        from .crypto import decrypt_value

        return decrypt_value(stored[len("enc:") :], key)

    def list(self) -> list[WebAuthnCredential]:
        self._load()
        return list(self._credentials)

    def get(self, credential_id: str) -> WebAuthnCredential | None:
        self._load()
        return next((c for c in self._credentials if c.credential_id == credential_id), None)

    def add(self, credential: WebAuthnCredential) -> None:
        self._load()
        self._credentials = [
            c for c in self._credentials if c.credential_id != credential.credential_id
        ]
        self._credentials.append(credential)
        self._save()

    def update_sign_count(self, credential_id: str, sign_count: int) -> None:
        self._load()
        for cred in self._credentials:
            if cred.credential_id == credential_id:
                cred.sign_count = sign_count
                break
        self._save()


class WebAuthnService:
    """Relying-party operations for registration and step-up assertion."""

    def __init__(
        self,
        *,
        store: CredentialStore,
        rp_id: str,
        origins: list[str],
        rp_name: str = RP_NAME,
    ):
        self.store = store
        self.rp_id = rp_id
        self.origins = origins
        self.rp_name = rp_name
        self._challenges: dict[str, _PendingChallenge] = {}

    # ── Construction ─────────────────────────────────────────────
    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str],
        *,
        credentials_path: str | Path,
        key_path: str | Path | None,
    ) -> WebAuthnService:
        public = endpoints.public_url(env)
        host = urlsplit(public).hostname or "localhost"
        origins = [_origin_of(public)]
        extra = (env.get("WEBAUTHN_EXTRA_ORIGINS") or "").strip()
        if extra:
            origins.extend(o.strip() for o in extra.split(",") if o.strip())
        else:
            origins.extend(_DEFAULT_EXTRA_ORIGINS)
        store = CredentialStore(
            path=Path(credentials_path),
            key_path=Path(key_path) if key_path else None,
        )
        return cls(store=store, rp_id=host, origins=origins)

    # ── Challenge bookkeeping ────────────────────────────────────
    def _put_challenge(self, client_id: str, challenge: bytes) -> None:
        self._prune()
        self._challenges[client_id] = _PendingChallenge(
            challenge=challenge,
            expires_at=int(time.time()) + CHALLENGE_TTL_SECONDS,
        )

    def _take_challenge(self, client_id: str) -> bytes:
        self._prune()
        pending = self._challenges.pop(client_id, None)
        if pending is None:
            raise WebAuthnError("No active WebAuthn challenge; call begin first")
        return pending.challenge

    def _prune(self) -> None:
        now = int(time.time())
        expired = [cid for cid, p in self._challenges.items() if p.expires_at <= now]
        for cid in expired:
            self._challenges.pop(cid, None)

    # ── Registration ─────────────────────────────────────────────
    def begin_registration(self, *, client_id: str, user_name: str) -> str:
        user_id = client_id.encode()
        existing = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
            for c in self.store.list()
        ]
        options = generate_registration_options(
            rp_id=self.rp_id,
            rp_name=self.rp_name,
            user_id=user_id,
            user_name=user_name,
            exclude_credentials=existing,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
        )
        self._put_challenge(client_id, options.challenge)
        return options_to_json(options)

    def finish_registration(self, *, client_id: str, credential: str | dict, user_name: str) -> str:
        challenge = self._take_challenge(client_id)
        try:
            verified = verify_registration_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                require_user_verification=True,
            )
        except Exception as exc:  # py_webauthn raises a variety of exceptions
            raise WebAuthnError(f"Registration verification failed: {exc}") from None

        credential_id = bytes_to_base64url(verified.credential_id)
        self.store.add(
            WebAuthnCredential(
                credential_id=credential_id,
                public_key=bytes_to_base64url(verified.credential_public_key),
                sign_count=verified.sign_count,
                user_id=bytes_to_base64url(client_id.encode()),
                user_name=user_name,
                created_at=int(time.time()),
            )
        )
        return credential_id

    # ── Authentication (step-up) ─────────────────────────────────
    def has_credentials(self) -> bool:
        return bool(self.store.list())

    def begin_authentication(self, *, client_id: str) -> str:
        creds = self.store.list()
        if not creds:
            raise WebAuthnError("No WebAuthn credentials registered")
        options = generate_authentication_options(
            rp_id=self.rp_id,
            allow_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id)) for c in creds
            ],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        self._put_challenge(client_id, options.challenge)
        return options_to_json(options)

    def verify_assertion(self, *, client_id: str, assertion: str | dict) -> None:
        challenge = self._take_challenge(client_id)
        raw_id = _credential_id_from_assertion(assertion)
        stored = self.store.get(raw_id)
        if stored is None:
            raise WebAuthnError("Assertion references an unregistered credential")
        try:
            verified = verify_authentication_response(
                credential=assertion,
                expected_challenge=challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                credential_public_key=base64url_to_bytes(stored.public_key),
                credential_current_sign_count=stored.sign_count,
                require_user_verification=True,
            )
        except Exception as exc:
            raise WebAuthnError(f"Assertion verification failed: {exc}") from None
        self.store.update_sign_count(raw_id, verified.new_sign_count)


def _origin_of(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return url.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}"


def _credential_id_from_assertion(assertion: str | dict) -> str:
    data = json.loads(assertion) if isinstance(assertion, str) else assertion
    cred_id = data.get("id") or data.get("rawId")
    if not cred_id:
        raise WebAuthnError("Assertion is missing a credential id")
    return str(cred_id)


def get_webauthn_service(request) -> WebAuthnService:
    """Return the app-scoped WebAuthn service, building it on first use."""
    service = getattr(request.app.state, "webauthn_service", None)
    if service is None:
        import os

        settings = request.app.state.settings
        service = WebAuthnService.from_env(
            dict(os.environ),
            credentials_path=settings.webauthn_credentials_path,
            key_path=settings.secrets_key_path,
        )
        request.app.state.webauthn_service = service
    return service
