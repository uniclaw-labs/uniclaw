"""UniClaw Alexa Skill — FastAPI webhook for Amazon Alexa."""

import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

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
    yield
    await api_client.close()


app = FastAPI(title="UniClaw Alexa Skill", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "alexa-skill"}


@app.post("/alexa")
async def alexa_webhook(request: Request):
    """Handle incoming Alexa skill requests."""
    body = await request.body()
    response = handler.verify_request_and_dispatch(
        http_request_headers=dict(request.headers),
        http_request_body=body.decode("utf-8"),
    )
    return JSONResponse(content=response)


@app.post("/alexa/dev")
async def alexa_dev_webhook(request: Request):
    """Development endpoint (skips signature verification)."""
    body = await request.json()
    response = skill.invoke(json.dumps(body), None)
    return JSONResponse(content=response)
