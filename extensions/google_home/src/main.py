"""UniClaw Google Home Action — Smart Home fulfillment webhook."""

import hmac
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from . import responses, traits
from .vehicle_api import VehicleApiClient

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEV_MODE = os.environ.get("DEV_MODE", "false").lower() == "true"
GOOGLE_HOME_TOKEN = os.environ.get("GOOGLE_HOME_TOKEN", "")

if not GOOGLE_HOME_TOKEN and not DEV_MODE:
    logger.warning(
        "GOOGLE_HOME_TOKEN is not set — fulfillment endpoint will reject all requests. "
        "Set GOOGLE_HOME_TOKEN to the OAuth2 bearer token configured in Google Actions Console, "
        "or set DEV_MODE=true for local development."
    )

api_client = VehicleApiClient()


def _verify_google_token(request: Request) -> None:
    """Verify the bearer token on incoming Google Smart Home requests.

    Google sends an OAuth2 access token in the Authorization header.
    This must match the token configured in your Google Actions project.
    """
    if not GOOGLE_HOME_TOKEN:
        raise HTTPException(status_code=503, detail="Google Home token not configured")
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth_header[7:]
    if not hmac.compare_digest(token, GOOGLE_HOME_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid bearer token")


@asynccontextmanager
async def lifespan(app):
    if DEV_MODE:
        logger.warning("DEV_MODE is enabled — /fulfillment/dev endpoint is active (no auth)")
    yield
    await api_client.close()
    await traits.api_client.close()


limiter = Limiter(key_func=get_remote_address)
app = FastAPI(title="UniClaw Google Home Action", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "google-home-action"}


@app.post("/fulfillment")
@limiter.limit("30/minute")
async def fulfillment(request: Request):
    """Google Smart Home fulfillment webhook.

    Handles SYNC, QUERY, EXECUTE, and DISCONNECT intents.
    Requires a valid bearer token in the Authorization header.
    """
    _verify_google_token(request)
    return await _handle_fulfillment(request)


async def _handle_fulfillment(request: Request):
    """Process a verified fulfillment request."""
    body = await request.json()
    request_id = body.get("requestId", "")

    inputs = body.get("inputs", [])
    if not inputs:
        return JSONResponse(content=responses.error_response(request_id))

    intent = inputs[0].get("intent", "")
    payload = inputs[0].get("payload", {})

    logger.info("Google Home intent: %s", intent)

    if intent == "action.devices.SYNC":
        return await _handle_sync(request_id)
    elif intent == "action.devices.QUERY":
        return await _handle_query(request_id, payload)
    elif intent == "action.devices.EXECUTE":
        return await _handle_execute(request_id, payload)
    elif intent == "action.devices.DISCONNECT":
        return JSONResponse(content=responses.disconnect_response(request_id))
    else:
        return JSONResponse(content=responses.error_response(request_id, "protocolError"))


async def _handle_sync(request_id: str):
    """Handle SYNC — return all connected vehicles as devices."""
    try:
        vehicles = await api_client.list_vehicles()
        devices = [traits.vehicle_to_device(v) for v in vehicles]
        return JSONResponse(content=responses.sync_response(request_id, devices))
    except Exception:
        logger.exception("SYNC failed")
        return JSONResponse(content=responses.error_response(request_id))


async def _handle_query(request_id: str, payload: dict):
    """Handle QUERY — return state for requested devices."""
    device_states = {}
    for device in payload.get("devices", []):
        device_id = device.get("id", "")
        result = await traits.handle_query(device_id)
        if not result.get("online"):
            logger.warning("QUERY failed for device %s", _sanitize_id(device_id))
        device_states[device_id] = result
    return JSONResponse(content=responses.query_response(request_id, device_states))


async def _handle_execute(request_id: str, payload: dict):
    """Handle EXECUTE — run commands on devices."""
    command_results = []
    for cmd_group in payload.get("commands", []):
        device_ids = [d["id"] for d in cmd_group.get("devices", [])]
        for execution in cmd_group.get("execution", []):
            command = execution.get("command", "")
            params = execution.get("params", {})
            for device_id in device_ids:
                result = await traits.handle_execute(device_id, command, params)
                if result.get("status") == "SUCCESS":
                    command_results.append(
                        {
                            "ids": [device_id],
                            "status": "SUCCESS",
                            "states": result.get("states", {}),
                        }
                    )
                else:
                    error_code = result.get("errorCode", "transientError")
                    logger.warning(
                        "EXECUTE %s failed for %s: %s",
                        command,
                        _sanitize_id(device_id),
                        error_code,
                    )
                    command_results.append(
                        {
                            "ids": [device_id],
                            "status": "ERROR",
                            "errorCode": error_code,
                        }
                    )
    return JSONResponse(content=responses.execute_response(request_id, command_results))


def _sanitize_id(value: str) -> str:
    """Strip newlines and truncate for safe logging."""
    return value.replace("\n", "").replace("\r", "")[:64]


if DEV_MODE:

    @app.post("/fulfillment/dev")
    async def fulfillment_dev(request: Request):
        """Development-only endpoint (skips token verification).

        Only registered when DEV_MODE=true. Never enable in production.
        """
        return await _handle_fulfillment(request)
