"""Per-action confirmation tokens for sensitive vehicle writes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import jwt
from fastapi import HTTPException, Request

from .deps import _extract_bearer
from .oauth import TokenPayload, verify_access_token
from .policy import (
    CONFIRM_ACTIONS,
    OWNER_CONFIRM_ACTIONS,
    STEP_UP_ACTIONS,
    PolicyEngine,
    baseline_policy,
    policy_satisfies,
)

CONFIRM_TOKEN_TTL_SECONDS = 60

__all__ = [
    "CONFIRM_ACTIONS",
    "OWNER_CONFIRM_ACTIONS",
    "STEP_UP_ACTIONS",
    "ConfirmationIntent",
    "ConfirmationStore",
    "action_policy",
    "create_confirmation_intent",
    "get_confirmation_store",
    "get_policy_engine",
    "get_token_payload",
    "issue_confirmation_token",
    "require_vehicle_confirmation",
]


@dataclass(frozen=True)
class ConfirmationIntent:
    intent_id: str
    client_id: str
    vehicle_id: str
    action: str
    params_hash: str
    policy: str
    expires_at: int


@dataclass
class ConfirmationStore:
    intents: dict[str, ConfirmationIntent] = field(default_factory=dict)
    used_nonces: dict[str, int] = field(default_factory=dict)

    def put_intent(self, intent: ConfirmationIntent) -> None:
        self._prune()
        self.intents[intent.intent_id] = intent

    def pop_intent(self, intent_id: str) -> ConfirmationIntent | None:
        self._prune()
        return self.intents.pop(intent_id, None)

    def consume_nonce(self, nonce: str, expires_at: int) -> bool:
        self._prune()
        if nonce in self.used_nonces:
            return False
        self.used_nonces[nonce] = expires_at
        return True

    def _prune(self) -> None:
        now = int(time.time())
        expired = [key for key, intent in self.intents.items() if intent.expires_at <= now]
        for key in expired:
            self.intents.pop(key, None)
        expired_nonces = [
            nonce for nonce, expires_at in self.used_nonces.items() if expires_at <= now
        ]
        for nonce in expired_nonces:
            self.used_nonces.pop(nonce, None)


def action_policy(action: str) -> str:
    try:
        return baseline_policy(action)
    except KeyError:
        raise HTTPException(status_code=400, detail="Unknown confirmation action") from None


def canonical_params_hash(params: dict[str, Any] | None) -> str:
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def get_confirmation_store(request: Request) -> ConfirmationStore:
    store = getattr(request.app.state, "confirmation_store", None)
    if store is None:
        store = ConfirmationStore()
        request.app.state.confirmation_store = store
    return store


def get_policy_engine(request: Request) -> PolicyEngine:
    engine = getattr(request.app.state, "policy_engine", None)
    if engine is None:
        engine = PolicyEngine.from_env(dict(os.environ))
        request.app.state.policy_engine = engine
    return engine


def get_token_payload(request: Request) -> TokenPayload:
    token = _extract_bearer(request)
    settings = request.app.state.settings
    try:
        return verify_access_token(
            token,
            settings.get_oauth_jwt_secret(),
            getattr(request.app.state, "revocation_store", None),
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Access token expired") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid bearer token") from None


def create_confirmation_intent(
    *,
    client_id: str,
    vehicle_id: str,
    action: str,
    params: dict[str, Any] | None,
    policy: str | None = None,
) -> ConfirmationIntent:
    resolved_policy = policy or action_policy(action)
    now = int(time.time())
    return ConfirmationIntent(
        intent_id=uuid.uuid4().hex,
        client_id=client_id,
        vehicle_id=vehicle_id,
        action=action,
        params_hash=canonical_params_hash(params),
        policy=resolved_policy,
        expires_at=now + CONFIRM_TOKEN_TTL_SECONDS,
    )


def issue_confirmation_token(intent: ConfirmationIntent, secret: str) -> str:
    payload = {
        "client_id": intent.client_id,
        "vehicle_id": intent.vehicle_id,
        "action": intent.action,
        "params_hash": intent.params_hash,
        "policy": intent.policy,
        "nonce": uuid.uuid4().hex,
        "exp": int(time.time()) + CONFIRM_TOKEN_TTL_SECONDS,
    }
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    sig = _sign(body, secret)
    return f"{body}.{sig}"


async def require_vehicle_confirmation(
    request: Request,
    *,
    vehicle_id: str,
    action: str,
    params: dict[str, Any] | None = None,
) -> None:
    token = request.headers.get("x-confirm-token", "").strip()
    if not token:
        raise HTTPException(status_code=412, detail="Confirmation token required")

    payload = get_token_payload(request)
    settings = request.app.state.settings
    engine = get_policy_engine(request)
    expected_policy = action_policy(action)
    expected_hash = canonical_params_hash(params)

    def _reject(detail: str) -> HTTPException:
        engine.record_failed_confirm(
            client_id=payload.client_id, vehicle_id=vehicle_id, action=action
        )
        return HTTPException(status_code=412, detail=detail)

    data = _verify_confirmation_token(token, settings.get_oauth_jwt_secret())

    if data.get("client_id") != payload.client_id:
        raise _reject("Confirmation token mismatch")
    if data.get("vehicle_id") != vehicle_id or data.get("action") != action:
        raise _reject("Confirmation token mismatch")
    if data.get("params_hash") != expected_hash:
        raise _reject("Confirmation token mismatch")
    if not policy_satisfies(str(data.get("policy") or ""), expected_policy):
        raise _reject("Confirmation token mismatch")

    store = get_confirmation_store(request)
    if not store.consume_nonce(str(data.get("nonce") or ""), int(data.get("exp") or 0)):
        raise _reject("Confirmation token already used")


def _verify_confirmation_token(token: str, secret: str) -> dict[str, Any]:
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        raise HTTPException(status_code=412, detail="Invalid confirmation token") from None

    expected_sig = _sign(body, secret)
    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(status_code=412, detail="Invalid confirmation token")

    try:
        data = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=412, detail="Invalid confirmation token") from None

    if int(data.get("exp") or 0) <= int(time.time()):
        raise HTTPException(status_code=412, detail="Confirmation token expired")
    if not data.get("nonce"):
        raise HTTPException(status_code=412, detail="Invalid confirmation token")
    return data


def _sign(body: str, secret: str) -> str:
    digest = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return _b64(digest)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)
