# Alexa Extension

Amazon Alexa Skill for controlling your vehicle via voice commands like "Alexa, ask UniClaw for my battery level."

## Architecture

```
[Alexa Cloud] --> [Alexa Skill Webhook :8443] --> [Vehicle API :8100] --> [Vehicle Provider]
```

- FastAPI service implementing the Alexa Skills Kit webhook
- Receives Alexa intents, maps them to Vehicle API calls
- Returns speech responses via `ask-sdk-core`
- Auto-discovers all vehicles regardless of provider

## Supported Intents

| Intent | Example Phrases |
|--------|----------------|
| `GetStatusIntent` | "What's my battery level?", "Check my car" |
| `LockVehicleIntent` | "Lock my car" |
| `UnlockVehicleIntent` | "Unlock my car" (asks for confirmation) |
| `StartClimateIntent` | "Warm up my car", "Cool down my car" |
| `StopClimateIntent` | "Turn off the climate" |
| `StartChargeIntent` | "Start charging" |
| `StopChargeIntent` | "Stop charging" |
| `GetLocationIntent` | "Where is my car?" |
| `SelectVehicleIntent` | "Use my Tesla" (for multi-vehicle accounts) |

## Quick Start

Run the interactive setup script from the repo root:

```bash
./extensions/alexa/setup.sh
```

This will:
1. Check prerequisites (Docker, `.env`, vehicle service)
2. Prompt for your Alexa Skill ID
3. Build and start the extension container
4. Verify the health endpoint

## Manual Setup

### 1. Start the extension

```bash
docker compose --profile alexa up -d
```

This starts the Alexa webhook on port 8443 alongside the vehicle service.

### 2. Configure Alexa Developer Console

1. Go to [developer.amazon.com/alexa](https://developer.amazon.com/alexa) and create a new Custom Skill
2. Set the endpoint to your server's URL: `https://your-domain:8443/alexa`
3. Import the intent schema from `skill.json` (or configure intents manually)
4. Set `ALEXA_SKILL_ID` in `.env` to your skill's ID for request verification

### 3. Environment Variables

| Variable | Description |
|----------|-------------|
| `VEHICLE_API_TOKEN` | Bearer token (same as vehicle service) |
| `VEHICLE_SERVICE_URL` | Vehicle API URL (default: `http://vehicle-service:8100`) |
| `ALEXA_SKILL_ID` | Your Alexa skill ID (for request verification) |

> **Note:** For production, your server needs a valid SSL certificate and must be reachable from the internet on port 8443.

## Development

The extension has a `/alexa/dev` endpoint that skips Alexa signature verification for local testing:

```bash
curl -X POST http://localhost:8443/alexa/dev \
  -H "Content-Type: application/json" \
  -d '{"request": {"type": "IntentRequest", "intent": {"name": "GetStatusIntent"}}}'
```

## File Structure

```
extensions/alexa/
├── Dockerfile
├── requirements.txt
├── setup.sh               # Interactive setup script
├── skill.json             # Alexa skill manifest
└── src/
    ├── main.py            # FastAPI app (webhook endpoint)
    ├── intents.py         # Intent handlers (GetStatus, Lock, Unlock, etc.)
    ├── vehicle_api.py     # HTTP client for Vehicle API
    └── speech.py          # Response text templates
```
