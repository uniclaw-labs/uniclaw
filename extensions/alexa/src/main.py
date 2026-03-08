"""UniClaw Alexa Skill — FastAPI webhook for Amazon Alexa."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_webservice_support.webservice_handler import WebserviceSkillHandler

from .intents import (
    LaunchRequestHandler,
    GetStatusIntentHandler,
    LockVehicleIntentHandler,
    UnlockVehicleIntentHandler,
    StartClimateIntentHandler,
    StopClimateIntentHandler,
    StartChargeIntentHandler,
    StopChargeIntentHandler,
    GetLocationIntentHandler,
    SelectVehicleIntentHandler,
    HelpIntentHandler,
    CancelStopIntentHandler,
    SessionEndedRequestHandler,
    api_client,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEV_MODE = os.environ.get("DEV_MODE", "false").lower() == "true"

# Build the Alexa skill
sb = SkillBuilder()
sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(GetStatusIntentHandler())
sb.add_request_handler(LockVehicleIntentHandler())
sb.add_request_handler(UnlockVehicleIntentHandler())
sb.add_request_handler(StartClimateIntentHandler())
sb.add_request_handler(StopClimateIntentHandler())
sb.add_request_handler(StartChargeIntentHandler())
sb.add_request_handler(StopChargeIntentHandler())
sb.add_request_handler(GetLocationIntentHandler())
sb.add_request_handler(SelectVehicleIntentHandler())
sb.add_request_handler(HelpIntentHandler())
sb.add_request_handler(CancelStopIntentHandler())
sb.add_request_handler(SessionEndedRequestHandler())

skill = sb.create()
handler = WebserviceSkillHandler(skill=skill)


@asynccontextmanager
async def lifespan(app):
    if DEV_MODE:
        logger.warning("DEV_MODE is enabled — /alexa/dev endpoint is active (no signature verification)")
    yield
    api_client.close()


limiter = Limiter(key_func=get_remote_address)
app = FastAPI(title="UniClaw Alexa Skill", version="1.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "alexa-skill"}


@app.post("/alexa")
@limiter.limit("30/minute")
async def alexa_webhook(request: Request):
    """Handle incoming Alexa skill requests (with signature verification).

    The Alexa SDK is synchronous, so we run it in a thread to avoid
    blocking the event loop.
    """
    body = await request.body()
    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(
        None,
        partial(
            handler.verify_request_and_dispatch,
            http_request_headers=dict(request.headers),
            http_request_body=body.decode("utf-8"),
        ),
    )
    return JSONResponse(content=response)


if DEV_MODE:
    @app.post("/alexa/dev")
    async def alexa_dev_webhook(request: Request):
        """Development-only endpoint (skips signature verification).

        Only registered when DEV_MODE=true. Never enable in production.
        """
        body = await request.json()
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None, partial(skill.invoke, json.dumps(body), None)
        )
        return JSONResponse(content=response)
