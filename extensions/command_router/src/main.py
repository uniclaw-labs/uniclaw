"""Command Router — OpenAI-compatible chat completions endpoint.

A deterministic "fake LLM" that ZeroClaw talks to in command mode.
Parses user messages into numbered commands and returns tool_calls
for the http_request tool, which ZeroClaw executes against the Vehicle API.

Also acts as an Ollama proxy in gemma mode — strips tool schemas that
Ollama cannot parse (JSON Schema union types) and forwards requests.
"""

import json
import logging
import os
import time
import uuid
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel

from uniclaw.mtls import httpx_client_kwargs, resolve_mtls_config, verify_client_ready

from . import channels, formatter, router

logger = logging.getLogger(__name__)

app = FastAPI(title="UniClaw Command Router", version="1.0.0")

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")
# URL embedded in tool_call responses for ZeroClaw to execute.  ZeroClaw cannot
# perform mTLS, so in Docker mode this points to the stunnel proxy instead of
# the vehicle-service directly.  Defaults to VEHICLE_SERVICE_URL so local
# (non-mTLS) deployments work without any extra config.
TOOL_CALL_BASE_URL = os.environ.get("TOOL_CALL_BASE_URL", VEHICLE_SERVICE_URL)
OAUTH_COMMAND_ROUTER_CLIENT_ID = os.environ.get("OAUTH_COMMAND_ROUTER_CLIENT_ID", "")
OAUTH_COMMAND_ROUTER_CLIENT_SECRET = os.environ.get("OAUTH_COMMAND_ROUTER_CLIENT_SECRET", "")

# Mutual-TLS client material for calling the vehicle service. Enabled by default
# in Docker mode; a no-op locally unless UNICLAW_MTLS=1. verify_client_ready
# fails fast at import time if mTLS is on but the certificates are missing.
_MTLS_CONFIG = resolve_mtls_config()
verify_client_ready(_MTLS_CONFIG)
_MTLS_CLIENT_KWARGS = httpx_client_kwargs(_MTLS_CONFIG)


def _vehicle_client() -> httpx.Client:
    """Build an httpx client for vehicle-service calls, with mTLS when enabled."""
    return httpx.Client(timeout=10.0, **_MTLS_CLIENT_KWARGS)


# ── Confirm buttons (owner_confirm / step_up writes) ─────────────────
# Opt-in human-in-the-loop gate. When enabled, writes the policy engine
# escalates beyond ``auto`` render a channel-native Confirm/Cancel surface and
# wait for the next user turn before the approve+execute handshake runs.
ENABLE_CONFIRM_BUTTONS = os.environ.get("ENABLE_CONFIRM_BUTTONS", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
# Active channel slug used to select a native confirm renderer; blank → text.
CONFIRM_CHANNEL = os.environ.get("CONFIRM_CHANNEL", "").strip().lower()

# Human-readable action labels for confirmation prompts.
_ACTION_LABELS = {
    router.LOCK: "lock",
    router.UNLOCK: "unlock",
    router.CLIMATE_START: "climate start",
    router.CLIMATE_STOP: "climate stop",
    router.CHARGE_START: "charge start",
    router.CHARGE_STOP: "charge stop",
}

# ── Proxy mode (gemma) ──────────────────────────────────────────────
# When AI_MODE=gemma, forward requests to Ollama after stripping tools.
AI_MODE = os.environ.get("AI_MODE", "command")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")

# ── Session state ────────────────────────────────────────────────────
# In-memory per-conversation state. Keyed by a hash of the system prompt
# content (stable per ZeroClaw channel-user session).
# Stores the selected vehicle_id for multi-vehicle users.

_sessions: dict[str, dict] = {}
_oauth_token_cache: dict[str, dict[str, Any]] = {
    "read": {"token": "", "exp": 0},
    "write": {"token": "", "exp": 0},
}

_SESSION_TTL = 3600  # 1 hour

_DEFAULT_BRAND_HINTS: dict[str, list[str]] = {
    "tesla": ["tesla", "model 3", "model y", "model s", "model x", "cybertruck"],
    "kia": ["kia", "ev9", "ev6", "niro", "sorento", "sportage", "k5"],
}


def _load_brand_hints() -> dict[str, list[str]]:
    """Load optional brand hints from env for text-based vehicle selection.

    Set VEHICLE_BRAND_HINTS_JSON to a JSON object, e.g.:
    {"tesla": ["model 3"], "kia": ["ev9"]}
    """
    raw = os.environ.get("VEHICLE_BRAND_HINTS_JSON", "").strip()
    if not raw:
        return _DEFAULT_BRAND_HINTS
    try:
        parsed = json.loads(raw)
    except Exception:
        logger.warning("Invalid VEHICLE_BRAND_HINTS_JSON; using default hints")
        return _DEFAULT_BRAND_HINTS
    if not isinstance(parsed, dict):
        return _DEFAULT_BRAND_HINTS

    hints: dict[str, list[str]] = {}
    for brand, values in parsed.items():
        if not isinstance(brand, str):
            continue
        if not isinstance(values, list):
            continue
        normalized_values = [str(v).strip().lower() for v in values if str(v).strip()]
        if normalized_values:
            hints[str(brand).strip().lower()] = normalized_values
    return hints or _DEFAULT_BRAND_HINTS


_BRAND_HINTS = _load_brand_hints()


def _get_session(session_key: str) -> dict:
    now = time.time()
    session = _sessions.get(session_key)
    if session and now - session.get("_ts", 0) < _SESSION_TTL:
        session["_ts"] = now
        return session
    new_session: dict = {"_ts": now}
    _sessions[session_key] = new_session
    return new_session


def _session_key_from_messages(messages: list[dict]) -> str:
    """Derive a stable session key from the conversation messages."""
    system_msgs = [m.get("content", "") for m in messages if m.get("role") == "system"]

    # ZeroClaw appends evolving conversation history to the system prompt,
    # which would change the hash every turn and reset command state.
    # Keep only the static prefix before common history markers.
    markers = (
        "recent conversation",
        "conversation history",
        "chat history",
        "previous messages",
        "transcript",
    )

    normalized: list[str] = []
    for content in system_msgs:
        text = str(content or "")
        lowered = text.lower()
        cut = len(text)
        for marker in markers:
            idx = lowered.find(marker)
            if idx != -1:
                cut = min(cut, idx)
        # Fallback bound keeps key stable even if markers are absent.
        normalized.append(text[: min(cut, 4000)])

    raw = "".join(normalized)
    return str(hash(raw))


# ── Pydantic models for OpenAI-compatible API ────────────────────────


class ChatMessage(BaseModel):
    role: str
    content: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None
    name: str | None = None


class ChatCompletionRequest(BaseModel):
    model: str = "command-router"
    messages: list[dict]
    tools: list[dict] | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    stream: bool = False


def _make_text_response(text: str, model: str = "command-router") -> dict:
    """Build an OpenAI-compatible chat completion response with text content."""
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _make_tool_call_response(
    tool_name: str, arguments: dict, model: str = "command-router"
) -> dict:
    """Build an OpenAI-compatible response with a tool_call."""
    call_id = f"call_{uuid.uuid4().hex[:12]}"
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": tool_name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _is_write_command(command: str) -> bool:
    return command in {
        router.LOCK,
        router.UNLOCK,
        router.CLIMATE_START,
        router.CLIMATE_STOP,
        router.CHARGE_START,
        router.CHARGE_STOP,
        router.REFRESH,
    }


def _get_oauth_access_token(*, require_write: bool) -> str:
    """Get (and cache) OAuth token from Vehicle API for scoped access."""
    if not OAUTH_COMMAND_ROUTER_CLIENT_ID or not OAUTH_COMMAND_ROUTER_CLIENT_SECRET:
        return ""

    now = int(time.time())

    def _valid_cached(kind: str) -> str:
        entry = _oauth_token_cache.get(kind) or {}
        token = str(entry.get("token") or "")
        exp = int(entry.get("exp") or 0)
        return token if token and now < exp - 30 else ""

    # Write commands must use a token minted with write scope.
    if require_write:
        cached_write = _valid_cached("write")
        if cached_write:
            return cached_write
    else:
        # Read commands can use either read-only or write-capable tokens.
        cached_write = _valid_cached("write")
        if cached_write:
            return cached_write
        cached_read = _valid_cached("read")
        if cached_read:
            return cached_read

    scope = "vehicles:read vehicles:write" if require_write else "vehicles:read"
    try:
        with _vehicle_client() as client:
            resp = client.post(
                f"{VEHICLE_SERVICE_URL}/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": OAUTH_COMMAND_ROUTER_CLIENT_ID,
                    "client_secret": OAUTH_COMMAND_ROUTER_CLIENT_SECRET,
                    "scope": scope,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        if resp.status_code != 200:
            logger.warning("OAuth token request failed: %s %s", resp.status_code, resp.text[:300])
            return ""
        payload = resp.json()
        token = str(payload.get("access_token") or "")
        expires_in = int(payload.get("expires_in") or 3600)
        if not token:
            return ""
        exp = now + max(60, expires_in)
        key = "write" if require_write else "read"
        _oauth_token_cache[key] = {"token": token, "exp": exp}
        return token
    except Exception as exc:  # pragma: no cover - defensive runtime path
        logger.warning("OAuth token request exception: %s", exc)
        return ""


def _auth_headers(*, for_write: bool) -> dict[str, str]:
    oauth_token = _get_oauth_access_token(require_write=for_write)
    if oauth_token:
        return {"Authorization": f"Bearer {oauth_token}"}
    return {}


def _extract_last_user_message(messages: list[dict]) -> str:
    """Extract the content of the most recent user message."""
    for msg in reversed(messages):
        if msg.get("role") == "user" and msg.get("content"):
            return msg["content"]
    return ""


def _extract_tool_results(messages: list[dict]) -> list[dict]:
    """Extract tool result messages from the conversation."""
    return [m for m in messages if m.get("role") == "tool"]


def _has_fresh_tool_result(messages: list[dict]) -> bool:
    """Return True only when this request ends with a newly appended tool result."""
    if not messages:
        return False
    return messages[-1].get("role") == "tool"


def _extract_json_body(content: str) -> dict | list | None:
    """Extract and parse JSON from a tool result content string.

    ZeroClaw's http_request tool returns a multi-line formatted string:
        Status: 200 OK
        Response Headers: content-type: "application/json"

        Response Body:
        {"vehicles": [...]}

    This function handles:
    1. Plain JSON strings (direct json.loads)
    2. ZeroClaw's multi-line format (extract after "Response Body:")
    """
    if not isinstance(content, str) or not content.strip():
        return None

    # Try direct JSON parse first (for plain JSON responses and tests)
    try:
        return json.loads(content)
    except (json.JSONDecodeError, ValueError):
        pass

    # Parse ZeroClaw's multi-line http_request format
    marker = "Response Body:"
    idx = content.find(marker)
    if idx != -1:
        body_str = content[idx + len(marker) :].strip()
        if body_str:
            try:
                return json.loads(body_str)
            except (json.JSONDecodeError, ValueError):
                pass

    return None


def _extract_http_error_code(content: str) -> int | None:
    """Extract HTTP status code from tool errors like 'Error: HTTP 403'."""
    if not isinstance(content, str):
        return None
    marker = "Error: HTTP "
    idx = content.find(marker)
    if idx == -1:
        return None
    rest = content[idx + len(marker) :].strip()
    code = ""
    for ch in rest:
        if ch.isdigit():
            code += ch
        else:
            break
    if len(code) != 3:
        return None
    try:
        return int(code)
    except ValueError:
        return None


def _extract_http_status_code(content: str) -> int | None:
    """Extract status code from tool output lines like 'Status: 200 OK'."""
    if not isinstance(content, str):
        return None

    marker = "Status:"
    idx = content.find(marker)
    if idx == -1:
        return None

    rest = content[idx + len(marker) :].strip()
    code = ""
    for ch in rest:
        if ch.isdigit():
            code += ch
            if len(code) == 3:
                break
        elif code:
            break

    if len(code) != 3:
        return None
    try:
        return int(code)
    except ValueError:
        return None


def _pick_first(payload: dict, keys: list[str]) -> Any:
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return value
    return None


def _get_vehicle_meta(session: dict) -> dict:
    """Look up vehicle year/model from the session's vehicles list."""
    vid = session.get("vehicle_id")
    for v in session.get("vehicles", []):
        if v.get("id") == vid:
            return v
    return {}


def _is_powerwall_session(session: dict) -> bool:
    """Return True when selected vehicle appears to be a Tesla Powerwall / energy site."""
    vehicle_id = str(session.get("vehicle_id") or "")
    if vehicle_id.startswith("tesla_pw_") or vehicle_id.startswith("energy_"):
        return True
    vehicle_meta = _get_vehicle_meta(session)
    model = str(vehicle_meta.get("model") or "").lower()
    return "powerwall" in model or "battery" in model


def _menu_text_for_session(session: dict) -> str:
    return router.get_menu_text(powerwall_mode=_is_powerwall_session(session))


def _build_vehicle_tool_call(command: str, vehicle_id: str) -> dict:
    """Build an http_request tool call for a vehicle command."""
    method, url, api_body = router.build_api_call(command, vehicle_id, TOOL_CALL_BASE_URL)
    headers = _auth_headers(for_write=_is_write_command(command))
    arguments: dict = {"method": method, "url": url, "headers": headers}
    if api_body is not None:
        arguments["body"] = api_body
    return _make_tool_call_response("http_request", arguments)


def _confirmation_action_for_command(command: str) -> str | None:
    return {
        router.LOCK: "lock",
        router.UNLOCK: "unlock",
        router.CLIMATE_START: "climate_start",
        router.CLIMATE_STOP: "climate_stop",
        router.CHARGE_START: "charge_start",
        router.CHARGE_STOP: "charge_stop",
    }.get(command)


def _execute_vehicle_write_command(command: str, vehicle_id: str) -> tuple[bool, int | None, Any]:
    """Execute a write command using the command-router OAuth client.

    Sensitive physical writes perform the Vehicle API confirmation-token
    handshake before the final command request. ``refresh`` remains write-scoped
    but intentionally has no confirmation-token gate.
    """
    token = _get_oauth_access_token(require_write=True)
    if not token:
        return False, 401, {"detail": "Command Router OAuth write token unavailable"}

    method, url, api_body = router.build_api_call(command, vehicle_id, VEHICLE_SERVICE_URL)
    headers = {"Authorization": f"Bearer {token}"}
    confirmation_action = _confirmation_action_for_command(command)

    try:
        with _vehicle_client() as client:
            if confirmation_action is not None:
                params = api_body or {}
                intent_resp = client.post(
                    f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent",
                    json={"action": confirmation_action, "params": params},
                    headers=headers,
                )
                if not 200 <= intent_resp.status_code < 300:
                    return False, intent_resp.status_code, _response_payload(intent_resp)

                intent_payload = intent_resp.json()
                intent_id = str(intent_payload.get("intent_id") or "")
                policy = str(intent_payload.get("policy") or "")
                if not intent_id or not policy:
                    return False, 502, {"detail": "Confirmation intent response was incomplete"}

                approve_resp = client.post(
                    f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent/{intent_id}/approve",
                    json={"approval_method": policy},
                    headers=headers,
                )
                if not 200 <= approve_resp.status_code < 300:
                    return False, approve_resp.status_code, _response_payload(approve_resp)

                approve_payload = approve_resp.json()
                confirm_token = str(approve_payload.get("confirm_token") or "")
                if not confirm_token:
                    return False, 502, {"detail": "Confirmation approval response was incomplete"}
                headers = {**headers, "X-Confirm-Token": confirm_token}

            if method != "POST":
                return False, 502, {"detail": f"Unsupported write method: {method}"}
            command_resp = client.post(url, json=api_body, headers=headers)
            payload = _response_payload(command_resp)
            return 200 <= command_resp.status_code < 300, command_resp.status_code, payload
    except Exception as exc:  # pragma: no cover - defensive runtime path
        logger.warning("Vehicle write command failed: %s", exc)
        return False, None, {"detail": str(exc)}


def _response_payload(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return resp.text


def _create_write_intent(command: str, vehicle_id: str) -> tuple[bool, int | None, str, str, Any]:
    """Create a confirmation intent for a sensitive write.

    Returns ``(ok, status_code, intent_id, policy, detail)``. The intent is left
    pending — ``_approve_and_execute_intent`` performs the approve + execute step
    once the owner confirms.
    """
    token = _get_oauth_access_token(require_write=True)
    if not token:
        return False, 401, "", "", {"detail": "Command Router OAuth write token unavailable"}

    confirmation_action = _confirmation_action_for_command(command)
    _, _, api_body = router.build_api_call(command, vehicle_id, VEHICLE_SERVICE_URL)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with _vehicle_client() as client:
            resp = client.post(
                f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent",
                json={"action": confirmation_action, "params": api_body or {}},
                headers=headers,
            )
            if not 200 <= resp.status_code < 300:
                return False, resp.status_code, "", "", _response_payload(resp)
            payload = resp.json()
            intent_id = str(payload.get("intent_id") or "")
            policy = str(payload.get("policy") or "")
            if not intent_id or not policy:
                return False, 502, "", "", {"detail": "Confirmation intent response was incomplete"}
            return True, resp.status_code, intent_id, policy, payload
    except Exception as exc:  # pragma: no cover - defensive runtime path
        logger.warning("Vehicle intent creation failed: %s", exc)
        return False, None, "", "", {"detail": str(exc)}


def _approve_and_execute_intent(
    command: str, vehicle_id: str, intent_id: str, policy: str
) -> tuple[bool, int | None, Any]:
    """Approve an existing intent and run the gated write command."""
    token = _get_oauth_access_token(require_write=True)
    if not token:
        return False, 401, {"detail": "Command Router OAuth write token unavailable"}

    method, url, api_body = router.build_api_call(command, vehicle_id, VEHICLE_SERVICE_URL)
    if method != "POST":
        return False, 502, {"detail": f"Unsupported write method: {method}"}

    headers = {"Authorization": f"Bearer {token}"}
    try:
        with _vehicle_client() as client:
            approve_resp = client.post(
                f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent/{intent_id}/approve",
                json={"approval_method": policy},
                headers=headers,
            )
            if not 200 <= approve_resp.status_code < 300:
                return False, approve_resp.status_code, _response_payload(approve_resp)
            confirm_token = str(approve_resp.json().get("confirm_token") or "")
            if not confirm_token:
                return False, 502, {"detail": "Confirmation approval response was incomplete"}

            headers = {**headers, "X-Confirm-Token": confirm_token}
            command_resp = client.post(url, json=api_body, headers=headers)
            payload = _response_payload(command_resp)
            return 200 <= command_resp.status_code < 300, command_resp.status_code, payload
    except Exception as exc:  # pragma: no cover - defensive runtime path
        logger.warning("Vehicle write approve/execute failed: %s", exc)
        return False, None, {"detail": str(exc)}


def _vehicle_label(session: dict) -> str:
    return str(session.get("vehicle_name") or "your vehicle")


def _confirm_prompt_text(payload: dict) -> str:
    """User-facing confirm text, always carrying reply instructions.

    Native button payloads may not render on every channel, so a typed-reply
    hint is appended unless the text already explains how to respond.
    """
    base = str(payload.get("text") or payload.get("content") or "").strip()
    instruction = "Reply 'confirm' to proceed or 'cancel' to abort."
    if not base:
        return instruction
    if "reply" in base.lower():
        return base
    return f"{base}\n{instruction}"


def _make_confirm_response(payload: dict) -> dict:
    """Build the chat response for a pending confirmation.

    The structured channel-native payload is attached under ``uniclaw_confirm``
    for channel adapters that can render it; the visible text is the fallback.
    """
    response = _make_text_response(_confirm_prompt_text(payload))
    response["uniclaw_confirm"] = payload
    return response


def _begin_confirm_flow(command: str, session: dict) -> dict:
    """Create a confirmation intent and render a Confirm/Cancel surface."""
    vehicle_id = session["vehicle_id"]
    ok, status_code, intent_id, policy, detail = _create_write_intent(command, vehicle_id)
    if not ok:
        return _write_result_response(command, session, False, status_code, detail)

    if policy == "auto":
        # Policy does not require owner confirmation — execute immediately.
        ex_ok, ex_status, ex_payload = _approve_and_execute_intent(
            command, vehicle_id, intent_id, policy
        )
        return _write_result_response(command, session, ex_ok, ex_status, ex_payload)

    session["pending_confirm"] = {
        "intent_id": intent_id,
        "command": command,
        "vehicle_id": vehicle_id,
        "policy": policy,
    }
    payload = channels.render_confirm(
        CONFIRM_CHANNEL,
        intent_id,
        _ACTION_LABELS.get(command, command),
        _vehicle_label(session),
    )
    return _make_confirm_response(payload)


def _handle_pending_confirm(user_text: str, session: dict) -> dict | None:
    """Resolve a pending confirmation from the next user turn.

    Returns a response when the reply is a confirm/cancel decision, or ``None``
    when it is not (so normal command parsing proceeds).
    """
    pending = session.get("pending_confirm")
    if not pending:
        return None

    decision = channels.parse_confirm_reply(user_text, CONFIRM_CHANNEL)
    if decision is None:
        return None

    menu_text = _menu_text_for_session(session)
    # Button callbacks carry the intent id; reject stale or mismatched ones.
    if decision.intent_id and decision.intent_id != pending["intent_id"]:
        session.pop("pending_confirm", None)
        return _make_text_response(
            "That confirmation no longer matches a pending command. Please try again.\n\n"
            + menu_text
        )

    session.pop("pending_confirm", None)
    if decision.decision == channels.CANCEL:
        return _make_text_response("Command cancelled.\n\n" + menu_text)

    command = pending["command"]
    ok, status_code, payload = _approve_and_execute_intent(
        command, pending["vehicle_id"], pending["intent_id"], pending["policy"]
    )
    return _write_result_response(command, session, ok, status_code, payload)


def _handle_write_command(command: str, session: dict) -> dict:
    if ENABLE_CONFIRM_BUTTONS and _confirmation_action_for_command(command):
        return _begin_confirm_flow(command, session)
    ok, status_code, payload = _execute_vehicle_write_command(command, session["vehicle_id"])
    return _write_result_response(command, session, ok, status_code, payload)


def _write_result_response(
    command: str, session: dict, ok: bool, status_code: int | None, payload: Any
) -> dict:
    menu_text = _menu_text_for_session(session)
    if ok:
        if command in (router.LOCK, router.UNLOCK):
            session["pending_command"] = (
                "_verify_lock" if command == router.LOCK else "_verify_unlock"
            )
            return _build_vehicle_tool_call(router.STATUS, session.get("vehicle_id", ""))
        return _make_text_response(
            formatter.format_command_result(command, True) + "\n\n" + menu_text
        )

    if status_code == 401:
        detail = str(payload.get("detail") or "") if isinstance(payload, dict) else ""
        if "step-up" in detail.lower() or "step_up" in detail.lower():
            return _make_text_response(
                "Unlock requires step-up authentication. "
                "Use the desktop app (Touch ID / WebAuthn) to unlock, "
                "or remove registered WebAuthn credentials to allow channel-based unlock.\n\n"
                + menu_text
            )
        return _make_text_response(
            "Vehicle API authentication failed (401). Please recheck Command Router OAuth credentials.\n\n"
            + menu_text
        )
    if status_code == 403:
        return _make_text_response(
            "Write command was rejected (403). Command Router needs OAuth write scope (vehicles:write).\n\n"
            + menu_text
        )
    if status_code == 412:
        return _make_text_response(
            "Confirmation failed for this vehicle command. Please try again.\n\n" + menu_text
        )

    details = ""
    if isinstance(payload, dict):
        details = str(payload.get("detail") or payload.get("error") or "")
    elif isinstance(payload, str):
        details = payload.strip()
    if details:
        details = f" ({details[:160]})"
    return _make_text_response(
        formatter.format_command_result(command, False) + details + "\n\n" + menu_text
    )


def _verify_command_for_pending(pending: str) -> str | None:
    mapping = {
        "_verify_lock": router.LOCK,
        "_verify_lock_retry": router.LOCK,
        "_verify_unlock": router.UNLOCK,
        "_verify_unlock_retry": router.UNLOCK,
    }
    return mapping.get(pending)


def _handle_verify_write_result(messages: list[dict], pending: str, session: dict) -> dict:
    """Handle second step of lock/unlock flow after fetching fresh status."""
    tool_results = _extract_tool_results(messages)
    menu_text = _menu_text_for_session(session)
    command = _verify_command_for_pending(pending)
    if command is None:
        return _make_text_response(
            "Command sent. Please check status in a few seconds.\n\n" + menu_text
        )
    first_check = pending in {"_verify_lock", "_verify_unlock"}
    retry_pending = "_verify_lock_retry" if command == router.LOCK else "_verify_unlock_retry"

    def _retry_or_text(text: str) -> dict:
        if first_check:
            session["pending_command"] = retry_pending
            return _build_vehicle_tool_call(router.STATUS, session.get("vehicle_id", ""))
        return _make_text_response(text + "\n\n" + menu_text)

    if not tool_results:
        return _retry_or_text("Command sent. Status check not available yet.")

    content = tool_results[-1].get("content", "")
    data = _extract_json_body(content) if isinstance(content, str) else content
    if not isinstance(data, dict):
        return _retry_or_text("Command sent. Please check status in a few seconds.")

    doors_locked = _pick_first(data, ["doors_locked", "locked", "is_locked"])
    if command == router.LOCK:
        if doors_locked is True:
            text = "🔒 Car is locked."
        elif doors_locked is False:
            return _retry_or_text(
                "Lock command was sent, but car still reports unlocked. Please retry in a few seconds."
            )
        else:
            return _retry_or_text("Lock command sent. Waiting for vehicle confirmation.")
    else:
        if doors_locked is False:
            text = "🔓 Car is unlocked."
        elif doors_locked is True:
            return _retry_or_text(
                "Unlock command was sent, but car still reports locked. Please retry in a few seconds."
            )
        else:
            return _retry_or_text("Unlock command sent. Waiting for vehicle confirmation.")

    return _make_text_response(text + "\n\n" + menu_text)


def _handle_tool_result(messages: list[dict], command: str, session: dict) -> dict:
    """Process the tool result and format a human-readable response."""
    tool_results = _extract_tool_results(messages)
    menu_text = _menu_text_for_session(session)
    if not tool_results:
        return _make_text_response("No result received. " + menu_text)

    last_result = tool_results[-1]
    content = last_result.get("content", "")
    status_code = _extract_http_status_code(content if isinstance(content, str) else "")
    data = _extract_json_body(content) if isinstance(content, str) else content

    if isinstance(data, dict) and isinstance(data.get("content"), str):
        nested = data.get("content", "")
        nested_data = _extract_json_body(nested)
        if nested_data is not None:
            data = nested_data
        else:
            data = nested

    if status_code == 412 and _is_write_command(command):
        return _make_text_response(
            "Confirmation required. Please approve this vehicle command and try again.\n\n"
            + menu_text
        )

    if data is None:
        error_code = _extract_http_error_code(content if isinstance(content, str) else "")
        if error_code == 403 and _is_write_command(command):
            return _make_text_response(
                "Write command was rejected (403). Command Router needs OAuth write scope (vehicles:write).\n\n"
                + menu_text
            )
        if error_code == 412 and _is_write_command(command):
            return _make_text_response(
                "Confirmation required. Please approve this vehicle command and try again.\n\n"
                + menu_text
            )
        if error_code == 401:
            return _make_text_response(
                "Vehicle API authentication failed (401). Please recheck API credentials.\n\n"
                + menu_text
            )

        # Some tool responses are non-JSON but still successful (Status: 2xx).
        # Treat write commands as accepted to avoid false negatives.
        if _is_write_command(command) and status_code is not None and 200 <= status_code < 300:
            if command in (router.LOCK, router.UNLOCK):
                session["pending_command"] = (
                    "_verify_lock" if command == router.LOCK else "_verify_unlock"
                )
                return _build_vehicle_tool_call(router.STATUS, session.get("vehicle_id", ""))
            return _make_text_response(
                formatter.format_command_result(command, True) + "\n\n" + menu_text
            )

        return _make_text_response(
            formatter.format_command_result(command, False) + "\n\n" + menu_text
        )

    if isinstance(data, str):
        error_code = _extract_http_error_code(data)
        if error_code == 403 and _is_write_command(command):
            return _make_text_response(
                "Write command was rejected (403). Command Router needs OAuth write scope (vehicles:write).\n\n"
                + menu_text
            )
        if error_code == 412 and _is_write_command(command):
            return _make_text_response(
                "Confirmation required. Please approve this vehicle command and try again.\n\n"
                + menu_text
            )
        if error_code == 401:
            return _make_text_response(
                "Vehicle API authentication failed (401). Please recheck API credentials.\n\n"
                + menu_text
            )
        return _make_text_response(
            formatter.format_command_result(command, False) + "\n\n" + menu_text
        )

    selection_notice = session.pop("selection_notice", None)

    # Check if the API returned an error
    if isinstance(data, dict) and "error" in data:
        text = formatter.format_command_result(command, False)
    elif command == router.STATUS:
        vehicle_name = session.get("vehicle_name", "Your car")
        if _is_powerwall_session(session):
            text = formatter.format_powerwall_status(data, vehicle_name)
        else:
            vehicle_meta = _get_vehicle_meta(session)
            text = formatter.format_status(
                data,
                vehicle_name,
                vehicle_year=vehicle_meta.get("year"),
                vehicle_model=vehicle_meta.get("model"),
            )
    elif command == router.ENERGY_TODAY:
        text = formatter.format_powerwall_energy_period(data, "today")
    elif command == router.ENERGY_WEEK:
        text = formatter.format_powerwall_energy_period(data, "week")
    elif command == router.ENERGY_MONTH:
        text = formatter.format_powerwall_energy_period(data, "month")
    elif command == router.IMPACT:
        text = formatter.format_powerwall_impact(data)
    elif command == router.LOCATION:
        text = formatter.format_location(data)
    elif command in (
        router.LOCK,
        router.UNLOCK,
        router.CLIMATE_START,
        router.CLIMATE_STOP,
        router.CHARGE_START,
        router.CHARGE_STOP,
        router.REFRESH,
    ):
        if command in (router.LOCK, router.UNLOCK):
            session["pending_command"] = (
                "_verify_lock" if command == router.LOCK else "_verify_unlock"
            )
            return _build_vehicle_tool_call(router.STATUS, session.get("vehicle_id", ""))
        text = formatter.format_command_result(command, True)
    else:
        text = "Done."

    if selection_notice and command == router.STATUS:
        text = f"{selection_notice}\n\n{text}"

    return _make_text_response(text + "\n\n" + menu_text)


def _handle_vehicle_selection(text: str, session: dict, vehicles: list[dict]) -> dict | None:
    """If user is in vehicle selection state, handle their choice.

    Returns a response dict if handled, None if not in selection state.
    """
    if not session.get("awaiting_vehicle_selection"):
        return None

    def _normalize(value: str) -> str:
        out = []
        for ch in str(value or "").lower():
            out.append(ch if (ch.isalnum() or ch.isspace()) else " ")
        return " ".join("".join(out).split())

    def _brand_aliases(vehicle: dict) -> set[str]:
        text_blob = _normalize(
            " ".join(
                [
                    str(vehicle.get("name") or ""),
                    str(vehicle.get("model") or ""),
                    str(vehicle.get("provider") or ""),
                    str(vehicle.get("make") or ""),
                    str(vehicle.get("manufacturer") or ""),
                    str(vehicle.get("brand") or ""),
                ]
            )
        )
        aliases: set[str] = set()
        for brand, hints in _BRAND_HINTS.items():
            if any(hint in text_blob for hint in hints):
                aliases.add(brand)

        return aliases

    def _select_vehicle(v: dict) -> dict:
        session["vehicle_id"] = v["id"]
        session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
        session["awaiting_vehicle_selection"] = False
        session["pending_command"] = router.STATUS
        session["selection_notice"] = f"Selected: {session['vehicle_name']}"
        return _build_vehicle_tool_call(router.STATUS, session["vehicle_id"])

    stripped = text.strip()
    try:
        idx = int(stripped) - 1
        if 0 <= idx < len(vehicles):
            return _select_vehicle(vehicles[idx])
    except (ValueError, TypeError):
        pass

    # Accept plain-text vehicle selection by name/model, e.g. "kia".
    q = _normalize(stripped)
    if q:
        matches: list[dict] = []
        for vehicle in vehicles:
            name = _normalize(str(vehicle.get("name") or ""))
            model = _normalize(str(vehicle.get("model") or ""))
            provider = _normalize(str(vehicle.get("provider") or ""))
            make = _normalize(str(vehicle.get("make") or ""))
            manufacturer = _normalize(str(vehicle.get("manufacturer") or ""))
            brand = _normalize(str(vehicle.get("brand") or ""))
            vehicle_id = _normalize(str(vehicle.get("id") or ""))
            candidates = [
                c for c in (name, model, provider, make, manufacturer, brand, vehicle_id) if c
            ]
            candidates.extend(_brand_aliases(vehicle))
            if any(q == c or q in c for c in candidates):
                matches.append(vehicle)
        if len(matches) == 1:
            return _select_vehicle(matches[0])

    return _make_text_response(formatter.format_vehicle_menu(vehicles))


_GREETINGS: frozenset[str] = frozenset(
    {
        "hi",
        "hello",
        "hey",
        "howdy",
        "yo",
        "sup",
        "hiya",
        "hallo",
        "heya",
        "greetings",
        "good morning",
        "good afternoon",
        "good evening",
        "good night",
        "how are you",
        "how's it going",
        "hows it going",
        "what's up",
        "whats up",
        "hi there",
        "hello there",
        "hey there",
    }
)


def _is_greeting(text: str) -> bool:
    """Return True if text is a social greeting with no actionable content."""
    t = " ".join(text.strip().lower().split()).rstrip("!?.,:;")
    return t in _GREETINGS


def _greeting_response(session: dict) -> dict:
    """A friendly welcome that shows the current vehicle and action menu."""
    vehicle_name = session.get("vehicle_name") or "your vehicle"
    menu = _menu_text_for_session(session)
    return _make_text_response(
        f"Hi! I'm controlling {vehicle_name}. Here's what you can do:\n\n{menu}"
    )


def _try_vehicle_switch(text: str, session: dict) -> dict | None:
    """If user types a brand/name that matches a *different* vehicle, switch to it.

    Called when a vehicle is already selected and the input didn't match any
    known command.  Returns a response dict if a switch happened, None otherwise.
    """
    vehicles = session.get("vehicles", [])
    if len(vehicles) < 2:
        return None

    current_id = session.get("vehicle_id")

    def _normalize(value: str) -> str:
        out = []
        for ch in str(value or "").lower():
            out.append(ch if (ch.isalnum() or ch.isspace()) else " ")
        return " ".join("".join(out).split())

    q = _normalize(text.strip())
    if not q:
        return None

    matches: list[dict] = []
    for vehicle in vehicles:
        if vehicle.get("id") == current_id:
            continue  # skip current vehicle
        name = _normalize(str(vehicle.get("name") or ""))
        model = _normalize(str(vehicle.get("model") or ""))
        provider = _normalize(str(vehicle.get("provider") or ""))
        make = _normalize(str(vehicle.get("make") or ""))
        manufacturer = _normalize(str(vehicle.get("manufacturer") or ""))
        brand = _normalize(str(vehicle.get("brand") or ""))
        vehicle_id = _normalize(str(vehicle.get("id") or ""))
        candidates = [
            c for c in (name, model, provider, make, manufacturer, brand, vehicle_id) if c
        ]
        # Brand hints
        text_blob = _normalize(" ".join(candidates))
        for _, hints in _BRAND_HINTS.items():
            if any(hint in text_blob for hint in hints):
                candidates.extend(hints)
        if any(q == c or q in c for c in candidates):
            matches.append(vehicle)

    if len(matches) != 1:
        return None

    v = matches[0]
    session["vehicle_id"] = v["id"]
    session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
    session.pop("awaiting_vehicle_selection", None)
    session["pending_command"] = router.STATUS
    session["selection_notice"] = f"Selected: {session['vehicle_name']}"
    return _build_vehicle_tool_call(router.STATUS, session["vehicle_id"])


def _handle_first_interaction(session: dict) -> dict:
    """First call — need to discover vehicles via tool call."""
    session["pending_command"] = "_discover"
    headers = _auth_headers(for_write=False)
    return _make_tool_call_response(
        "http_request",
        {
            "method": "GET",
            "url": f"{TOOL_CALL_BASE_URL}/vehicles",
            "headers": headers,
        },
    )


def _handle_discovery_result(messages: list[dict], session: dict) -> dict:
    """Process the vehicle discovery result."""
    tool_results = _extract_tool_results(messages)
    menu_text = _menu_text_for_session(session)
    if not tool_results:
        return _make_text_response("Failed to discover vehicles. " + menu_text)

    raw_content = tool_results[-1].get("content", "{}")
    data = _extract_json_body(raw_content) if isinstance(raw_content, str) else raw_content

    if data is None:
        return _make_text_response("Failed to discover vehicles. " + menu_text)

    vehicles = data.get("vehicles", []) if isinstance(data, dict) else []

    session["vehicles"] = vehicles
    session.pop("pending_command", None)

    if not vehicles:
        return _make_text_response("No vehicles found. Check your provider configuration.")

    if len(vehicles) == 1:
        v = vehicles[0]
        session["vehicle_id"] = v["id"]
        session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
        session["pending_command"] = router.STATUS
        session["selection_notice"] = f"Connected to {session['vehicle_name']}."
        return _build_vehicle_tool_call(router.STATUS, session["vehicle_id"])

    # Multiple vehicles — ask user to choose
    session["awaiting_vehicle_selection"] = True
    return _make_text_response(formatter.format_vehicle_menu(vehicles))


def _handle_start_over(session: dict) -> dict:
    """Return user to start/menu without losing discovered vehicles."""
    session.pop("pending_command", None)
    if session.get("awaiting_vehicle_selection") and session.get("vehicles"):
        return _make_text_response(formatter.format_vehicle_menu(session["vehicles"]))

    if session.get("vehicle_id"):
        return _make_text_response(_menu_text_for_session(session))

    if session.get("vehicles"):
        vehicles = session["vehicles"]
        if len(vehicles) == 1:
            v = vehicles[0]
            session["vehicle_id"] = v["id"]
            session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
            session["awaiting_vehicle_selection"] = False
            return _make_text_response(
                f"Connected to {session['vehicle_name']}.\n\n{_menu_text_for_session(session)}"
            )
        session["awaiting_vehicle_selection"] = True
        return _make_text_response(formatter.format_vehicle_menu(vehicles))

    return _handle_first_interaction(session)


def _handle_switch_vehicle(session: dict) -> dict:
    """Clear current vehicle selection and prompt user to choose a different one."""
    session.pop("pending_command", None)
    session.pop("vehicle_id", None)
    session.pop("vehicle_name", None)

    vehicles = session.get("vehicles", [])
    if not vehicles:
        return _handle_first_interaction(session)

    if len(vehicles) == 1:
        v = vehicles[0]
        session["vehicle_id"] = v["id"]
        session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
        session["awaiting_vehicle_selection"] = False
        return _make_text_response(
            f"Connected to {session['vehicle_name']}.\n\n{_menu_text_for_session(session)}"
        )

    session["awaiting_vehicle_selection"] = True
    return _make_text_response(
        "Let's pick a different vehicle.\n\n" + formatter.format_vehicle_menu(vehicles)
    )


def _handle_main_menu(session: dict) -> dict:
    """Return to the top-level vehicle selection menu.

    Uses cached vehicle list if available so the chooser appears immediately.
    If no vehicles are cached yet, triggers a fresh /vehicles discovery so that
    providers which finished authenticating after startup appear immediately.
    """
    session.pop("pending_command", None)
    session.pop("vehicle_id", None)
    session.pop("vehicle_name", None)
    session.pop("awaiting_vehicle_selection", None)
    vehicles = session.get("vehicles")
    if vehicles:
        if len(vehicles) == 1:
            v = vehicles[0]
            session["vehicle_id"] = v["id"]
            session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
            return _make_text_response(
                f"Connected to {session['vehicle_name']}.\n\n{_menu_text_for_session(session)}"
            )
        session["awaiting_vehicle_selection"] = True
        return _make_text_response(formatter.format_vehicle_menu(vehicles))
    # No cached vehicles — do a fresh discovery
    return _handle_first_interaction(session)


# ── Tool schema sanitizer (for Ollama compatibility) ─────────────────


def _sanitize_type(value):
    """Replace JSON Schema union types (e.g. ["string", "null"]) with the first non-null type."""
    if isinstance(value, list):
        non_null = [t for t in value if t != "null"]
        return non_null[0] if non_null else "string"
    return value


def _sanitize_schema(schema):
    """Recursively sanitize a JSON Schema so Ollama can parse it."""
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key == "type":
            result[key] = _sanitize_type(value)
        elif isinstance(value, dict):
            result[key] = _sanitize_schema(value)
        elif isinstance(value, list):
            result[key] = [
                _sanitize_schema(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            result[key] = value
    return result


def _sanitize_tool_schema(tool: dict) -> dict:
    """Sanitize a single tool definition for Ollama compatibility."""
    if "function" in tool and "parameters" in tool["function"]:
        tool = json.loads(json.dumps(tool))  # deep copy
        tool["function"]["parameters"] = _sanitize_schema(tool["function"]["parameters"])
    return tool


# ── OpenAI Responses API helpers ────────────────────────────────────


def _responses_input_to_messages(body: dict) -> list[dict]:
    """Convert Responses API `input` to chat completions `messages`."""
    # Carry over existing messages if sender already translated them
    if "messages" in body:
        return list(body["messages"])

    messages: list[dict] = []

    # Optional system instructions field
    instructions = body.get("instructions")
    if instructions and isinstance(instructions, str):
        messages.append({"role": "system", "content": instructions})

    inp = body.get("input", "")
    if isinstance(inp, str):
        messages.append({"role": "user", "content": inp})
    elif isinstance(inp, list):
        for item in inp:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type", "")
            if item_type == "function_call_output":
                # ZeroClaw tool result → tool message
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": item.get("call_id", ""),
                        "content": str(item.get("output", "")),
                    }
                )
            else:
                # Regular message or input_text item
                role = item.get("role", "user")
                content = item.get("content", "")
                if isinstance(content, list):
                    # Extract text from content blocks
                    texts = [
                        c.get("text", "")
                        for c in content
                        if isinstance(c, dict) and c.get("type") in ("input_text", "text")
                    ]
                    content = " ".join(texts)
                messages.append({"role": role, "content": content})
    return messages


def _chat_response_to_responses(chat_resp: dict) -> dict:
    """Convert chat completions response dict to OpenAI Responses API format."""
    output: list[dict] = []
    for choice in chat_resp.get("choices", []):
        msg = choice.get("message", {})
        tool_calls = msg.get("tool_calls")
        content = msg.get("content")
        if tool_calls:
            for tc in tool_calls:
                fn = tc.get("function", {})
                output.append(
                    {
                        "type": "function_call",
                        "id": f"fc_{uuid.uuid4().hex[:12]}",
                        "call_id": tc.get("id", f"call_{uuid.uuid4().hex[:12]}"),
                        "name": fn.get("name", ""),
                        "arguments": fn.get("arguments", "{}"),
                    }
                )
        elif content is not None:
            output.append(
                {
                    "type": "message",
                    "id": f"msg_{uuid.uuid4().hex[:12]}",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": content}],
                }
            )
    return {
        "id": f"resp_{uuid.uuid4().hex[:12]}",
        "object": "response",
        "created_at": int(time.time()),
        "model": chat_resp.get("model", "command-router"),
        "output": output,
        "status": "completed",
        "usage": chat_resp.get("usage", {}),
    }


# ── Main endpoints ────────────────────────────────────────────────────


@app.post("/v1/responses", response_model=None)
async def responses_endpoint(raw_request: Request) -> Response:
    """OpenAI Responses API endpoint — translates to/from chat completions.

    ZeroClaw's `custom:` provider tries this endpoint first before falling
    back to /v1/chat/completions. Implementing it avoids the fallback round-
    trip and lets all vehicle commands reach the router on the first attempt.
    """
    body = await raw_request.json()
    # Build a chat-completions-style body
    chat_body = dict(body)
    chat_body["messages"] = _responses_input_to_messages(body)
    chat_body.pop("input", None)
    chat_body.pop("instructions", None)
    chat_body.pop("previous_response_id", None)

    if AI_MODE == "gemma":
        result = await _handle_gemma_hybrid(chat_body)
    else:
        result = _handle_command_mode(chat_body)

    # Unwrap Response objects (e.g. raw Ollama proxy response)
    if isinstance(result, Response):
        try:
            chat_resp = json.loads(result.body)
        except Exception:
            chat_resp = {}
    else:
        chat_resp = result

    responses_resp = _chat_response_to_responses(chat_resp)
    return Response(
        content=json.dumps(responses_resp),
        status_code=200,
        media_type="application/json",
    )


@app.post("/v1/chat/completions", response_model=None)
async def chat_completions(raw_request: Request) -> Response | dict:
    """OpenAI-compatible chat completions endpoint.

    In command mode: deterministic command matching.
    In gemma mode: proxy to Ollama (stripping incompatible tool schemas).
    """
    body = await raw_request.json()

    # ── Gemma hybrid mode ─────────────────────────────────────────────
    # Vehicle commands are handled deterministically (reliable).
    # Unrecognized messages are forwarded to Ollama/Gemma for natural
    # language chat (tool schemas sanitized for Ollama compatibility).
    if AI_MODE == "gemma":
        return await _handle_gemma_hybrid(body)

    # ── Command mode: deterministic matching ─────────────────────────
    return _handle_command_mode(body)


def _trim_messages_for_ollama(messages: list[dict], max_chars: int = 8000) -> list[dict]:
    """Keep context bounded to avoid oversized prompt failures in Ollama.

    Preserves the first system message and then packs the newest messages
    from the end until the character budget is reached.
    """
    if not messages:
        return []

    system_msg = None
    remaining: list[dict] = []
    for msg in messages:
        if system_msg is None and msg.get("role") == "system":
            system_msg = msg
        else:
            remaining.append(msg)

    selected: list[dict] = []
    used = len(str(system_msg.get("content", ""))) if isinstance(system_msg, dict) else 0
    for msg in reversed(remaining):
        content = msg.get("content")
        size = len(content) if isinstance(content, str) else len(json.dumps(content or ""))
        if used + size > max_chars:
            break
        selected.append(msg)
        used += size

    selected.reverse()
    if system_msg is not None:
        return [system_msg, *selected]
    return selected


async def _forward_to_ollama(body: dict) -> Response | dict:
    """Forward to Ollama for natural language chat.

    If Ollama is unavailable or returns an error, returns a 200 fallback
    message so ZeroClaw does not retry (a retry would just time out again).
    """
    fwd = dict(body)
    fwd["messages"] = _trim_messages_for_ollama(body.get("messages", []))
    # Always override model — ZeroClaw sends "command-router" which Ollama doesn't know
    fwd["model"] = os.environ.get("OLLAMA_MODEL", "gemma2:2b")
    # Drop tools entirely — most Ollama models (incl. gemma2) reject requests
    # that include tool schemas.  Vehicle commands are handled deterministically
    # before this point, so tool calling is never needed for the Ollama fallback.
    fwd.pop("tools", None)
    fwd.pop("tool_choice", None)
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/v1/chat/completions",
                json=fwd,
                headers={"Content-Type": "application/json"},
            )
        if resp.status_code < 400:
            return Response(
                content=resp.content,
                status_code=resp.status_code,
                media_type="application/json",
            )
        logger.warning("Ollama returned %s: %s", resp.status_code, resp.text[:200])
    except Exception as e:
        logger.warning("Ollama unavailable: %s", e)

    # Ollama failed — return a deterministic fallback so ZeroClaw does not retry.
    return _make_text_response(
        "I can only handle vehicle commands right now. "
        "Reply with a number or command from the menu, or type 'menu' to see options."
    )


async def _handle_gemma_hybrid(body: dict) -> Response | dict:
    """Hybrid gemma mode: deterministic vehicle commands + Ollama for chat.

    1. Vehicle discovery and selection are handled deterministically.
    2. Recognized vehicle commands (numbers, keywords) produce tool_calls.
    3. Unrecognized input is forwarded to Ollama for natural language.
    """
    messages = body.get("messages", [])
    session_key = _session_key_from_messages(messages)
    session = _get_session(session_key)
    user_text = _extract_last_user_message(messages)
    tool_results = _extract_tool_results(messages)
    has_fresh_tool_result = _has_fresh_tool_result(messages)

    # Handle tool results (second call after ZeroClaw executed tool)
    pending = session.get("pending_command")
    if tool_results and pending and has_fresh_tool_result:
        if pending == "_discover":
            return _handle_discovery_result(messages, session)
        if pending in {
            "_verify_lock",
            "_verify_unlock",
            "_verify_lock_retry",
            "_verify_unlock_retry",
        }:
            previous_pending = pending
            result = _handle_verify_write_result(messages, pending, session)
            if session.get("pending_command") == previous_pending:
                session.pop("pending_command", None)
            return result
        previous_pending = pending
        result = _handle_tool_result(messages, pending, session)
        if session.get("pending_command") == previous_pending:
            session.pop("pending_command", None)
        return result

    # First interaction — discover vehicles
    if "vehicle_id" not in session and not session.get("vehicles"):
        return _handle_first_interaction(session)

    # Vehicle selection pending
    vehicles = session.get("vehicles", [])
    if session.get("awaiting_vehicle_selection") and vehicles:
        selection = _handle_vehicle_selection(user_text, session, vehicles)
        if selection:
            return selection

    # No vehicle selected yet
    if "vehicle_id" not in session:
        return _handle_first_interaction(session)

    # Pending owner confirmation? Resolve confirm/cancel before normal parsing.
    confirm_result = _handle_pending_confirm(user_text, session)
    if confirm_result is not None:
        return confirm_result

    # Try deterministic command matching first
    command = router.parse_command(user_text, powerwall_mode=_is_powerwall_session(session))
    if command == router.MAIN_MENU:
        return _handle_main_menu(session)
    if command == router.HELP:
        return _make_text_response(_menu_text_for_session(session))

    if command is not None:
        # Recognized vehicle command — handle deterministically
        if _is_write_command(command):
            return _handle_write_command(command, session)
        session["pending_command"] = command
        return _build_vehicle_tool_call(command, session["vehicle_id"])

    # Vehicle switch? (e.g. user types "Kia" while in a Tesla session)
    switch = _try_vehicle_switch(user_text, session)
    if switch is not None:
        return switch

    # Greeting → acknowledge with current vehicle context
    if _is_greeting(user_text):
        return _greeting_response(session)

    # Unrecognized input — forward to Ollama for natural language chat
    return await _forward_to_ollama(body)


def _handle_command_mode(body: dict) -> dict:
    """Pure command mode: all input goes through deterministic matching."""
    request = ChatCompletionRequest(**body)
    messages = request.messages
    session_key = _session_key_from_messages(messages)
    session = _get_session(session_key)
    user_text = _extract_last_user_message(messages)
    tool_results = _extract_tool_results(messages)
    has_fresh_tool_result = _has_fresh_tool_result(messages)

    # Step 1: Handle tool results (second call after ZeroClaw executed tool)
    pending = session.get("pending_command")
    if tool_results and pending and has_fresh_tool_result:
        if pending == "_discover":
            return _handle_discovery_result(messages, session)
        if pending in {
            "_verify_lock",
            "_verify_unlock",
            "_verify_lock_retry",
            "_verify_unlock_retry",
        }:
            previous_pending = pending
            result = _handle_verify_write_result(messages, pending, session)
            if session.get("pending_command") == previous_pending:
                session.pop("pending_command", None)
            return result
        previous_pending = pending
        result = _handle_tool_result(messages, pending, session)
        if session.get("pending_command") == previous_pending:
            session.pop("pending_command", None)
        return result

    # Step 2: First interaction — discover vehicles
    if "vehicle_id" not in session and not session.get("vehicles"):
        return _handle_first_interaction(session)

    # Step 3: Vehicle selection pending
    vehicles = session.get("vehicles", [])
    if session.get("awaiting_vehicle_selection") and vehicles:
        selection = _handle_vehicle_selection(user_text, session, vehicles)
        if selection:
            return selection

    # Step 4: No vehicle selected yet
    if "vehicle_id" not in session:
        return _handle_first_interaction(session)

    # Step 5: Parse command
    command = router.parse_command(user_text, powerwall_mode=_is_powerwall_session(session))
    if command == router.MAIN_MENU:
        return _handle_main_menu(session)
    if command == router.HELP:
        return _make_text_response(_menu_text_for_session(session))

    if command is not None:
        # Step 6: Execute writes inside command-router; reads stay as tool calls.
        if _is_write_command(command):
            return _handle_write_command(command, session)
        session["pending_command"] = command
        return _build_vehicle_tool_call(command, session["vehicle_id"])

    # Vehicle switch? (e.g. user types "Tesla" while in a Kia session)
    switch = _try_vehicle_switch(user_text, session)
    if switch is not None:
        return switch

    # Greeting → acknowledge with current vehicle context
    if _is_greeting(user_text):
        return _greeting_response(session)

    return _make_text_response(_menu_text_for_session(session))


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "command-router"}
