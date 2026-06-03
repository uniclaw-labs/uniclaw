# Google Home Extension

Google Home Smart Home Action for controlling your vehicle via Google Assistant commands like "Hey Google, lock my car."

## Architecture

<img src="docs/architecture.svg" alt="Google Home Extension Architecture" width="700" />

- FastAPI service implementing the Google Smart Home fulfillment webhook
- Handles SYNC, QUERY, EXECUTE, and DISCONNECT intents
- Maps vehicles to Smart Home device traits (LockUnlock, OnOff, TemperatureSetting, EnergyStorage)
- Auto-discovers all vehicles regardless of provider
- OAuth2 bearer token verified via `hmac.compare_digest()`
- Rate limited to 30 requests/minute

For detailed text-based diagrams (request flow sequences, temperature conversion, intent mapping), see [docs/architecture.md](docs/architecture.md).

## Smart Home Traits

| Trait | Controls | Commands |
|-------|----------|----------|
| `LockUnlock` | Door locks | Lock, Unlock |
| `OnOff` | Climate control | Start climate, Stop climate |
| `TemperatureSetting` | Climate temperature | Set temperature |
| `EnergyStorage` | Battery / charging | Start charge, Stop charge, Check level |

## Quick Start

Run the interactive setup script from the repo root:

```bash
./extensions/google_home/setup.sh
```

This will:
1. Check prerequisites (Docker, `.env`, vehicle service)
2. Prompt for your Google Project ID and bearer token (or generate one)
3. Build and start the extension container
4. Verify the health endpoint

## Manual Setup

### 1. Start the extension

```bash
docker compose --profile google-home up -d
```

This starts the fulfillment webhook on port 8444 alongside the vehicle service.

### 2. Configure Google Actions Console

1. Go to [console.actions.google.com](https://console.actions.google.com) and create a new Smart Home project
2. Set the fulfillment URL to: `https://your-domain:8444/fulfillment`
3. Configure account linking (if applicable)
4. Set `GOOGLE_PROJECT_ID` and `GOOGLE_HOME_TOKEN` in `.env`

### 3. Environment Variables

| Variable | Description |
|----------|-------------|
| `OAUTH_GOOGLE_HOME_CLIENT_ID` | OAuth2 client id for the vehicle service |
| `OAUTH_GOOGLE_HOME_CLIENT_SECRET` | OAuth2 client secret for the vehicle service |
| `VEHICLE_SERVICE_URL` | Vehicle API URL (default: `http://vehicle-service:8100`) |
| `GOOGLE_PROJECT_ID` | Your Google Actions project ID |
| `GOOGLE_HOME_TOKEN` | OAuth2 bearer token for fulfillment authentication |

> **Note:** For production, your server needs a valid SSL certificate and must be reachable from the internet on port 8444.

## Development

The extension has a `/fulfillment/dev` endpoint for local testing:

```bash
# SYNC — list all vehicles as devices
curl -X POST http://localhost:8444/fulfillment/dev \
  -H "Content-Type: application/json" \
  -d '{"requestId": "test-1", "inputs": [{"intent": "action.devices.SYNC"}]}'

# QUERY — get vehicle status
curl -X POST http://localhost:8444/fulfillment/dev \
  -H "Content-Type: application/json" \
  -d '{"requestId": "test-2", "inputs": [{"intent": "action.devices.QUERY", "payload": {"devices": [{"id": "VEHICLE_ID"}]}}]}'
```

## File Structure

```
extensions/google_home/
├── Dockerfile
├── requirements.txt
├── setup.sh               # Interactive setup script
├── action.json            # Action manifest
├── docs/
│   ├── architecture.svg   # Visual architecture diagram
│   └── architecture.md    # Detailed text-based flow diagrams
└── src/
    ├── main.py            # FastAPI app (fulfillment webhook)
    ├── traits.py          # Smart Home device trait mapping
    ├── vehicle_api.py     # HTTP client for Vehicle API
    └── responses.py       # Google Smart Home response builders
```
