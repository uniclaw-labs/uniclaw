# Development Guide

This guide covers setting up a local development environment, running tests, and contributing to the UniClaw project.

## Prerequisites

- Python 3.12+
- Docker and Docker Compose v2
- Git

## Project Layout

```
uniclaw/
  vehicle-service/          # FastAPI vehicle API (Python)
    vehicle_service/        # Application package
      main.py               # API routes and startup lifecycle
      kia_provider.py       # Kia Connect USA client (provider adapter)
      auth.py               # Auth manager: OTP flow, session refresh, persistence
      models.py             # Pydantic request/response models
      config.py             # Settings via pydantic-settings (env + .env)
      crypto.py             # Fernet encryption helpers
      errors.py             # Exception classes (AuthError, RateError, etc.)
      encrypt.py            # CLI tool to encrypt KIA_PASSWORD in .env
    tests/                  # pytest suite
      conftest.py           # Shared fixtures (mock KiaClient, async test client)
      test_api.py           # API endpoint tests
      test_auth.py          # Auth manager tests
      test_models.py        # Model validation tests
    pyproject.toml          # Project metadata, dependencies, pytest config
    requirements.txt        # Pinned production dependencies
  zeroclaw/                 # ZeroClaw AI agent configuration
    config.base.toml.tmpl   # Base config template (provider, agent, security)
    config.whatsapp.toml.tmpl   # WhatsApp channel fragment
    config.telegram.toml.tmpl   # Telegram channel fragment
    SOUL.md.tmpl            # Agent personality template
    AGENTS.md               # Agent tool reference
    entrypoint.sh           # Assembles config fragments and starts ZeroClaw
  Dockerfile                # Multi-stage: vehicle-service, zeroclaw, test
  docker-compose.yml        # Service orchestration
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
cd vehicle-service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e ".[dev]"   # Installs pytest, httpx, pytest-asyncio
```

### 3. Run the vehicle service locally

```bash
# From the vehicle-service/ directory with the venv activated
# Ensure .env is in the project root or set env vars directly
KIA_USERNAME=test@example.com \
KIA_PASSWORD=testpass \
KIA_VEHICLE_ID=TEST123 \
VEHICLE_API_TOKEN=dev-token \
TOKEN_PERSIST_PATH=/tmp/dev_session.json \
  uvicorn vehicle_service.main:app --host 127.0.0.1 --port 8100 --reload
```

The `--reload` flag enables auto-reload on code changes. Interactive API docs are available at `http://localhost:8100/docs`.

## Running Tests

### Via Docker (recommended for CI parity)

```bash
docker compose run --rm test
```

This builds the `test` target from the Dockerfile and runs the full pytest suite (37 tests covering models, auth logic, and all API endpoints).

### Locally with pytest

```bash
cd vehicle-service
source .venv/bin/activate
pytest -v
```

The test suite uses fully mocked `KiaClient` instances — no real API calls are made. See `tests/conftest.py` for the shared fixtures:

- **`mock_kia_client`** — a `MagicMock` with `AsyncMock` methods for every Kia API call
- **`app_client`** — an `httpx.AsyncClient` wired to the FastAPI app with a pre-authenticated `AuthManager`

All tests use the `AUTH_HEADER` constant (`Bearer test-token`) defined in `conftest.py`.

### pytest configuration

Located in `vehicle-service/pyproject.toml`:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

`asyncio_mode = "auto"` means async test functions are automatically detected — no `@pytest.mark.asyncio` decorators needed.

## Docker Build Targets

The multi-stage Dockerfile defines three targets:

| Target | Base | Description |
|--------|------|-------------|
| `vehicle-service` | `python:3.12-slim` | Production vehicle API — runs as non-root `vehicle` user |
| `test` | `vehicle-service` | Extends production image with pytest + test dependencies |
| `zeroclaw` | `debian:trixie-slim` | ZeroClaw binary built from Rust source |

Build a specific target:

```bash
docker compose build vehicle-service   # Just the vehicle API
docker compose build zeroclaw          # ZeroClaw (slow first build — Rust compilation)
docker compose build test              # Test image (used by: docker compose run --rm test)
```

> **Note:** The first ZeroClaw build compiles from Rust source and can take ~20 minutes on ARM/Apple Silicon. Subsequent builds use Docker layer caching.

## Adding a New Vehicle Provider

The vehicle service is designed around a provider pattern. Currently only `kia_provider.py` (Kia Connect USA) is implemented.

To add a new provider:

1. Create a new file in `vehicle_service/` (e.g., `tesla_provider.py`)
2. Implement the same async methods used by `AuthManager`:
   - `get_vehicles()` — list vehicles on the account
   - `get_cached_vehicle_status(vehicle_id)` — return cached status
   - `request_vehicle_data_sync(vehicle_id)` — force a fresh data pull
   - `lock(vehicle_id)`, `unlock(vehicle_id)` — door controls
   - `start_climate(...)`, `stop_climate(vehicle_id)` — climate controls
   - `start_charge(vehicle_id)`, `stop_charge(vehicle_id)` — charge controls
   - `set_charge_limits(vehicle_id, ac_limit, dc_limit)` — charge limit config
   - `check_last_action_finished(vehicle_id)` — poll action status
3. Update `auth.py` to accept a provider selection
4. Add corresponding env vars to `.env.example` and `config.py`

## Adding a New Messaging Channel

Messaging channels are configured as ZeroClaw TOML fragments assembled at container startup by `zeroclaw/entrypoint.sh`.

To add a new channel:

1. Create `zeroclaw/config.<channel>.toml.tmpl` following the pattern of existing templates
2. Add `ENABLE_<CHANNEL>` toggle and channel-specific vars to `.env.example`
3. Update `zeroclaw/entrypoint.sh` to conditionally append the new fragment
4. Add the volume mount in `docker-compose.yml` under the `zeroclaw` service
5. Update `SOUL.md.tmpl` if the agent needs channel-specific behavior

## Environment Variables

All configuration flows through environment variables, loaded by `pydantic-settings` (with `.env` fallback). See `.env.example` for the full list.

Key settings for development:

| Variable | Default | Description |
|----------|---------|-------------|
| `KIA_USERNAME` | — | Required. Kia Connect email |
| `KIA_PASSWORD` | — | Required (or use `KIA_PASSWORD_ENCRYPTED`) |
| `VEHICLE_API_TOKEN` | — | Required. Bearer token for API auth |
| `TOKEN_PERSIST_PATH` | `./vehicle_session.json` | Where to save the session |
| `VEHICLE_SERVICE_HOST` | `127.0.0.1` | Bind host for local dev |
| `VEHICLE_SERVICE_PORT` | `8100` | Bind port |
| `SECRETS_KEY_PATH` | `/app/secrets/encryption.key` | Fernet key file path |

The `Settings` class in `config.py` supports alias resolution — `VEHICLE_API_TOKEN` is preferred but `KIA_API_TOKEN` still works for backwards compatibility.

## Code Style

- Python code follows standard Python conventions (no strict linter enforced yet)
- Use type hints for function signatures
- Async everywhere — the vehicle service is fully async (FastAPI + aiohttp)
- Keep provider logic isolated in the provider file; `main.py` should stay provider-agnostic

## Troubleshooting Development Issues

**`ModuleNotFoundError: No module named 'vehicle_service'`** — Make sure you installed with `pip install -e ".[dev]"` from the `vehicle-service/` directory, or run from the `vehicle-service/` directory.

**Tests fail with missing env vars** — The test `conftest.py` sets defaults via `os.environ.setdefault(...)`. If you've exported conflicting values in your shell, they'll take precedence.

**Port 8100 already in use** — Another instance (or the Docker container) is running. Stop it with `docker compose down` or change the port via `VEHICLE_SERVICE_PORT`.
