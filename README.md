# UniClaw

[![License: Apache 2.0 or MIT](https://img.shields.io/badge/license-Apache--2.0%20OR%20MIT-blue.svg)](#license)

Control your vehicle via a desktop dashboard, messaging, voice, or API. Send natural language messages like "What's my battery level?" or "Lock the car" and get instant responses through the desktop app, WhatsApp, Telegram, Discord, Slack, Alexa, Google Home, and more.

**Supports 27+ vehicle brands** including BMW, Tesla, Ford, Chevrolet, Mercedes-Benz, Toyota, Hyundai, Kia, Volkswagen, Rivian, Porsche, Audi, Volvo, and more — plus a demo provider for testing. The multi-provider framework supports multiple vehicles across different providers simultaneously.

## Architecture

<p align="center">
  <img src="docs/architecture.svg" alt="UniClaw Architecture" width="800" />
</p>

| Component | Technology | Description |
|-----------|------------|-------------|
| **Desktop App** | Tauri v2 + React 19 | Native dashboard with setup wizard, vehicle status, inline vehicle labeling, and commands |
| **Messaging Channels** | WhatsApp, Telegram, Discord, Slack, Matrix, IRC, Email, and more | 12 channels configurable via `ENABLE_*` env vars |
| **Voice Assistants** | Alexa, Google Home | Standalone extensions via Docker profiles |
| **AI Agent** | ZeroClaw + Claude Sonnet 4.6 | Natural language understanding, tool use, memory |
| **Vehicle API** | FastAPI (Python) | REST API with auth, rate limiting, encrypted secrets |
| **Vehicle Providers** | 27 brands + Demo | Provider registry with pluggable adapters |
| **OAuth2 Server** | JWT + scoped tokens | Provider consent, channel browser-connect, desktop auth |
| **Security** | Fernet AES-128-CBC | Auto-encrypted credentials, non-root containers, HMAC tokens |

## Supported Vehicles

| Provider | Brands | Auth | Library |
|----------|--------|------|---------|
| **BMW** | BMW, Mini | Username/password | `bimmer-connected` |
| **Tesla (Fleet API)** | Tesla | OAuth2 PKCE — developer.tesla.com | `tesla-fleet-api` |
| **Tesla (Personal)** | Tesla | TeslaPy (reverse-engineered) | `teslapy` |
| **Hyundai/Kia/Genesis** | Hyundai, Kia, Genesis | Username/password + PIN | `hyundai-kia-connect-api` |
| **Kia Connect USA** | Kia (USA only) | Username/password + OTP | Custom client |
| **Renault** | Renault | Username/password | `renault-api` |
| **Subaru** | Subaru | Username/password + PIN | `subarulink` |
| **Volkswagen** | Volkswagen | Username/password | `weconnect` |
| **Mazda** | Mazda | Email/password | `pymazda` |
| **Porsche** | Porsche | Username/password | `pyporscheconnectapi` |
| **Skoda** | Skoda | Username/password | `skodaconnect` |
| **Jaguar/Land Rover** | Jaguar, Land Rover | Username/password | `jlrpy` |
| **Audi** | Audi | Username/password + SPIN | `audiconnectpy` |
| **Ford** | Ford | Username/password + VIN | Custom client |
| **Chevrolet/GM** | Chevrolet, GMC, Buick, Cadillac | Username/password + PIN | Custom client |
| **Mercedes-Benz** | Mercedes-Benz | OAuth2 client credentials | Custom client |
| **Volvo** | Volvo (AAOS) | Username/password + VCC API key | Custom client |
| **Polestar** | Polestar | Username/password | Custom client |
| **Toyota** | Toyota | Username/password | Custom client |
| **Nissan** | Nissan Leaf | Username/password | Custom client |
| **Honda** | Honda | Username/password | Custom client |
| **Stellantis** | Citroen, Peugeot, DS, Opel, Fiat, Jeep, Alfa Romeo | Username/password + OAuth2 | Custom client |
| **Rivian** | Rivian | Username/password + OTP | Custom client |
| **CUPRA** | CUPRA | Username/password | Custom client |
| **SEAT** | SEAT | Username/password | Custom client |
| **Lucid** | Lucid Motors | Username/password | Custom client |
| **BYD** | BYD | Username/password | Custom client |
| **NIO** | NIO | Username/password | Custom client |
| **XPeng** | XPeng | Username/password | Custom client |
| **Demo** | (fake vehicles) | None | Built-in |

Providers are auto-registered at startup when their credentials are present in `.env`. You can run multiple providers simultaneously.

## Supported Channels

| Channel | Type | Privacy | Enable |
|---------|------|---------|--------|
| **WhatsApp Web** | Linked device | Sees all chats (use `WHATSAPP_ALLOWED_CHAT` to restrict) | `ENABLE_WHATSAPP=true` |
| **WhatsApp Business** | Meta Cloud API | Business account only | `ENABLE_WHATSAPP_BUSINESS=true` |
| **Telegram** | Bot API | Bot only sees direct messages | `ENABLE_TELEGRAM=true` |
| **Discord** | Bot via WebSocket | Bot only sees invited guilds/channels | `ENABLE_DISCORD=true` |
| **Slack** | Bot API (Socket Mode) | Bot only sees added channels | `ENABLE_SLACK=true` |
| **Mattermost** | Bot API | Bot only sees assigned channels | `ENABLE_MATTERMOST=true` |
| **Matrix** | Client-Server API | Dedicated account; room filter | `ENABLE_MATRIX=true` |
| **IRC** | IRC protocol | Channel-based | `ENABLE_IRC=true` |
| **Email** | IMAP + SMTP | Sender whitelist | `ENABLE_EMAIL=true` |
| **Webhook** | HTTP in/out | Secret-protected | `ENABLE_WEBHOOK=true` |
| **Lark** | Lark/Feishu API | User whitelist | `ENABLE_LARK=true` |
| **CLI** | Terminal | Local only | `ENABLE_CLI=true` |

Multiple channels can run simultaneously.

### Browser-Based Channel Connection (OAuth2)

Slack, Discord, WhatsApp Business, and Lark support browser-based connection via OAuth2. Instead of manually copying bot tokens from developer portals, you can connect channels through your browser:

```bash
# 1. Start the authorize flow
curl -s localhost:8100/channels/slack/auth/oauth/authorize \
  -H "Authorization: Bearer YOUR_TOKEN"
# Returns: { "authorization_url": "https://slack.com/oauth/v2/authorize?...", ... }

# 2. Open the URL in your browser, authorize the app

# 3. The callback is handled automatically — tokens are stored and ready

# 4. Restart ZeroClaw to pick up the new channel
docker compose restart zeroclaw

# 5. Check connection status
curl -s localhost:8100/channels/slack/auth/status \
  -H "Authorization: Bearer YOUR_TOKEN"
# Returns: { "connected": true, "token_vars": ["SLACK_BOT_TOKEN"] }
```

| Channel | OAuth2 Flow | What You Get |
|---------|-------------|--------------|
| **Slack** | Full OAuth2 "Install to Workspace" | `SLACK_BOT_TOKEN` auto-obtained |
| **Discord** | Returns "Add to Server" invite URL | Bot token must still be copied from portal |
| **WhatsApp Business** | Meta OAuth2 consent | `WHATSAPP_BUSINESS_TOKEN` auto-obtained |
| **Lark** | Credential verification (no browser consent) | Validates existing App ID/Secret |

This requires `SLACK_CLIENT_ID`/`SLACK_CLIENT_SECRET` (or equivalent) in `.env`. The setup script prompts for these when you enable a channel. Redirect URIs use `localhost` — no tunnel or public server needed.

## Voice Assistants

| Assistant | Status | Setup |
|-----------|--------|-------|
| **Amazon Alexa** | Implemented | `./extensions/alexa/setup.sh` |
| **Google Home** | Implemented | `./extensions/google_home/setup.sh` |

Voice assistants run as standalone extension services that call the Vehicle API. They auto-discover all your vehicles regardless of provider. Each has an interactive setup script that handles configuration, building, and deployment. See [extensions/](extensions/) for details.

## Prerequisites

**Docker-based install (default)**
- Docker and Docker Compose v2
- A vehicle provider account (any of the 27 supported brands) — or use the demo provider for testing
- An Anthropic API key ([console.anthropic.com](https://console.anthropic.com)) — required for `anthropic` mode; not needed for `command` or `gemma` modes
- At least one messaging channel or voice assistant configured

**No-Docker / native install**
- Python ≥ 3.12, git, curl/wget
- Rust/cargo (optional — to build ZeroClaw with the WhatsApp patch; otherwise a pre-built binary is downloaded)

## Quick Start

### One-line install

```bash
curl -fsSL https://raw.githubusercontent.com/uniclaw-labs/uniclaw/main/setup.sh | bash
```

The setup script will:
1. Prompt you to select your vehicle brand(s)
2. Collect the required credentials for each provider
3. Let you choose messaging channels (WhatsApp, Telegram, Discord, etc.)
4. Auto-encrypt your passwords and generate a secure API token
5. Build the containers and start everything

### Manual setup (Docker)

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


### macOS: Allow Unsigned App to Run


If you see a warning that the app "cannot be opened because it is from an unidentified developer" or "is damaged and can’t be opened," you need to remove the quarantine attribute. Run this command in your terminal, replacing the path if needed:

```sh
xattr -dr com.apple.quarantine /Applications/UniClaw.app
```

Or, if you have the app elsewhere:

```sh
xattr -dr com.apple.quarantine /path/to/UniClaw.app
```

After running this, you should be able to open the app normally via Finder or the command line.

---

### No-Docker / native install (Linux & macOS)

For machines without Docker — or when you prefer a plain Python process with systemd/launchd auto-start:

```bash
./install-local.sh          # interactive setup: venv, secrets, ZeroClaw binary, helper scripts
```

The wizard installs everything into the repo directory (or `--dir <path>`) and generates `bin/start`, `bin/stop`, `bin/status`, `bin/logs`, and `bin/restart`. After install:

```bash
./bin/start     # start vehicle-service + ZeroClaw (+ Telegram fallback if enabled)
./bin/status    # show running processes + health checks
./bin/logs      # tail all logs
./bin/stop      # stop services
```

Additional flags:

```bash
./install-local.sh --dir ~/uniclaw-workspace   # install to a custom directory
./install-local.sh --skip-config                 # non-interactive (CI / macOS App)
./install-local.sh --start|--stop|--restart|--status|--logs
./install-local.sh --uninstall                   # remove generated files (preserves .env + secrets/)
```

For full details including systemd/launchd service registration and file layout, see [docs/development.md](docs/development.md#running-without-docker-production-style-local-install).

## Configuration

Copy `.env.example` to `.env` and fill in the sections relevant to your setup. Each provider and channel has its own section with clear variable names.

### Vehicle Providers

Enable a provider by filling in its credentials. Leave blank to skip. Examples:

```bash
# BMW
BMW_USERNAME=your-email@example.com
BMW_PASSWORD=your-password
BMW_REGION=NORTH_AMERICA

# Tesla Fleet API (business accounts — developer.tesla.com)
TESLA_CLIENT_ID=your-client-id-from-developer.tesla.com
TESLA_CLIENT_SECRET=your-client-secret-from-developer.tesla.com
TESLA_FLEET_REGION=NA          # NA, EU, or CN
TESLA_FLEET_DOMAIN=myuniclaw.example.com  # public domain registered as Allowed Origin
# TESLA_ACCESS_TOKEN and TESLA_REFRESH_TOKEN are written automatically by the OAuth2 flow

# Tesla Personal Account (TeslaPy — no developer portal approval needed)
TESLA_USERNAME=your-tesla-email@example.com
TESLA_PASSWORD=your-tesla-password

# Ford
FORD_USERNAME=your-email@example.com
FORD_PASSWORD=your-password
FORD_VIN=your-vin

# Demo (no credentials needed)
DEMO_ENABLED=true
```

See `.env.example` for the full list of all 27 providers and their required variables.

**Tesla setup** requires additional one-time steps — see [`src/providers/tesla/README.md`](src/providers/tesla/README.md) for the full Tesla Developer Portal walkthrough, app registration, and OAuth2 flow.

### Framework

| Variable | Description |
|----------|-------------|
| `OAUTH_JWT_SECRET` | Signing secret for issued JWTs (auto-generated by setup) |
| `OAUTH_ZEROCLAW_CLIENT_SECRET` | ZeroClaw OAuth2 client secret for read-only vehicle/provider access (auto-generated by setup) |
| `OAUTH_COMMAND_ROUTER_CLIENT_SECRET` | Command Router OAuth2 client secret for command/gemma write execution (auto-generated by setup) |
| `ANTHROPIC_API_KEY` | Your Anthropic API key (required for `anthropic` mode) |
| `AI_MODE` | AI backend: `anthropic` (default), `command`, or `gemma` |
| `OLLAMA_MODEL` | Ollama model for `gemma` mode (default: `gemma2:2b`, alternatives: `llama3.2:3b`, `qwen2.5:3b`) |
| `DEMO_ENABLED` | Enable demo provider with fake vehicles (`true`/`false`) |
| `OAUTH_JWT_SECRET` | Secret used to sign JWT tokens (auto-generated by the desktop app setup wizard) |
| `OAUTH_DESKTOP_CLIENT_ID` | OAuth2 client ID for the desktop app (default: `desktop`) |
| `OAUTH_DESKTOP_CLIENT_SECRET` | OAuth2 client secret for the desktop app (auto-generated) |

### AI Modes

| Mode | `AI_MODE` | Description | Requirements |
|------|-----------|-------------|--------------|
| Anthropic | `anthropic` (default) | Natural language via Claude Sonnet 4.6 | `ANTHROPIC_API_KEY` |
| Command | `command` | Numbered menu system, no LLM | None (zero cost) |
| Gemma | `gemma` | Local AI via Ollama Gemma 2B | ~4 GB RAM, ~1.5 GB disk |

#### Anthropic Mode (default)

Natural language understanding powered by Claude. Set `AI_MODE=anthropic` (or leave unset) and provide your `ANTHROPIC_API_KEY`.

```bash
AI_MODE=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

#### Command Mode

A numbered menu system that requires no LLM and costs nothing. Set `AI_MODE=command` and start with the `command` Docker Compose profile:

```bash
AI_MODE=command
docker compose --profile command up -d
```

#### Gemma Mode

Local AI via Ollama running Gemma 2B. Set `AI_MODE=gemma` and start with the `gemma` Docker Compose profile. The model auto-downloads on first start (~1.5 GB):

```bash
AI_MODE=gemma
docker compose --profile gemma up -d
```

### Messaging Channels

Enable channels with `ENABLE_*=true` and provide their credentials:

```bash
# Telegram
ENABLE_TELEGRAM=true
TELEGRAM_BOT_TOKEN=123456:ABCDEFGHijklmnopqrstuvwxyz
TELEGRAM_ALLOWED_USER=your-user-id

# Discord
ENABLE_DISCORD=true
DISCORD_BOT_TOKEN=your-bot-token
DISCORD_ALLOWED_USERS=userid1,userid2
```

### Voice Assistants

Use the interactive setup scripts (recommended):

```bash
./extensions/alexa/setup.sh        # Alexa — configures, builds, starts
./extensions/google_home/setup.sh  # Google Home — configures, builds, starts
```

Or start manually via Docker Compose profiles:

```bash
docker compose --profile alexa up -d
docker compose --profile google-home up -d
docker compose --profile alexa --profile google-home up -d  # Both
```

## Encrypting Secrets

Encryption runs automatically on every `docker compose up`. The `encrypt-decrypt` service:
1. Migrates any plaintext secret env vars into secure storage (keyring in local mode, Fernet in Docker/headless mode)
2. Generates an encryption key in `secrets/encryption.key` (if not already present)
3. Detects and encrypts any sensitive env vars (passwords, tokens, usernames, emails, phone numbers, etc.) — replacing each with its `*_ENCRYPTED` variant in `.env`
4. Generates `secrets/runtime.env` with decrypted values for container use

To encrypt manually (without starting other services):

```bash
docker compose run --rm --build encrypt-decrypt
```

**Important:** Keep `secrets/encryption.key` safe. If you lose it, set new plaintext values in `.env` and re-encrypt.

## First-Time Setup

### 1. Channel Pairing

**WhatsApp:** Check the ZeroClaw logs for the pair code:

```bash
docker compose logs -f zeroclaw
# Look for: WhatsApp Web pair code received: ABCD1234
```

On your phone: **WhatsApp > Settings > Linked Devices > Link a Device > Link with phone number instead** and enter the code.

**Telegram:** Create a bot via @BotFather, add the token to `.env`, and message your bot.

**Other channels:** See `.env.example` for channel-specific setup instructions.

### 2. Vehicle Authentication

The vehicle service attempts to log in on startup. Some providers (Kia, Rivian) require OTP verification.

Check auth status:

```bash
curl -s localhost:8100/providers -H "Authorization: Bearer YOUR_TOKEN"
```

Submit an OTP code (if required):

```bash
curl -s -X POST localhost:8100/providers/kia/auth/otp \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"code": "123456"}'
```

After authentication, sessions are persisted and automatically refreshed to avoid re-authentication.

### 3. Find Your Vehicle ID

List all vehicles across all providers:

```bash
curl -s localhost:8100/vehicles -H "Authorization: Bearer YOUR_TOKEN"
```

## What You Can Do

Send these via any configured channel or voice assistant:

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

For multi-vehicle setups, specify which car: "Lock the Tesla" or "What's the BMW's battery?"

## Vehicle API Endpoints

All endpoints require `Authorization: Bearer YOUR_TOKEN` header.

### Vehicle Routes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check (no auth) |
| GET | `/vehicles` | List all vehicles across all providers |
| GET | `/vehicles/{vehicle_id}/status` | Battery, doors, climate, location |
| POST | `/vehicles/{vehicle_id}/intent` | Create a confirmation intent for a physical write |
| POST | `/vehicles/{vehicle_id}/intent/{intent_id}/approve` | Issue a single-use confirmation token |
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

### Channel OAuth2 Routes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/channels/{channel_id}/auth/oauth/authorize` | Get OAuth2 authorization URL |
| GET | `/channels/{channel_id}/auth/oauth/callback` | Browser redirect callback (public) |
| POST | `/channels/{channel_id}/auth/oauth/callback` | Manual code submission |
| GET | `/channels/{channel_id}/auth/status` | Channel connection status |

### OAuth2 Authorization Server

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/oauth/token` | Exchange client credentials for JWT |
| GET | `/providers/{provider_id}/auth/oauth2/authorize` | Provider OAuth2 consent |
| GET | `/providers/{provider_id}/auth/oauth2/callback` | Provider OAuth2 callback |

Interactive API docs available at: `http://localhost:8100/docs`

## Development

See the [Development Guide](docs/development.md) for local setup, running tests, adding new vehicle providers or messaging channels, and other contributor details.

## Running Tests

```bash
# Python tests (via Docker — matches CI environment)
docker compose run --rm test

# Rust tests (via Docker)
docker compose --profile test run --rm rust-test

# Frontend tests
cd desktop && npm test

# Frontend tests with coverage
cd desktop && npm run test:coverage
```

**4,400+ tests** across three stacks at 97%+ combined coverage:

| Stack | Tests | Coverage | What's Tested |
|-------|-------|----------|---------------|
| Python | ~4,042 | 97% | Models, auth, 27 provider adapters, extensions, AI modes, OAuth2, security, all API endpoints |
| Rust | 139 | ~90% | Config parsing, deep link routing, Docker command building, API helpers |
| Frontend | ~290 | ~90% | Components, hooks, stores, API layer, pages, integration flows |

See [tests/README.md](tests/README.md) for test structure and guidelines.

## Project Structure

```
uniclaw/
  desktop/                          # Desktop app (Tauri v2 + React 19 + TypeScript)
    src/                            # React frontend
      api/                          # API client (vehicles, providers, docker, OAuth)
      components/                   # UI components (BatteryGauge, VehicleCard, etc.)
      hooks/                        # React Query hooks (useVehicles, useProviders)
      pages/                        # Pages (Dashboard, SetupWizard, VehicleDetail, etc.)
      stores/                       # Zustand stores (auth, settings)
    src-tauri/                      # Rust backend (Tauri commands, Docker management)
  src/
    uniclaw/                    # Core package (FastAPI vehicle API)
      main.py                     # App creation, startup/shutdown lifecycle
      deps.py                     # Auth dependencies, rate limiter, input validation
      routes/                     # API route modules (FastAPI APIRouters)
        health.py                 # GET /health
        vehicles.py               # Vehicle CRUD and command endpoints
        providers.py              # Provider auth + OAuth2 consent flow
        oauth.py                  # POST /oauth/token (client credentials grant)
        channels.py               # Channel OAuth2 connect (Slack, Discord, etc.)
      provider.py                 # VehicleProvider ABC + VehicleInfo dataclass
      registry.py                 # VehicleRegistry: maps vehicle IDs to providers
      config.py                   # Settings from environment (pydantic-settings)
      models.py                   # Pydantic request/response models
      errors.py                   # Exception classes
      crypto.py                   # Fernet encryption helpers
      oauth.py                    # OAuth2 authorization server (JWT + scoped tokens)
      channel_oauth.py            # Channel OAuth2 client implementations
      logging/                    # Structured logging (JSON + console formatters)
    providers/                    # Vehicle provider implementations (peer package)
      _utils.py                   # Shared helpers (safe_float, safe_int, km_to_miles)
      kia/                        # Kia Connect USA (custom client + OTP auth)
      bmw/                        # BMW / Mini (bimmer-connected)
      tesla/                      # Tesla (Fleet API + TeslaPy personal)
        fleet_auth.py             #   FleetAPIAuthenticator: partner token, PKCE OAuth2
        adapter.py                #   TeslaProvider: Fleet API + energy/Powerwall
        teslapy_adapter.py        #   TeslaPersonalProvider: TeslaPy personal path
      hyundai_kia/                # Hyundai / Kia / Genesis (extended)
      renault/                    # Renault (renault-api)
      subaru/                     # Subaru (subarulink)
      volkswagen/                 # Volkswagen (weconnect)
      mazda/                      # Mazda (pymazda)
      porsche/                    # Porsche (pyporscheconnectapi)
      skoda/                      # Skoda (skodaconnect)
      jlr/                        # Jaguar / Land Rover (jlrpy)
      audi/                       # Audi (audiconnectpy)
      ford/                       # Ford (FordPass)
      onstar/                     # Chevrolet / GM (OnStar)
      mercedes/                   # Mercedes-Benz
      volvo/                      # Volvo (AAOS)
      polestar/                   # Polestar
      toyota/                     # Toyota
      nissan/                     # Nissan Leaf
      honda/                      # Honda
      stellantis/                 # Stellantis (Citroen/Peugeot/Fiat/Jeep)
      rivian/                     # Rivian
      cupra/                      # CUPRA
      seat/                       # SEAT
      lucid/                      # Lucid Motors
      byd/                        # BYD
      nio/                        # NIO
      xpeng/                      # XPeng
      demo/                       # Demo provider for testing
  tests/                          # pytest suite (~3,875 tests, 99% coverage)
  desktop/src/**/__tests__/       # Frontend tests (~163 tests, vitest + testing-library)
  extensions/                     # Voice assistant and AI mode extensions
    alexa/                        # Amazon Alexa skill (FastAPI + ask-sdk)
    google_home/                  # Google Home action (FastAPI + Smart Home)
    command_router/               # Command mode: numbered menu system, no LLM
  zeroclaw/                       # ZeroClaw AI agent configuration
    config.base.toml.tmpl         # Base config template
    config.whatsapp.toml.tmpl     # WhatsApp channel fragment
    config.telegram.toml.tmpl     # Telegram channel fragment
    config.discord.toml.tmpl      # Discord channel fragment
    config.slack.toml.tmpl        # Slack channel fragment
    config.mattermost.toml.tmpl   # Mattermost channel fragment
    config.matrix.toml.tmpl       # Matrix channel fragment
    config.irc.toml.tmpl          # IRC channel fragment
    config.webhook.toml.tmpl      # Webhook channel fragment
    config.email.toml.tmpl        # Email channel fragment
    config.whatsapp_business.toml.tmpl  # WhatsApp Business fragment
    config.lark.toml.tmpl         # Lark/Feishu channel fragment
    SOUL.md.tmpl                  # Agent personality template
    AGENTS.md                     # Agent tool reference
    entrypoint.sh                 # Assembles config from fragments
  docs/
  Dockerfile                      # Multi-stage: vehicle-service, zeroclaw, test, rust-test
  docker-compose.yml              # Orchestrates all services + extensions
  pyproject.toml                  # Project metadata and dependencies
  requirements.txt                # Pinned production dependencies
  setup.sh                        # Interactive setup script
```

## Channels

Channels are toggled via `ENABLE_*` variables in `.env`. You can run multiple channels simultaneously.

### Bot-Based Channels (recommended for privacy)

| Channel | Privacy Model | Setup |
|---------|---------------|-------|
| **Telegram** (`ENABLE_TELEGRAM=true`) | Bot only sees messages sent directly to it | Create bot via @BotFather |
| **Discord** (`ENABLE_DISCORD=true`) | Bot only sees guilds/channels it's invited to | Create bot in Discord Developer Portal |
| **Slack** (`ENABLE_SLACK=true`) | Bot only sees channels it's added to | Create Slack App with Bot Token |
| **Mattermost** (`ENABLE_MATTERMOST=true`) | Bot only sees assigned channels | Create bot in Mattermost admin |
| **Matrix** (`ENABLE_MATRIX=true`) | Dedicated account; room filter | Create bot account on homeserver |

### Personal Account Channels

| Channel | Privacy Model | Setup |
|---------|---------------|-------|
| **WhatsApp Web** (`ENABLE_WHATSAPP=true`) | Sees all chats — use `WHATSAPP_ALLOWED_CHAT` to restrict | Pair code flow |
| **WhatsApp Business** (`ENABLE_WHATSAPP_BUSINESS=true`) | Business account only | Meta Cloud API setup |

### Other Channels

| Channel | Privacy Model | Setup |
|---------|---------------|-------|
| **Email** (`ENABLE_EMAIL=true`) | Sender whitelist via `EMAIL_ALLOWED_SENDERS` | IMAP/SMTP credentials |
| **IRC** (`ENABLE_IRC=true`) | Channel-based | IRC server + channel config |
| **Webhook** (`ENABLE_WEBHOOK=true`) | Secret-protected HTTP endpoint | Set `WEBHOOK_SECRET` |
| **Lark** (`ENABLE_LARK=true`) | User whitelist | Lark app credentials |
| **CLI** (`ENABLE_CLI=true`) | Local terminal only | No setup needed |

For maximum privacy, we recommend **Telegram** — the bot has zero access to your personal messages by design.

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

> **Full security architecture:** see [docs/security-design.md](docs/security-design.md)
> for the threat model, layered controls, per-action confirmation flow, and the
> optional mTLS design. Reporting and posture live in [SECURITY.md](SECURITY.md).

### Channel Privacy

Not all messaging channels are equal when it comes to privacy. Some require access to your personal account and all your messages, while others use a dedicated bot account that only sees messages explicitly sent to it.

**Channels that don't require full chat access (bot-based):**

| Channel | How It Works | Privacy Model | iPhone App |
|---------|-------------|---------------|------------|
| **Telegram** | Bot API polling | Bot only sees messages sent directly to it — zero access to personal chats | Yes |
| **Discord** | Bot via WebSocket | Bot only sees guilds/channels it's invited to | Yes |
| **Slack** | Bot API polling | Bot only sees channels it's added to | Yes |
| **Matrix** | Sync API | Dedicated account; supports room filter | Yes (Element) |
| **Mattermost** | Bot API polling | Bot only sees channels via `channel_id` filter | Yes |

**Channels that require personal account access:**

| Channel | How It Works | Privacy Model | iPhone App |
|---------|-------------|---------------|------------|
| **WhatsApp Web** | Linked device (multi-device API) | Sees all chats by default — use `WHATSAPP_ALLOWED_CHAT` to restrict to one group | Yes |

For maximum privacy, we recommend **Telegram** — the bot has zero access to your personal messages by design (enforced by the Telegram Bot API), and it requires no workarounds or source patches to filter messages.

### Infrastructure Security

- **No plaintext secrets in code**: Config templates (`*.tmpl`) use environment variables injected at container startup via `envsubst`. No API tokens or passwords are hardcoded in committed files.
- **Automatic secret encryption**: Fernet (AES-128-CBC) encryption for all sensitive values (passwords, tokens, usernames, emails, phone numbers, vehicle IDs, etc.) — runs automatically on every `docker compose up`.
- **OAuth2 authorization server with scoped JWT tokens**: The desktop app, ZeroClaw, Alexa, Command Router, and other clients authenticate via a built-in OAuth2 client-credentials grant. ZeroClaw is read-only (`vehicles:read`, `providers:read`); Command Router owns command/gemma vehicle writes (`vehicles:read`, `vehicles:write`) and performs the confirmation-token flow before physical commands. OAuth2 client credentials are the only supported authentication method — there is no static API token.
- **Non-root containers**: All services run as dedicated non-root users with pinned UIDs/GIDs (`vehicle` user UID 999) so Docker volume-mounted files remain accessible across image rebuilds without permission errors.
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

**Provider not registering**: Check that the required credentials are set in `.env`. Providers only register when their credentials are present. Check the startup logs: `docker compose logs vehicle-service | grep -i "register"`.

**Docker rebuild causes vehicle-api PermissionError / restart loop**: After rebuilding the image from scratch, volume files created by a previous build may be owned by a stale UID. Fix by reassigning ownership to the pinned UID:
```bash
docker run --rm -v uniclaw_vehicle-session:/data alpine chown -R 999:999 /data
```

## Acknowledgments

This project builds on the work of many open-source projects and contributors. See [REFERENCES.md](REFERENCES.md) for the full list, including all 11 vehicle API libraries, 17 Home Assistant integrations we ported from, and every contributor credited by name.

Special thanks to the Home Assistant community and all the individual developers who reverse-engineered vehicle APIs and built open-source integrations.

## License

UniClaw is dual-licensed under your choice of either:

- [Apache License, Version 2.0](LICENSE-APACHE)
- [MIT License](LICENSE-MIT)

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in this project shall be dual-licensed as above, without any additional terms or conditions.
