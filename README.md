# EV9 Automation

Control your Kia EV9 electric vehicle via WhatsApp. Send natural language messages like "What's my battery level?" or "Lock the car" and get instant responses.

## Architecture

```
WhatsApp (phone)
    |
    v
ZeroClaw (AI agent + WhatsApp Web)
    |
    v
Kia API Service (FastAPI on port 8100)
    |
    v
Kia Connect Cloud API
    |
    v
Your EV9
```

**Two Docker containers:**

| Service | Description | Port |
|---------|-------------|------|
| `kia-service` | FastAPI wrapper around the Kia Connect USA API | 8100 |
| `zeroclaw` | AI agent with native WhatsApp Web support (built from source with `--features whatsapp-web`) | 3000 |

## Prerequisites

- Docker and Docker Compose v2
- A Kia Connect account (USA) with an EV9
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com))
- WhatsApp on your phone

## Quick Start

```bash
# 1. Clone the repo
git clone https://github.com/your-user/EV9-automation.git
cd EV9-automation

# 2. Create your .env file
cp .env.example .env
# Edit .env with your credentials (see Configuration below)

# 3. Create the secrets directory
mkdir -p secrets

# 4. Build and start (first build takes ~20 min for ZeroClaw Rust compilation)
docker compose up -d

# 5. Watch the logs for the WhatsApp pairing code
docker compose logs -f zeroclaw
```

## Configuration

Copy `.env.example` to `.env` and fill in:

| Variable | Description |
|----------|-------------|
| `KIA_USERNAME` | Your Kia Connect email |
| `KIA_PASSWORD` | Your Kia Connect password (or use `KIA_PASSWORD_ENCRYPTED`) |
| `KIA_VEHICLE_ID` | Your vehicle ID (found after first login via `/vehicle/list`) |
| `KIA_API_TOKEN` | A random bearer token to protect the local API |
| `ANTHROPIC_API_KEY` | Your Anthropic API key |
| `WHATSAPP_PHONE` | Your phone number (digits only, with country code) |
| `WHATSAPP_ALLOWED` | Same number in E.164 format (e.g. `+11234567890`) |
| `WHATSAPP_ALLOWED_CHAT` | (Optional) Restrict to a single WhatsApp group JID |

## Encrypting Secrets

By default, `KIA_PASSWORD` is stored in plaintext in `.env`. To encrypt it:

```bash
# Encrypt the password in your .env file
docker compose run --rm --build encrypt
```

This will:
1. Generate an encryption key in `secrets/encryption.key` (if not already present)
2. Replace `KIA_PASSWORD=...` with `KIA_PASSWORD_ENCRYPTED=...` in your `.env`
3. The service decrypts it automatically at startup using the key

**Important:** Keep `secrets/encryption.key` safe. If you lose it, set a new `KIA_PASSWORD` and re-encrypt.

## First-Time Setup

### 1. WhatsApp Pairing

After starting the containers, check the ZeroClaw logs:

```bash
docker compose logs -f zeroclaw
```

Look for the pair code:

```
WhatsApp Web pair code received: ABCD1234
```

On your phone: **WhatsApp > Settings > Linked Devices > Link a Device > Link with phone number instead** and enter the code.

### 2. Kia Authentication

The Kia service will attempt to log in on startup. Kia Connect requires a one-time OTP code sent to your email.

Check if OTP is pending:

```bash
curl -s localhost:8100/auth/status -H "Authorization: Bearer YOUR_TOKEN"
```

Submit the OTP code from your email:

```bash
curl -s -X POST localhost:8100/auth/otp \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"code": "123456"}'
```

After authentication, the session is persisted and automatically refreshed every 4 hours to avoid re-authentication.

### 3. Find Your Vehicle ID

If you don't know your vehicle ID:

```bash
curl -s localhost:8100/vehicle/list -H "Authorization: Bearer YOUR_TOKEN"
```

Update `KIA_VEHICLE_ID` in `.env` and restart.

## What You Can Do

Send these via WhatsApp:

| Message | What happens |
|---------|-------------|
| "What's my battery level?" | Returns battery %, range, charging status |
| "Where's my car?" | Returns a Google Maps link |
| "Lock the car" | Sends lock command |
| "Unlock the car" | Asks for confirmation, then unlocks |
| "Warm up the car" | Starts climate at 72F for 10 min |
| "Cool down the car" | Starts climate at 68F for 10 min |
| "Start charging" | Starts EV charging |
| "Set charge limit to 80%" | Sets AC charge limit |

## Kia API Service Endpoints

All endpoints require `Authorization: Bearer YOUR_TOKEN` header.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check (no auth) |
| GET | `/auth/status` | Authentication status |
| POST | `/auth/login` | Trigger login (may require OTP) |
| POST | `/auth/otp` | Submit OTP code |
| GET | `/vehicle/status` | Battery, doors, climate, location |
| GET | `/vehicle/list` | List vehicles on account |
| POST | `/vehicle/lock` | Lock doors |
| POST | `/vehicle/unlock` | Unlock doors |
| POST | `/vehicle/climate/start` | Start climate control |
| POST | `/vehicle/climate/stop` | Stop climate control |
| POST | `/vehicle/charge/start` | Start charging |
| POST | `/vehicle/charge/stop` | Stop charging |
| POST | `/vehicle/charge/limits` | Set charge limits |
| POST | `/vehicle/refresh` | Force data sync (use sparingly) |
| GET | `/vehicle/action/status` | Check if last command finished |

Interactive API docs available at: `http://localhost:8100/docs`

## Running Tests

```bash
docker compose run --rm test
```

Runs 37 tests covering models, auth logic, and all API endpoints.

## Project Structure

```
EV9-automation/
  Dockerfile              # Multi-stage: kia-service, zeroclaw, test targets
  docker-compose.yml      # Orchestrates services + test/encrypt commands
  .env.example            # Template for environment variables
  secrets/                # Encryption keys (gitignored)
  kia-service/            # FastAPI Kia Connect API wrapper
    kia_service/
      main.py             # API endpoints
      kia_client.py       # Kia Connect USA API client
      auth.py             # Auth manager with OTP flow + session refresh
      models.py           # Request/response models
      config.py           # Settings from environment
      crypto.py           # Fernet encryption for secrets
      errors.py           # Exception classes
    tests/                # pytest test suite
  zeroclaw/               # ZeroClaw AI agent configuration
    config.toml.tmpl      # Agent config template (rendered at startup)
    SOUL.md.tmpl          # Agent personality template (rendered at startup)
    AGENTS.md             # Agent tool reference
    entrypoint.sh         # Renders templates and starts ZeroClaw
```

## Restricting to a WhatsApp Group

By default, ZeroClaw processes messages from all chats. To limit it to a single group (recommended for privacy — prevents your other messages from being sent to Anthropic's API):

1. Create a WhatsApp group for EV9 control (you can be the only member)
2. Send a test message in the group
3. Find the group JID in the logs:
   ```bash
   docker compose logs zeroclaw | grep "WhatsApp Web message"
   # Look for: WhatsApp Web message from +1234... in 120363012345678901@g.us: ...
   ```
4. Set `WHATSAPP_ALLOWED_CHAT` in your `.env`:
   ```
   WHATSAPP_ALLOWED_CHAT=120363012345678901@g.us
   ```
5. Restart: `docker compose restart zeroclaw`

Messages from all other chats and DMs will be silently ignored.

## Security

- **No plaintext secrets in code**: Config templates (`*.tmpl`) use environment variables injected at container startup via `envsubst`. No API tokens or passwords are hardcoded in committed files.
- **Password encryption**: Optional Fernet (AES-128-CBC) encryption for `KIA_PASSWORD` in `.env`. Run `docker compose run --rm --build encrypt` to encrypt.
- **Non-root containers**: The kia-service runs as a dedicated `kia` user.
- **Constant-time token comparison**: Bearer token validation uses `hmac.compare_digest` to prevent timing attacks.
- **Restricted file permissions**: Session data files are written with `0600` permissions.
- **Sensitive data redacted from logs**: OTP codes, session tokens, and refresh tokens are never logged.
- **WhatsApp group isolation**: Set `WHATSAPP_ALLOWED_CHAT` to restrict ZeroClaw to a single group — messages from other chats never reach the LLM.
- **Internal-only networking**: The Kia API service only needs to be reachable by the ZeroClaw container over Docker's internal network.

## Session Persistence

The Kia session is automatically maintained:

1. **On startup**: Reuses saved session from the Docker volume. If expired, refreshes via the saved refresh token. Only requests OTP as a last resort.
2. **Background keepalive**: Refreshes the session every 4 hours to prevent expiration.
3. **Auto-retry**: If a request fails with an auth error, attempts a refresh before invalidating the session.

## Troubleshooting

**ZeroClaw build takes forever**: The first build compiles ZeroClaw from Rust source (~20 min on ARM/Apple Silicon). Subsequent builds use Docker layer caching.

**WhatsApp pair code expired**: Restart ZeroClaw to get a fresh code: `docker compose restart zeroclaw`

**Kia API rate limited**: Kia Connect has aggressive rate limits. Avoid calling `/vehicle/refresh` frequently. The cached status endpoint is preferred.

**OTP keeps being required**: Ensure the Docker volume `kia-session` persists across restarts. Don't use `docker compose down -v` which deletes volumes.

**"session expired" errors**: The background refresh should prevent this. If it happens, the service will automatically attempt to refresh. You may need to provide a new OTP code if the refresh token itself has expired.
