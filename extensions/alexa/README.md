# Alexa Extension

Amazon Alexa Skill for controlling your vehicle via voice commands like "Alexa, ask UniClaw for my battery level."

## Architecture

<img src="docs/architecture.svg" alt="Alexa Extension Architecture" width="700" />

- FastAPI service implementing the Alexa Skills Kit webhook
- Receives Alexa intents, maps them to Vehicle API calls
- Returns speech responses via `ask-sdk-core`
- Alexa SDK is synchronous — runs in a thread pool via `run_in_executor()`
- Auto-discovers all vehicles regardless of provider
- Alexa request signatures verified using your Skill ID (HMAC-SHA256)
- Rate limited to 30 requests/minute

For detailed text-based diagrams (request flow sequences, multi-vehicle session handling), see [docs/architecture.md](docs/architecture.md).

## Supported Intents

| Intent | Example Phrases |
|--------|----------------|
| `GetStatusIntent` | "What's my battery level?", "Check my car" |
| `LockVehicleIntent` | "Lock my car" |
| `UnlockVehicleIntent` | "Unlock my car" (asks for confirmation) |
| `StartClimateIntent` | "Warm up my car", "Start climate at 72 degrees" |
| `StopClimateIntent` | "Turn off the climate" |
| `StartChargeIntent` | "Start charging" |
| `StopChargeIntent` | "Stop charging" |
| `GetLocationIntent` | "Where is my car?" |
| `SelectVehicleIntent` | "Use my Tesla" (for multi-vehicle accounts) |

## Prerequisites

- Docker and Docker Compose v2
- Completed main setup (`./setup.sh`) with vehicle service configured
- An [Amazon Developer Account](https://developer.amazon.com)

## Setup Guide

### Step 1: Create the Alexa Skill

1. Go to the [Alexa Developer Console](https://developer.amazon.com/alexa/console/ask)
2. Click **Create Skill**
3. Choose **Custom** model and **Provision your own** hosting (not Lambda)
4. Copy the **Skill ID** from the skill settings (format: `amzn1.ask.skill.xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`)

### Step 2: Import the Interaction Model

1. In your skill, go to **Build** > **Interaction Model** > **JSON Editor**
2. Paste the contents of `skill.json` from this directory
3. Click **Save**, then **Build Model** (takes about a minute)

### Step 3: Run the Setup Script

From the repo root:

```bash
./extensions/alexa/setup.sh
```

This will:
1. Check prerequisites (Docker, `.env`, vehicle API token)
2. Prompt for your Alexa Skill ID and save it to `.env`
3. Build and start the Alexa extension container
4. Verify the health endpoint

### Step 4: Expose the Webhook with Cloudflare Tunnel (Recommended)

Alexa requires a public HTTPS endpoint. Cloudflare Tunnel is the recommended approach because it keeps your server behind NAT with no open inbound ports.

**Install cloudflared:**

```bash
brew install cloudflared    # macOS
# or: sudo apt install cloudflared   # Debian/Ubuntu
```

**Option A: Named Tunnel (Recommended for production)**

Named tunnels provide a stable subdomain tied to your Cloudflare account:

```bash
# One-time setup
cloudflared tunnel login                    # Authorize with Cloudflare
cloudflared tunnel create uniclaw-alexa   # Create the tunnel
cloudflared tunnel route dns uniclaw-alexa alexa.yourdomain.com  # Point DNS

# Run the tunnel
cloudflared tunnel run --url http://localhost:8443 uniclaw-alexa
```

Then set your Alexa endpoint to: `https://alexa.yourdomain.com/alexa`

**Option B: Quick Tunnel (For testing only)**

Quick tunnels require no account setup but the URL changes on every restart:

```bash
cloudflared tunnel --url http://localhost:8443
# Outputs: https://random-words.trycloudflare.com
```

Then set your Alexa endpoint to: `https://random-words.trycloudflare.com/alexa`

### Step 5: Configure the Alexa Endpoint

1. In the Alexa Developer Console, go to **Build** > **Endpoint**
2. Select **HTTPS**
3. Set the **Default Region** URL to your tunnel URL + `/alexa`
4. For SSL certificate, select: **"My development endpoint is a sub-domain of a domain that has a wildcard certificate from a certificate authority"**
5. Click **Save Endpoints**

### Step 6: Test

1. Go to the **Test** tab in the Alexa Console
2. Change the dropdown from "Off" to **Development**
3. Type: `ask auto pilot to check my car`

## Security

### What protects you

| Layer | Protection |
|-------|-----------|
| **Alexa signature verification** | Every request is verified against your `ALEXA_SKILL_ID` using HMAC-SHA256. Forged requests are rejected. |
| **Cloudflare Tunnel** | No inbound ports opened on your firewall. Traffic flows outbound only through an encrypted tunnel. |
| **OAuth2 client credentials** | The Alexa container authenticates to the Vehicle API by exchanging `OAUTH_ALEXA_CLIENT_ID` / `OAUTH_ALEXA_CLIENT_SECRET` (from `secrets/runtime.env`) for a short-lived scoped JWT. |
| **Rate limiting** | 30 requests/minute per IP via `slowapi`. |
| **Vehicle ID validation** | All vehicle IDs are validated against `^[a-zA-Z0-9_-]+$` before use in URLs (prevents path traversal). |
| **Localhost-only ports** | Both `:8443` (Alexa) and `:8100` (Vehicle API) bind to `127.0.0.1` only. |
| **Non-root containers** | The Alexa container runs as the `alexa` user, not root. |
| **Encrypted secrets** | Credentials are encrypted at rest in `.env` and decrypted to `secrets/runtime.env` at startup. |

### Security best practices

- **Use a named Cloudflare Tunnel** instead of quick tunnels for production. Named tunnels are tied to your account and provide a stable, auditable endpoint.
- **Never expose port 8443 directly** to the internet without a reverse proxy and valid SSL certificate.
- **Keep `ALEXA_SKILL_ID` set** — without it, any Alexa-formatted request would be accepted.
- **Do not enable `DEV_MODE` in production** — the `/alexa/dev` endpoint skips signature verification entirely.
- **Rotate `OAUTH_ALEXA_CLIENT_SECRET` periodically** by re-running `./setup.sh`.

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `ALEXA_SKILL_ID` | Yes | Your Alexa Skill ID for request signature verification |
| `OAUTH_ALEXA_CLIENT_ID` | Yes | OAuth2 client id for the Vehicle API (auto-loaded from `secrets/runtime.env`) |
| `OAUTH_ALEXA_CLIENT_SECRET` | Yes | OAuth2 client secret for the Vehicle API (auto-loaded from `secrets/runtime.env`) |
| `VEHICLE_SERVICE_URL` | No | Vehicle API URL (default: `http://vehicle-service:8100`) |
| `DEV_MODE` | No | Set to `true` to enable `/alexa/dev` endpoint (testing only) |

## Development

The extension has a `/alexa/dev` endpoint that skips Alexa signature verification for local testing. It is only registered when `DEV_MODE=true`:

```bash
# Start with dev mode
DEV_MODE=true docker compose --profile alexa up -d alexa

# Test a launch request
curl -X POST http://localhost:8443/alexa/dev \
  -H "Content-Type: application/json" \
  -d '{"request": {"type": "LaunchRequest"}}'

# Test a status check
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
├── skill.json             # Alexa interaction model (intents + sample utterances)
├── README.md
├── docs/
│   ├── architecture.svg   # Visual architecture diagram
│   └── architecture.md    # Detailed text-based flow diagrams
└── src/
    ├── main.py            # FastAPI app (webhook + thread-pool SDK dispatch)
    ├── intents.py         # Intent handlers (GetStatus, Lock, Unlock, etc.)
    ├── vehicle_api.py     # Synchronous HTTP client for Vehicle API
    └── speech.py          # Response text templates
```
