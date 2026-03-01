# UniClaw

Control your vehicle via WhatsApp or Telegram. Send natural language messages like "What's my battery level?" or "Lock the car" and get instant responses.

**Currently supported:** Kia Connect USA (EV9, EV6, and other Kia/Hyundai EVs) + a demo provider for testing. The multi-provider framework supports multiple vehicles across different providers.

## Architecture

<p align="center">
  <img src="docs/architecture.svg" alt="UniClaw Architecture" width="700" />
</p>

| Component | Technology | Description |
|-----------|------------|-------------|
| **Messaging Channels** | WhatsApp Web, Telegram Bot | Configurable via `ENABLE_*` env vars |
| **AI Agent** | ZeroClaw + Claude Sonnet 4.6 | Natural language understanding, tool use, memory |
| **Vehicle API** | FastAPI (Python) | REST API with auth, rate limiting, encrypted secrets |
| **Vehicle Providers** | Kia Connect USA, Demo | Provider registry with pluggable adapters (extensible to other makes) |
| **Security** | Fernet AES-128-CBC | Auto-encrypted credentials, non-root containers, HMAC tokens |

## Prerequisites

- Docker and Docker Compose v2
- A vehicle provider account (currently: Kia Connect USA) — or use the demo provider for testing
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com))
- WhatsApp and/or Telegram on your phone

## Quick Start

### One-line install

```bash
curl -fsSL https://raw.githubusercontent.com/uniclaw-labs/uniclaw/main/setup.sh | bash
```

The setup script will prompt for your credentials, auto-encrypt your password, generate a secure API token, build the containers, and start everything.

### Manual setup

```bash
# 1. Clone the repo
git clone https://github.com/uniclaw-labs/uniclaw.git
cd uniclaw

# 2. Run the interactive setup
./setup.sh

# Or configure manually:
cp .env.example .env        # Edit .env with your credentials
mkdir -p secrets
docker compose up -d                      # Build & start (encrypts automatically)
docker compose logs -f zeroclaw           # Watch the logs
```

## Configuration

Copy `.env.example` to `.env` and fill in:

### Vehicle Provider (Kia Connect — optional)

| Variable | Description |
|----------|-------------|
| `KIA_USERNAME` | Your Kia Connect email (leave blank for demo-only mode) |
| `KIA_PASSWORD` | Your Kia Connect password (or use `KIA_PASSWORD_ENCRYPTED`) |
| `KIA_VEHICLE_ID` | Your vehicle ID (found after first login via `GET /vehicles`) |
| `KIA_OTP_NOTIFY_TYPE` | OTP delivery method: `EMAIL` or `SMS` |
| `DEMO_ENABLED` | Enable demo provider with fake vehicles (`true`/`false`, default: `false`) |

### Framework

| Variable | Description |
|----------|-------------|
| `VEHICLE_API_TOKEN` | A random bearer token to protect the local API |
| `ANTHROPIC_API_KEY` | Your Anthropic API key |
| `ENABLE_WHATSAPP` | Enable WhatsApp channel (`true`/`false`, default: `true`) |
| `ENABLE_TELEGRAM` | Enable Telegram channel (`true`/`false`, default: `false`) |
| `WHATSAPP_PHONE` | Your phone number (digits only, with country code) |
| `WHATSAPP_ALLOWED` | Same number in E.164 format (e.g. `+11234567890`) |
| `WHATSAPP_ALLOWED_CHAT` | (Optional) Restrict to a single WhatsApp group JID |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token from @BotFather |
| `TELEGRAM_ALLOWED_USER` | Your Telegram user ID or @username |

## Encrypting Secrets

Encryption runs automatically on every `docker compose up`. The `encrypt-decrypt` service:
1. Generates an encryption key in `secrets/encryption.key` (if not already present)
2. Detects and encrypts any sensitive env vars (passwords, tokens, usernames, emails, phone numbers, etc.) — replacing each with its `*_ENCRYPTED` variant in `.env`
3. Generates `secrets/runtime.env` with decrypted values for container use

To encrypt manually (without starting other services):

```bash
docker compose run --rm --build encrypt-decrypt
```

**Important:** Keep `secrets/encryption.key` safe. If you lose it, set new plaintext values in `.env` and re-encrypt.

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

### 2. Vehicle Authentication

The vehicle service will attempt to log in on startup. Kia Connect requires a one-time OTP code sent to your email.

Check if OTP is pending:

```bash
curl -s localhost:8100/providers/kia/auth/status -H "Authorization: Bearer YOUR_TOKEN"
```

Submit the OTP code from your email:

```bash
curl -s -X POST localhost:8100/providers/kia/auth/otp \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"code": "123456"}'
```

After authentication, the session is persisted and automatically refreshed every 4 hours to avoid re-authentication.

### 3. Find Your Vehicle ID

List all vehicles across all providers:

```bash
curl -s localhost:8100/vehicles -H "Authorization: Bearer YOUR_TOKEN"
```

Update `KIA_VEHICLE_ID` in `.env` and restart.

## What You Can Do

Send these via WhatsApp or Telegram:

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

## Vehicle API Endpoints

All endpoints require `Authorization: Bearer YOUR_TOKEN` header.

### Vehicle Routes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check (no auth) |
| GET | `/vehicles` | List all vehicles across all providers |
| GET | `/vehicles/{vehicle_id}/status` | Battery, doors, climate, location |
| POST | `/vehicles/{vehicle_id}/lock` | Lock doors |
| POST | `/vehicles/{vehicle_id}/unlock` | Unlock doors |
| POST | `/vehicles/{vehicle_id}/climate/start` | Start climate control |
| POST | `/vehicles/{vehicle_id}/climate/stop` | Stop climate control |
| POST | `/vehicles/{vehicle_id}/charge/start` | Start charging |
| POST | `/vehicles/{vehicle_id}/charge/stop` | Stop charging |
| POST | `/vehicles/{vehicle_id}/charge/limits` | Set charge limits |
| POST | `/vehicles/{vehicle_id}/refresh` | Force data sync (use sparingly) |
| GET | `/vehicles/{vehicle_id}/action/status` | Check if last command finished |

### Provider Routes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/providers` | List all providers and auth status |
| GET | `/providers/{provider_id}/auth/status` | Auth status for a provider |
| POST | `/providers/{provider_id}/auth/login` | Trigger login (may require OTP) |
| POST | `/providers/{provider_id}/auth/otp` | Submit OTP code |

Interactive API docs available at: `http://localhost:8100/docs`

## Development

See the [Development Guide](docs/development.md) for local setup, running tests, adding new vehicle providers or messaging channels, and other contributor details.

## Running Tests

```bash
docker compose run --rm test
```

Runs 68 tests covering models, auth logic, providers, registry, and all API endpoints.

## Project Structure

```
uniclaw/
  src/
    uniclaw/                    # Core package (FastAPI vehicle API)
      main.py                     # API routes and startup lifecycle
      provider.py                 # VehicleProvider ABC + VehicleInfo dataclass
      registry.py                 # VehicleRegistry: maps vehicle IDs to providers
      config.py                   # Settings from environment (pydantic-settings)
      models.py                   # Pydantic request/response models
      errors.py                   # Exception classes
      crypto.py                   # Fernet encryption helpers
      logging/                    # Structured logging (JSON + console formatters)
    providers/                    # Vehicle provider implementations (peer package)
      kia/                        # Kia Connect USA provider
        adapter.py                # KiaProvider: wraps KiaClient into VehicleProvider
        client.py                 # Low-level Kia Connect API client
        auth.py                   # Auth manager with OTP flow + session refresh
      demo/                       # Demo provider for testing
        provider.py               # DemoProvider: fake vehicles, no auth needed
  tests/                          # pytest suite (68 tests)
  extensions/                     # Platform extensions (Alexa, Google Home)
  zeroclaw/                       # ZeroClaw AI agent configuration
    config.base.toml.tmpl         # Base config template (provider, agent, security)
    config.whatsapp.toml.tmpl     # WhatsApp channel fragment (appended if enabled)
    config.telegram.toml.tmpl     # Telegram channel fragment (appended if enabled)
    SOUL.md.tmpl                  # Agent personality template (rendered at startup)
    AGENTS.md                     # Agent tool reference
    entrypoint.sh                 # Assembles config from fragments and starts ZeroClaw
  docs/
  Dockerfile                      # Multi-stage: vehicle-service, zeroclaw, test targets
  docker-compose.yml              # Orchestrates services + test/encrypt commands
  pyproject.toml                  # Project metadata and dependencies
  requirements.txt                # Pinned production dependencies
  setup.sh                        # Interactive setup script
```

## Channels

Channels are toggled via `ENABLE_*` variables in `.env`. You can run multiple channels simultaneously.

| Channel | Privacy | Setup |
|---------|---------|-------|
| **WhatsApp** (`ENABLE_WHATSAPP=true`) | Personal account — use `WHATSAPP_ALLOWED_CHAT` to restrict to one group | Pair code flow |
| **Telegram** (`ENABLE_TELEGRAM=true`) | Bot account — only sees messages sent to the bot | Create bot via @BotFather |

### Setting Up Telegram

1. Open Telegram and message **@BotFather**
2. Send `/newbot`, follow the prompts, and copy the bot token
3. Message **@userinfobot** to find your numeric user ID
4. Add to `.env`:
   ```
   ENABLE_TELEGRAM=true
   TELEGRAM_BOT_TOKEN=123456:ABCDEFGHijklmnopqrstuvwxyz
   TELEGRAM_ALLOWED_USER=your-user-id
   ```
5. Restart: `docker compose restart zeroclaw`
6. Open a chat with your bot on Telegram and send a message

The bot only responds to users listed in `TELEGRAM_ALLOWED_USER`. Unlike WhatsApp Web, a Telegram bot has zero access to your personal messages.

## Restricting to a WhatsApp Group

By default, ZeroClaw processes messages from all chats. To limit it to a single group (recommended for privacy — prevents your other messages from being sent to Anthropic's API):

1. Create a WhatsApp group for vehicle control (you can be the only member)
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

### Channel Privacy

Not all messaging channels are equal when it comes to privacy. Some require access to your personal account and all your messages, while others use a dedicated bot account that only sees messages explicitly sent to it.

**Channels that don't require full chat access (bot-based):**

| Channel | How It Works | Privacy Model | iPhone App |
|---------|-------------|---------------|------------|
| **Telegram** | Bot API polling | Bot only sees messages sent directly to it — zero access to personal chats | Yes |
| **Discord** | Bot via WebSocket | Bot only sees guilds/channels it's invited to | Yes |
| **Slack** | Bot API polling | Bot only sees channels it's added to | Yes |
| **Signal** | SSE via signal-cli | Dedicated number; supports `group_id` filter | Yes |
| **Matrix** | Sync API | Dedicated account; supports `room_id` filter | Yes (Element) |
| **Mattermost** | Bot API polling | Bot only sees channels via `channel_id` filter | Yes |

**Channels that require personal account access:**

| Channel | How It Works | Privacy Model | iPhone App |
|---------|-------------|---------------|------------|
| **WhatsApp Web** | Linked device (multi-device API) | Sees all chats by default — use `WHATSAPP_ALLOWED_CHAT` to restrict to one group | Yes |
| **iMessage** | Local Messages.db access | Reads entire local message database | No (macOS only) |

For maximum privacy, we recommend **Telegram** — the bot has zero access to your personal messages by design (enforced by the Telegram Bot API), and it requires no workarounds or source patches to filter messages.

### Infrastructure Security

- **No plaintext secrets in code**: Config templates (`*.tmpl`) use environment variables injected at container startup via `envsubst`. No API tokens or passwords are hardcoded in committed files.
- **Automatic secret encryption**: Fernet (AES-128-CBC) encryption for all sensitive values (passwords, tokens, usernames, emails, phone numbers, vehicle IDs, etc.) — runs automatically on every `docker compose up`.
- **Non-root containers**: The vehicle service runs as a dedicated `vehicle` user.
- **Constant-time token comparison**: Bearer token validation uses `hmac.compare_digest` to prevent timing attacks.
- **Restricted file permissions**: Session data files are written with `0600` permissions.
- **Sensitive data redacted from logs**: OTP codes, session tokens, and refresh tokens are never logged.
- **WhatsApp group isolation**: Set `WHATSAPP_ALLOWED_CHAT` to restrict ZeroClaw to a single group — messages from other chats never reach the LLM.
- **Internal-only networking**: The vehicle API service only needs to be reachable by the ZeroClaw container over Docker's internal network.

## Session Persistence

The vehicle session is automatically maintained:

1. **On startup**: Reuses saved session from the Docker volume. If expired, refreshes via the saved refresh token. Only requests OTP as a last resort.
2. **Background keepalive**: Refreshes the session every 4 hours to prevent expiration.
3. **Auto-retry**: If a request fails with an auth error, attempts a refresh before invalidating the session.

## Troubleshooting

**ZeroClaw build takes forever**: The first build compiles ZeroClaw from Rust source (~20 min on ARM/Apple Silicon). Subsequent builds use Docker layer caching.

**WhatsApp pair code expired**: Restart ZeroClaw to get a fresh code: `docker compose restart zeroclaw`

**Vehicle API rate limited**: Vehicle APIs have rate limits. Avoid calling `/vehicles/{id}/refresh` frequently. The cached status endpoint is preferred.

**OTP keeps being required**: Ensure the Docker volume `vehicle-session` persists across restarts. Don't use `docker compose down -v` which deletes volumes.

**"session expired" errors**: The background refresh should prevent this. If it happens, the service will automatically attempt to refresh. You may need to provide a new OTP code if the refresh token itself has expired.

## Acknowledgments

This project builds on the work of:

- **[ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw)** — the AI agent framework that powers the natural language interface, with native WhatsApp Web and Telegram channel support built in Rust.
- **[ha_kia_hyundai_USA](https://github.com/MarcusTaz/ha_kia_hyundai_USA)** by [MarcusTaz](https://github.com/MarcusTaz) — the Home Assistant integration for Kia Connect USA that served as the reference for the vehicle provider API client. The Kia Connect protocol implementation in this project was reimplemented from their work.

Special thanks to both projects for making this possible.
