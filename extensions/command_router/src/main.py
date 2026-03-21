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

import httpx
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel

from . import formatter, router

logger = logging.getLogger(__name__)

app = FastAPI(title="UniClaw Command Router", version="1.0.0")

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")
VEHICLE_API_TOKEN = os.environ.get("VEHICLE_API_TOKEN", "")

# ── Proxy mode (gemma) ──────────────────────────────────────────────
# When AI_MODE=gemma, forward requests to Ollama after stripping tools.
AI_MODE = os.environ.get("AI_MODE", "command")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")

# ── Session state ────────────────────────────────────────────────────
# In-memory per-conversation state. Keyed by a hash of the system prompt
# content (stable per ZeroClaw channel-user session).
# Stores the selected vehicle_id for multi-vehicle users.

_sessions: dict[str, dict] = {}

_SESSION_TTL = 3600  # 1 hour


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
    # Use hash of system prompt — stable per channel-user
    raw = "".join(system_msgs)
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


def _auth_headers() -> dict[str, str]:
    if VEHICLE_API_TOKEN:
        return {"Authorization": f"Bearer {VEHICLE_API_TOKEN}"}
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


def _get_vehicle_meta(session: dict) -> dict:
    """Look up vehicle year/model from the session's vehicles list."""
    vid = session.get("vehicle_id")
    for v in session.get("vehicles", []):
        if v.get("id") == vid:
            return v
    return {}


def _is_powerwall_session(session: dict) -> bool:
    """Return True when selected vehicle appears to be a Tesla Powerwall."""
    vehicle_id = str(session.get("vehicle_id") or "")
    if vehicle_id.startswith("tesla_pw_"):
        return True
    vehicle_meta = _get_vehicle_meta(session)
    model = str(vehicle_meta.get("model") or "").lower()
    return "powerwall" in model


def _menu_text_for_session(session: dict) -> str:
    return router.get_menu_text(powerwall_mode=_is_powerwall_session(session))


def _handle_tool_result(messages: list[dict], command: str, session: dict) -> dict:
    """Process the tool result and format a human-readable response."""
    tool_results = _extract_tool_results(messages)
    menu_text = _menu_text_for_session(session)
    if not tool_results:
        return _make_text_response("No result received. " + menu_text)

    last_result = tool_results[-1]
    content = last_result.get("content", "")
    data = _extract_json_body(content) if isinstance(content, str) else content

    if data is None:
        return _make_text_response(
            formatter.format_command_result(command, False) + "\n\n" + menu_text
        )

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
        text = formatter.format_command_result(command, True)
    else:
        text = "Done."

    return _make_text_response(text + "\n\n" + menu_text)


def _handle_vehicle_selection(text: str, session: dict, vehicles: list[dict]) -> dict | None:
    """If user is in vehicle selection state, handle their choice.

    Returns a response dict if handled, None if not in selection state.
    """
    if not session.get("awaiting_vehicle_selection"):
        return None

    stripped = text.strip()
    try:
        idx = int(stripped) - 1
        if 0 <= idx < len(vehicles):
            v = vehicles[idx]
            session["vehicle_id"] = v["id"]
            session["vehicle_name"] = v.get("name") or v.get("model") or "Your car"
            session["awaiting_vehicle_selection"] = False
            return _make_text_response(
                f"Selected: {session['vehicle_name']}\n\n{_menu_text_for_session(session)}"
            )
    except (ValueError, TypeError):
        pass

    return _make_text_response(formatter.format_vehicle_menu(vehicles))


def _handle_first_interaction(session: dict) -> dict:
    """First call — need to discover vehicles via tool call."""
    session["pending_command"] = "_discover"
    headers = _auth_headers()
    return _make_tool_call_response(
        "http_request",
        {
            "method": "GET",
            "url": f"{VEHICLE_SERVICE_URL}/vehicles",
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
        return _make_text_response(
            f"Connected to {session['vehicle_name']}.\n\n{_menu_text_for_session(session)}"
        )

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
    return _make_text_response("Let's pick a different vehicle.\n\n" + formatter.format_vehicle_menu(vehicles))


def _handle_main_menu(session: dict) -> dict:
    """Return to the top-level vehicle selection menu."""
    session.pop("pending_command", None)
    session.pop("vehicle_id", None)
    session.pop("vehicle_name", None)

    vehicles = session.get("vehicles", [])
    if not vehicles:
        return _handle_first_interaction(session)

    session["awaiting_vehicle_selection"] = True
    return _make_text_response(formatter.format_vehicle_menu(vehicles))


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


# ── Main endpoint ────────────────────────────────────────────────────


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


async def _forward_to_ollama(body: dict) -> Response:
    """Sanitize tool schemas and forward to Ollama."""
    if "tools" in body:
        body["tools"] = [_sanitize_tool_schema(t) for t in body["tools"]]
    # Always override model — ZeroClaw sends "command-router" which Ollama doesn't know
    body["model"] = os.environ.get("OLLAMA_MODEL", "gemma2:2b")
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{OLLAMA_URL}/v1/chat/completions",
            json=body,
            headers={"Content-Type": "application/json"},
        )
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type="application/json",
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

    # Handle tool results (second call after ZeroClaw executed tool)
    pending = session.get("pending_command")
    if tool_results and pending:
        if pending == "_discover":
            return _handle_discovery_result(messages, session)
        result = _handle_tool_result(messages, pending, session)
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

    # Try deterministic command matching first
    command = router.parse_command(user_text, powerwall_mode=_is_powerwall_session(session))
    if command == router.MAIN_MENU:
        return _handle_main_menu(session)
    if command == router.HELP:
        return _make_text_response(_menu_text_for_session(session))

    if command is not None:
        # Recognized vehicle command — handle deterministically
        vehicle_id = session["vehicle_id"]
        method, url, api_body = router.build_api_call(command, vehicle_id, VEHICLE_SERVICE_URL)
        session["pending_command"] = command
        headers = _auth_headers()
        arguments: dict = {"method": method, "url": url, "headers": headers}
        if api_body is not None:
            arguments["body"] = api_body
        return _make_tool_call_response("http_request", arguments)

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

    # Step 1: Handle tool results (second call after ZeroClaw executed tool)
    pending = session.get("pending_command")
    if tool_results and pending:
        if pending == "_discover":
            return _handle_discovery_result(messages, session)
        result = _handle_tool_result(messages, pending, session)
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
    if command is None or command == router.HELP:
        return _make_text_response(_menu_text_for_session(session))

    # Step 6: Build API call and return tool_call
    vehicle_id = session["vehicle_id"]
    method, url, req_body = router.build_api_call(command, vehicle_id, VEHICLE_SERVICE_URL)

    session["pending_command"] = command
    headers = _auth_headers()
    arguments: dict = {"method": method, "url": url, "headers": headers}
    if req_body is not None:
        arguments["body"] = req_body

    return _make_tool_call_response("http_request", arguments)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "command-router"}
