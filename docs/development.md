# Development Guide

This guide covers setting up a local development environment, running tests, and contributing to the UniClaw project.

## Prerequisites

- Python 3.12+
- Docker and Docker Compose v2
- Git

## Security Release Checklist

Before production releases, run through [Security Release Gates](./security-release-gates.md).

## Project Layout

```
uniclaw/
  src/
    uniclaw/              # Core package
      main.py               # App creation, startup/shutdown lifecycle
      deps.py               # Auth dependencies, rate limiter, input validation
      routes/               # API route modules (FastAPI APIRouters)
        health.py           # GET /health
        vehicles.py         # Vehicle CRUD and command endpoints
        providers.py        # Provider auth, OAuth2 consent flow, Tesla Fleet registration
        oauth.py            # POST /oauth/token (client credentials grant)
        channels.py         # Channel OAuth2 connect (Slack, Discord, etc.)
      provider.py           # VehicleProvider ABC + VehicleInfo dataclass
      registry.py           # VehicleRegistry: maps vehicle IDs to providers
      config.py             # Settings via pydantic-settings (env + .env)
      models.py             # Pydantic request/response models
      errors.py             # Exception classes (AuthError, RateError, etc.)
      crypto.py             # Fernet encryption helpers
      secret_resolver.py    # Secret lookup chain: keyring -> Fernet -> plaintext
      mtls.py               # Mutual-TLS config + server/client wiring helpers
      audit.py              # Append-only hash-chained write audit log
      notify.py             # Out-of-band write notifications (backend auto-discovery)
      oauth.py              # OAuth2 authorization server (JWT + scoped tokens)
      confirmations.py      # Per-action confirmation intents and single-use CTs
      policy.py             # Write-confirmation policy engine (escalation rules)
      channel_oauth.py      # Channel OAuth2 client implementations
      encrypt.py            # CLI tool to encrypt secrets in .env
      migrate_secrets.py    # CLI tool to migrate plaintext secrets at setup
      validators/           # Readiness validators (vehicles, channels, network, security)
      logging/              # Structured logging (JSON + console formatters)
    providers/              # Vehicle provider implementations (peer package)
      _utils.py             # Shared helpers (safe_float, safe_int, km_to_miles)
      kia/                  # Kia Connect USA provider
        adapter.py          # KiaProvider: wraps KiaClient into VehicleProvider
        client.py           # Low-level Kia Connect API client
        auth.py             # Auth manager: OTP flow, session refresh, persistence
      bmw/                  # BMW / Mini (bimmer-connected)
      tesla/                # Tesla (Fleet API + TeslaPy personal)
        fleet_auth.py       #   FleetAPIAuthenticator — partner token, PKCE, code exchange
        adapter.py          #   TeslaProvider — Fleet API, Powerwall, energy history
        teslapy_adapter.py  #   TeslaPersonalProvider — TeslaPy reverse-engineered path
      hyundai_kia/          # Hyundai / Kia / Genesis (extended)
      renault/              # Renault (renault-api)
      subaru/               # Subaru (subarulink)
      volkswagen/           # Volkswagen (weconnect)
      mazda/                # Mazda (pymazda)
      porsche/              # Porsche (pyporscheconnectapi)
      skoda/                # Skoda (skodaconnect)
      jlr/                  # Jaguar / Land Rover (jlrpy)
      audi/                 # Audi (audiconnectpy)
      ford/                 # Ford (FordPass — custom client)
      onstar/               # Chevrolet / GM (OnStar — custom client)
      mercedes/             # Mercedes-Benz (custom client)
      volvo/                # Volvo AAOS (custom client)
      polestar/             # Polestar (custom client)
      toyota/               # Toyota (custom client)
      nissan/               # Nissan Leaf (custom client)
      honda/                # Honda (custom client)
      stellantis/           # Stellantis (Citroen/Peugeot/Fiat/Jeep — custom client)
      rivian/               # Rivian (custom client)
      cupra/                # CUPRA (custom client)
      seat/                 # SEAT (custom client)
      lucid/                # Lucid Motors (custom client)
      byd/                  # BYD (custom client)
      nio/                  # NIO (custom client)
      xpeng/                # XPeng (custom client)
      demo/                 # Demo provider for testing
        provider.py         # DemoProvider: fake vehicles, no auth needed
  tests/                    # pytest suite (4,042+ tests, 97% coverage)
    conftest.py             # Root fixtures (mock providers, registry, test client, channel_client)
    helpers/
      aiohttp_mocks.py      # MockResponse, make_mock_session helpers
    core/                    # Core module tests
      test_api.py            # API endpoint tests
      test_auth.py           # Auth manager tests
      test_channel_oauth.py  # Channel OAuth2 flow tests (Slack, Discord, WhatsApp, Lark)
      test_config.py         # Settings / configuration tests
      test_coverage_gaps.py  # Targeted gap tests (deps, providers, channels, crypto, logging)
      test_decrypt_env.py    # Decryption tests
      test_encrypt.py        # Encryption tests
      test_main.py           # Startup lifecycle tests
      test_models.py         # Model validation tests
      test_registry.py       # Provider registry tests
      test_rotate_key.py     # Key rotation tests
      test_security.py       # Security hardening tests
    providers/               # One file per vehicle provider
      conftest.py            # Shared provider helpers + assertion utilities
      test_contract.py       # Cross-provider parametrized interface tests
      test_<provider>.py     # Per-provider tests (29 files)
    extensions/              # Extension tests
      test_alexa.py          # Alexa skill tests
      test_google_home.py    # Google Home action tests
  extensions/               # Voice assistant extensions
    alexa/                  # Amazon Alexa skill (FastAPI + ask-sdk)
    google_home/            # Google Home action (FastAPI + Smart Home)
  zeroclaw/                 # ZeroClaw AI agent configuration
    config.base.toml.tmpl   # Base config template (provider, agent, security)
    config.whatsapp.toml.tmpl   # WhatsApp channel fragment
    config.telegram.toml.tmpl   # Telegram channel fragment
    config.discord.toml.tmpl    # Discord channel fragment
    config.slack.toml.tmpl      # Slack channel fragment
    config.mattermost.toml.tmpl # Mattermost channel fragment
    config.matrix.toml.tmpl     # Matrix channel fragment
    config.irc.toml.tmpl        # IRC channel fragment
    config.webhook.toml.tmpl    # Webhook channel fragment
    config.email.toml.tmpl      # Email channel fragment
    config.whatsapp_business.toml.tmpl  # WhatsApp Business fragment
    config.lark.toml.tmpl       # Lark/Feishu channel fragment
    SOUL.md.tmpl            # Agent personality template
    AGENTS.md               # Agent tool reference
    entrypoint.sh           # Assembles config fragments and starts ZeroClaw
  Dockerfile                # Multi-stage: vehicle-service, zeroclaw, test
  docker-compose.yml        # Service orchestration
  pyproject.toml            # Project metadata, dependencies, pytest config
  requirements.txt          # Pinned production dependencies (human-edited)
  requirements.lock         # Fully-hashed lockfile (pip-compile; CI gate)
  setup.sh                  # Interactive setup script
  docs/                     # Documentation
```

## Local Development Setup

### 1. Clone and configure

```bash
git clone https://github.com/uniclaw-labs/uniclaw.git
cd uniclaw
cp .env.example .env
# Edit .env with your credentials (or use dummy values for dev)
```

### 2. Set up a Python virtual environment

```bash
# From the repo root
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e ".[dev]"   # Installs pytest, httpx, pytest-asyncio
```

> **Dependency pins & the lockfile.** `requirements.txt` holds human-edited
> top-level pins. Docker and CI install from `requirements.lock` — a fully-hashed
> lockfile — with `--require-hashes` for supply-chain integrity. After changing a
> pin, regenerate the lock and commit it:
>
> ```bash
> pip-compile --generate-hashes --strip-extras \
>     --output-file requirements.lock requirements.txt
> ```
>
> CI fails if the lock drifts from `requirements.txt`.

### 3. Run the vehicle service locally

```bash
# From the repo root with the venv activated
DEMO_ENABLED=true \
OAUTH_JWT_SECRET=dev-jwt-secret \
OAUTH_ZEROCLAW_CLIENT_ID=zeroclaw \
OAUTH_ZEROCLAW_CLIENT_SECRET=dev-secret \
TOKEN_PERSIST_PATH=/tmp/dev_session.json \
  uvicorn uniclaw.main:app --host 127.0.0.1 --port 8100 --reload
```

The `--reload` flag enables auto-reload on code changes. Interactive API docs are available at `http://localhost:8100/docs`.

To test with a real vehicle provider, add the provider's credentials as environment variables (e.g., `BMW_USERNAME`, `BMW_PASSWORD` for BMW).

---

## Running Without Docker (Production-style local install)

`install-local.sh` sets up the full stack — vehicle service **and** ZeroClaw — in the
current directory, with no root access or Docker required.

### Quick start

```bash
./install-local.sh          # interactive setup wizard
```

The wizard will:

1. Check prerequisites (Python ≥ 3.12, git, curl)
2. Create `./venv/` and install all Python dependencies
3. Ask for AI mode (Anthropic / OpenAI / Google / Ollama / command) and channel (Telegram / WhatsApp / Discord / Slack)
4. Migrate plaintext secrets to keyring (local mode) and encrypt fallback values into `./secrets/`
5. Install the ZeroClaw binary:
   - **With Rust installed**: builds from source and applies the WhatsApp chat-filter patch
   - **Without Rust**: downloads the latest release binary from GitHub
6. Generate helper scripts in `./bin/`
7. Optionally register a systemd user service (Linux) or launchd agent (macOS) for auto-start on login

### Day-to-day commands

```bash
./bin/start     # start vehicle-service + zeroclaw
./bin/stop      # stop both services
./bin/restart   # stop then start
./bin/status    # show running state + health
./bin/logs      # tail logs from both services
```

Or via the installer:

```bash
./install-local.sh --start
./install-local.sh --stop
./install-local.sh --status
./install-local.sh --logs
```

### Where files live

| Path | Purpose |
|---|---|
| `venv/` | Python virtual environment |
| `bin/zeroclaw` | ZeroClaw binary |
| `bin/start` `stop` `status` `logs` `restart` | Helper scripts |
| `bin/telegram_fallback.py` | Telegram fallback responder (auto-copied from `scripts/`) |
| `bin/channel_suppression_monitor.py` | Suppression monitor (auto-copied from `scripts/`) |
| `data/vehicle_session.json` | Vehicle OAuth session (persisted) |
| `data/zeroclaw/config.toml` | Generated ZeroClaw config |
| `data/zeroclaw/state/` | ZeroClaw conversation state |
| `run/telegram-fallback.offset` | Telegram fallback read position in session JSONL |
| `run/channel-suppression.offsets.json` | Suppression monitor read positions |
| `secrets/encryption.key` | Fernet encryption key |
| `logs/vehicle-service.log` | vehicle-service stdout/stderr |
| `logs/zeroclaw.log` | ZeroClaw stdout/stderr |
| `logs/telegram-fallback.log` | Telegram fallback stdout/stderr |
| `logs/channel-suppression.log` | Suppression monitor stdout/stderr |
| `run/*.pid` | PID files for process management |

### Additional local-mode services

When Telegram (or other messaging channels) is enabled, `bin/start` automatically launches two additional local-only helper processes:

**`bin/telegram_fallback.py`** — A lightweight Telegram responder that monitors ZeroClaw's JSONL session files. When ZeroClaw suppresses a channel reply (the `[No reply sent:` pattern), this fallback generates a direct response to the Telegram user using the Vehicle API. It supports all core commands: vehicle selection, `status`, `lock`, `unlock`, `refresh`, `start charging`, `stop charging`, `start climate`, `stop climate`.

**`bin/channel_suppression_monitor.py`** — Scans session JSONL files and counts suppressed replies per channel, writing a live summary to `run/channel-suppression.summary.json`. Useful for diagnosing when ZeroClaw is silencing messages unexpectedly.

Both processes are started only when `UNICLAW_DEPLOY_MODE=local` and are stopped by `bin/stop`.

### Prerequisites

| Tool | Required | Notes |
|---|---|---|
| Python ≥ 3.12 | ✅ | `python3 --version` |
| git | ✅ | |
| curl or wget | ✅ | For release downloads |
| Rust / cargo | optional | To build ZeroClaw from source with the WhatsApp patch |
| lld | optional (Linux) | Faster linker; `apt install lld` |
| envsubst | ✅ macOS/Linux | Pre-installed on macOS; `apt install gettext` on Debian/Ubuntu |

### Uninstall

```bash
./install-local.sh --uninstall
```

Stops services, deregisters the background service, and removes `venv/`, `bin/`, `data/`, `logs/`, `run/`. Your `.env` and `secrets/` are preserved.

---

## Running Tests

### Via Docker (recommended for CI parity)

```bash
docker compose run --rm test
```

This builds the `test` target from the Dockerfile and runs the full pytest suite (4,800+ tests, covering models, auth, all 30+ provider adapters, extensions, security hardening, and all API endpoints).

### Run individual test shards

The CI pipeline splits tests into parallel shards. You can run any shard directly:

```bash
# Core + extensions + functional tests
docker compose run --rm test pytest -n 4 --tb=short tests/core/ tests/extensions/ tests/functional/

# Contract tests (all providers through the ABC interface)
docker compose run --rm test pytest -n 4 --tb=short tests/contract/

# Provider tests — A through L
docker compose run --rm test pytest -n 4 --tb=short \
  tests/providers/test_audi.py tests/providers/test_bmw.py \
  tests/providers/test_byd.py tests/providers/test_cupra.py \
  tests/providers/test_demo.py tests/providers/test_ford.py \
  tests/providers/test_honda.py tests/providers/test_hyundai_kia.py \
  tests/providers/test_jlr.py tests/providers/test_kia.py \
  tests/providers/test_lucid.py

# Provider tests — M through Z
docker compose run --rm test pytest -n 4 --tb=short \
  tests/providers/test_mazda.py tests/providers/test_mercedes.py \
  tests/providers/test_nio.py tests/providers/test_nissan.py \
  tests/providers/test_onstar.py tests/providers/test_polestar.py \
  tests/providers/test_porsche.py tests/providers/test_renault.py \
  tests/providers/test_rivian.py tests/providers/test_seat.py \
  tests/providers/test_skoda.py tests/providers/test_stellantis.py \
  tests/providers/test_subaru.py tests/providers/test_tesla.py \
  tests/providers/test_teslapy.py tests/providers/test_toyota.py \
  tests/providers/test_volkswagen.py tests/providers/test_volvo.py \
  tests/providers/test_xpeng.py
```

### Run all CI shards in parallel locally

`scripts/local-ci.sh` mirrors the GitHub Actions shard matrix exactly and runs all jobs
in parallel using `docker compose run -T` (no TTY allocation, safe for background jobs).

```bash
# Run everything (lint + all 4 Python shards in parallel)
bash scripts/local-ci.sh

# Run specific jobs only
bash scripts/local-ci.sh lint py_core
bash scripts/local-ci.sh py_providers_a_l py_providers_m_z
```

Available job names: `lint`, `py_core`, `py_contract`, `py_providers_a_l`,
`py_providers_m_z`, `vitest`, `tsc`, `cargo_clippy`, `cargo_fmt`, `cargo_test`,
`security`.

Each job writes to `/tmp/local-ci-<pid>/` while running and reports pass/fail with the
last 40 lines of output on failure.

### Run GitHub Actions workflows locally with `act`

[`act`](https://github.com/nektos/act) runs the exact workflow YAML from
`.github/workflows/ci.yml` inside Docker, giving full CI parity on your machine.

```bash
# Install (macOS)
brew install act

# Run a specific job
act -j py-core
act -j lint
act -j desktop-check

# Run the full CI workflow (all jobs, mirroring a push to main)
act push

# Dry-run to validate workflow syntax without executing
act push --dry-run

# List all available jobs
act --list
```

The `.actrc` in the repo root configures `act` to:
- Use `catthehacker/ubuntu:act-22.04` (a slim image with Docker CLI pre-installed)
- Bind the host Docker socket so `docker compose` steps work inside the runner
- Read secrets from `.env`

> **First run:** `act` will pull the runner image (~1 GB). Subsequent runs reuse it.

### Locally with pytest

```bash
source .venv/bin/activate
pytest -v
```

The test suite uses fully mocked providers — no real API calls are made. See [tests/README.md](../tests/README.md) for the full test structure, conventions, and guidelines for writing new tests.

Key fixtures in `tests/conftest.py`:

- **`mock_kia_client`** — a `MagicMock` with `AsyncMock` methods for every Kia API call
- **`mock_kia_provider`** — a `KiaProvider` instance wrapping the mock client
- **`mock_registry`** — a `VehicleRegistry` pre-loaded with a mock Kia provider and vehicle
- **`app_client`** — an `httpx.AsyncClient` wired to the FastAPI app with a pre-loaded `VehicleRegistry`
- **`mock_ssl`** — patches `ssl.create_default_context` for custom client tests

Provider-specific helpers in `tests/providers/conftest.py`:

- **`assert_normalized_status()`** — validates all expected keys in a parsed vehicle status
- **`install_mock_module()`** / **`cleanup_modules()`** — manage `sys.modules` mocks for library-backed providers
- **`make_custom_adapter()`** — creates adapter instances bypassing `__init__` for isolated testing

All tests use the `AUTH_HEADER` constant (`Bearer test-token`) defined in `conftest.py`.

### pytest configuration

Located in `pyproject.toml` (repo root):

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
pythonpath = ["src"]
```

`asyncio_mode = "auto"` means async test functions are automatically detected — no `@pytest.mark.asyncio` decorators needed. `pythonpath = ["src"]` ensures both `import uniclaw` and `import providers` resolve correctly from the repo root.

## Docker Build Targets

The multi-stage Dockerfile defines three targets:

| Target | Base | Description |
|--------|------|-------------|
| `vehicle-service` | `python:3.12-slim` | Production vehicle API — runs as non-root `vehicle` user (UID/GID pinned to 999 for volume stability) |
| `test` | `vehicle-service` | Extends production image with pytest + test dependencies |
| `zeroclaw` | `debian:trixie-slim` | ZeroClaw binary built from Rust source |

Build a specific target:

```bash
docker compose build vehicle-service   # Just the vehicle API
docker compose build zeroclaw          # ZeroClaw (slow first build — Rust compilation)
docker compose build test              # Test image (used by: docker compose run --rm test)
```

> **Note:** The first ZeroClaw build compiles from Rust source and can take ~20 minutes on ARM/Apple Silicon. Subsequent builds use Docker layer caching.

## Structured Logging

The `uniclaw.logging` module provides structured logging with two output formats:

- **Console** (default): Human-readable colored output for local development
- **JSON**: Structured JSON lines for production/Docker log aggregation

Configure via environment variables:
- `LOG_LEVEL`: DEBUG, INFO, WARNING, ERROR (default: INFO)
- `LOG_FORMAT`: console or json (default: console)

In your modules, use:
```python
from uniclaw.logging import get_logger
logger = get_logger(__name__)
```

A `RedactSecretsFilter` automatically scrubs Anthropic keys, Fernet tokens, and session tokens from log output.

## Adding a New Vehicle Provider

The vehicle service uses a provider abstraction defined in `src/uniclaw/provider.py`. Each provider lives in its own subpackage under `src/providers/` — a peer package alongside `uniclaw/`. 29 providers are included: 11 library-backed providers, 16 custom API client providers, the original Kia Connect USA provider, and the Demo provider.

### Provider types

**Library-backed providers** (BMW, Tesla, Hyundai/Kia, Renault, Subaru, Volkswagen, Mazda, Porsche, Skoda, JLR, Audi) wrap a pip package and only need an `adapter.py`.

**Custom client providers** (Ford, OnStar, Mercedes, Volvo, Polestar, Toyota, Nissan, Honda, Stellantis, Rivian, CUPRA, SEAT, Lucid, BYD, NIO, XPeng) include a `client.py` (and optionally `auth.py`) with their own HTTP client implementation ported from Home Assistant integrations.

### To add a new provider:

1. Create a new subpackage in `src/providers/` (e.g., `providers/tesla/`)
2. Subclass `VehicleProvider` from `provider.py` and implement all abstract methods:
   - **Auth:** `authenticate()`, `submit_otp()`, `refresh_session()`, `invalidate()`, `get_auth_status()`
   - **Discovery:** `get_vehicles()` → returns `list[VehicleInfo]`
   - **Status:** `get_vehicle_status(vehicle_id)` → returns normalized status dict
   - **Commands:** `lock()`, `unlock()`, `start_climate()`, `stop_climate()`, `start_charge()`, `stop_charge()`, `set_charge_limits()`, `refresh_vehicle_data()`
   - **Lifecycle:** `start_keepalive()`, `close()`, `check_action_status()`
3. Register the provider in `src/uniclaw/main.py` startup (similar to how existing providers are registered conditionally based on credentials)
4. Add corresponding env vars to `.env.example` and `config.py`
5. Add the provider class to the lazy-import map in `src/providers/__init__.py`
6. Add tests in `tests/providers/test_<provider>.py` (see [tests/README.md](../tests/README.md) for the expected file structure)

**Sync library wrapping pattern** (for libraries without async support):
```python
import asyncio
async def get_vehicle_status(self, vehicle_id: str) -> dict:
    return await asyncio.to_thread(self._sync_get_status, vehicle_id)
```

See `providers/bmw/` for a library-backed example, `providers/ford/` for a custom client example, and `providers/demo/` for a minimal implementation.

## Adding a New Messaging Channel

Messaging channels are configured as ZeroClaw TOML fragments assembled at container startup by `zeroclaw/entrypoint.sh`.

12 channels are currently supported: CLI, WhatsApp Web, WhatsApp Business, Telegram, Discord, Slack, Mattermost, Matrix, IRC, Webhook, Email, and Lark.

To add a new channel:

1. Create `zeroclaw/config.<channel>.toml.tmpl` following the pattern of existing templates
2. Add `ENABLE_<CHANNEL>=false` toggle and channel-specific vars to `.env.example`
3. Update `zeroclaw/entrypoint.sh` to conditionally append the new fragment
4. Add the volume mount in `docker-compose.yml` under the `zeroclaw` service
5. Update `SOUL.md.tmpl` if the agent needs channel-specific behavior

## Adding an Extension

Extensions are standalone services that call the Vehicle API. Unlike ZeroClaw channels (Rust, configured via TOML), extensions run as separate Python services.

Two extensions are implemented: Alexa (Amazon Alexa skill) and Google Home (Smart Home action).

To add a new extension:

1. Create a subdirectory: `extensions/myext/`
2. Add a Dockerfile, `requirements.txt`, and source code
3. Add a service block in `docker-compose.yml` under a Docker Compose profile
4. The extension calls the Vehicle API at `http://vehicle-service:8100`
5. Include `OAUTH_<NAME>_CLIENT_ID` / `OAUTH_<NAME>_CLIENT_SECRET` and
   `VEHICLE_SERVICE_URL` in the service's environment; the extension exchanges
   them for a scoped JWT at `POST /oauth/token`

See `extensions/alexa/` and `extensions/google_home/` for complete implementations.

## Environment Variables

All configuration flows through environment variables, loaded by `pydantic-settings` (with `.env` fallback). See `.env.example` for the full list.

Key settings for development:

| Variable | Default | Description |
|----------|---------|-------------|
| `DEMO_ENABLED` | `false` | Enable demo provider with fake vehicles |
| `OAUTH_JWT_SECRET` | — | Required. Signing secret for issued JWTs |
| `OAUTH_ZEROCLAW_CLIENT_SECRET` | — | Client secret for the ZeroClaw agent |
| `TOKEN_PERSIST_PATH` | `./vehicle_session.json` | Where to save the session |
| `VEHICLE_SERVICE_HOST` | `127.0.0.1` | Bind host for local dev |
| `VEHICLE_SERVICE_PORT` | `8100` | Bind port |
| `SECRETS_KEY_PATH` | `/app/secrets/encryption.key` | Fernet key file path |
| `WEBAUTHN_EXTRA_ORIGINS` | `tauri://localhost,https://tauri.localhost` | Extra WebAuthn origins trusted for step-up assertions |
| `LOG_LEVEL` | `INFO` | Logging level (DEBUG, INFO, WARNING, ERROR) |
| `LOG_FORMAT` | `console` | Log output format (`console` or `json`) |

Vehicle provider credentials (27 providers) and channel settings (12 channels) are also in `.env.example`. Providers auto-register when their credentials are present.

Authentication is OAuth2 client-credentials only — there is no static API token.
Clients exchange `OAUTH_<NAME>_CLIENT_ID` + `OAUTH_<NAME>_CLIENT_SECRET` for a
scoped, short-lived JWT at `POST /oauth/token`.

## Code Style

- Python code follows standard Python conventions (no strict linter enforced yet)
- Use type hints for function signatures
- Async everywhere — the vehicle service is fully async (FastAPI + aiohttp)
- Keep provider logic isolated in the provider file; `main.py` should stay provider-agnostic

## Troubleshooting Development Issues

**`ModuleNotFoundError: No module named 'uniclaw'`** — Make sure you installed with `pip install -e ".[dev]"` from the repo root, or check that `pythonpath = ["src"]` is in your `pyproject.toml`.

**Tests fail with missing env vars** — The test `conftest.py` sets defaults via `os.environ.setdefault(...)`. If you've exported conflicting values in your shell, they'll take precedence.

**Port 8100 already in use** — Another instance (or the Docker container) is running. Stop it with `docker compose down` or change the port via `VEHICLE_SERVICE_PORT`.

**Provider import errors** — Library-backed providers require their pip dependencies to be installed. Run `pip install -r requirements.txt` to get all dependencies. Custom client providers only need `aiohttp`.
