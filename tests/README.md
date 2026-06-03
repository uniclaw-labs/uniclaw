# Test Suite

4,800+ tests across Python, Rust, and Frontend. All Python tests are fully mocked
— no real OEM API calls in CI. Live-API tests are in `tests/integration/` and
run nightly only.

## Five-Tier Structure

```
                        [ Playwright E2E ]     ← desktop/e2e/
                       (15 tests, browser mode)

                    [ Integration tests ]       ← tests/integration/
                  (live OEM APIs, nightly only)

              [ Contract tests ]                ← tests/contract/
           (498 tests — all 30+ providers ABC)

         [ Functional tests ]                   ← tests/functional/
      (26 tests — full FastAPI HTTP path)

   [ Unit tests ]                               ← tests/{core,providers,extensions}/
  (4,348 tests — isolated, fully mocked)
```

| Tier | Count | Marker | Runs in CI | Description |
|---|---|---|---|---|
| unit | ~4,348 | (default) | ✅ every PR | Isolated provider/core/extension tests |
| functional | 26 | `functional` | ✅ every PR | Real FastAPI app, mocked HTTP |
| contract | 498 | `contract` | ✅ every PR | All providers through ABC interface |
| integration | ~20 | `integration` | ❌ nightly | Live OEM APIs, real credentials |
| e2e (browser) | ~15 | — (TS/Playwright) | ✅ every PR | React UI + mocked Tauri invoke |
| e2e (Tauri) | ~5 | — (TS/Playwright) | ❌ nightly | Real Tauri binary + real backend |

## Directory Structure

```
tests/
├── conftest.py              # Root fixtures: mock_registry, app_client, AUTH_HEADER
├── helpers/
│   └── aiohttp_mocks.py     # MockResponse, make_mock_session, make_multi_response_session
│
├── core/                    # Unit: core uniclaw package (869 tests)
│   ├── test_api.py          # FastAPI endpoint routes
│   ├── test_auth.py         # AuthManager: login, OTP, session refresh
│   ├── test_config.py       # pydantic-settings configuration loading
│   ├── test_encrypt.py      # Secret encryption CLI
│   ├── test_main.py         # Startup lifecycle, provider registration
│   ├── test_models.py       # Pydantic request/response model validation
│   ├── test_mtls.py         # mTLS config resolution + server/client wiring
│   ├── test_registry.py     # VehicleRegistry: registration, lookup
│   ├── test_release_gate.py # Release gate: secret age + audit-chain integrity
│   ├── test_rotate_key.py   # Encryption key + JWT/client secret rotation CLI
│   ├── test_security.py     # Security hardening (timing attacks, file perms)
│   ├── test_formatters.py   # Structured logging formatter and redaction
│   ├── test_scripts.py      # CLI utility and entrypoint script tests
│   ├── test_oauth.py        # OAuth2 authorization server (JWT, scopes)
│   ├── test_agent_containment_validator.py # Agent read/write containment readiness
│   ├── test_loopback_bind_validator.py # Network exposure (loopback-bind) readiness
│   ├── test_vehicle_confirmation.py # Confirm-token intent/approval gates
│   ├── test_webauthn.py     # WebAuthn step-up relying party (Touch ID)
│   ├── test_policy.py       # Write-confirmation policy engine (escalation rules)
│   ├── test_channel_oauth.py # Channel OAuth2 (Slack, Discord, WA Business)
│   ├── test_startup.py      # Startup sequence and provider registration
│   ├── test_coverage_gaps.py
│   ├── test_install_local.py # install-local.sh: syntax, security, encryption
│   ├── test_local_scripts.py # telegram_fallback.py + channel_suppression_monitor.py
│   └── test_entrypoint_security.py # entrypoint.py: wildcard-bind guard
│
├── providers/               # Unit: one test file per OEM provider (2,990 tests)
│   ├── conftest.py          # Shared constants, assert helpers, adapter factories
│   ├── test_contract.py     # Legacy cross-provider parametrized tests
│   ├── test_audi.py         # … (one file per provider)
│   └── test_xpeng.py
│
├── extensions/              # Unit: voice assistants + command router (489 tests)
│   ├── test_alexa.py
│   ├── test_google_home.py
│   ├── test_command_router.py
│   └── test_confirm_buttons.py # Command-router owner-confirm button flow
│
├── functional/              # Functional: full HTTP path, mock provider only (26 tests)
│   ├── conftest.py          # functional_app_client, make_fake_provider factory
│   └── providers/
│       ├── test_token_refresh.py   # OAuthExpired → refresh → 200 regression
│       ├── test_vehicle_status.py  # GET /vehicles/{id}/status
│       └── test_commands.py        # lock/unlock/climate/charge endpoints
│
├── contract/                # Contract: all 30+ providers through ABC (498 tests)
│   ├── conftest.py          # ALL_PROVIDERS registry, provider_instance fixture
│   ├── test_provider_interface.py  # async method signatures, property types
│   └── test_status_schema.py       # _parse_status({}) returns required keys
│
└── integration/             # Integration: live OEM APIs (excluded from CI)
    ├── conftest.py          # require_env(), require_write_permission()
    └── providers/
        ├── test_kia_live.py    # Live KIA: auth, status, lock/unlock
        └── test_tesla_live.py  # Live Tesla Fleet API: status, token refresh cycle

desktop/e2e/                 # E2E: browser mode (Playwright, TypeScript)
├── playwright.config.ts     # baseURL :1420, webServer: vite dev
├── fixtures.ts              # mockPage, withApiMock (route interception)
├── setup-wizard.e2e.ts
├── dashboard.e2e.ts
├── navigation.e2e.ts
├── docker-controls.e2e.ts
├── ai-mode-selection.e2e.ts
└── tauri/                   # E2E: Tauri binary mode (nightly, not in CI)
    ├── playwright.tauri.config.ts
    └── app.tauri.ts
```

## Running Tests

```bash
# ── Full suite (Docker, matches CI) ──────────────────────────────────
docker compose run --rm test

# ── Individual tiers ─────────────────────────────────────────────────
pytest tests/core/ tests/extensions/     # unit: core + extensions
pytest tests/providers/                  # unit: all providers
pytest tests/functional/ -m functional  # functional tests
pytest tests/contract/  -m contract     # contract tests

# ── Live integration (requires real credentials in .env) ──────────────
pytest tests/integration/ -m integration   # skips without credentials

# ── Playwright E2E (browser mode) ────────────────────────────────────
cd desktop && npm run test:e2e

# ── Playwright E2E (Tauri binary mode) ───────────────────────────────
cd desktop && npm run test:e2e:tauri       # requires Tauri build

# ── Parallel execution (automatic via addopts) ────────────────────────
# -n auto is already in pyproject.toml addopts; no flags needed locally
pytest tests/providers/ -n 8   # explicit worker count
```

## pytest Markers

```
unit        Fast, fully-mocked unit tests. Default tier (no marker needed).
functional  Full HTTP path through FastAPI. Provider HTTP is mocked.
contract    Cross-provider ABC interface assertions, parametrized.
integration Live API calls requiring real credentials. Skipped in CI by addopts.
```

## Key Conventions

### Async by default

`asyncio_mode = "auto"` in `pyproject.toml`. No `@pytest.mark.asyncio` needed.

### No real API calls in CI

Unit and functional tests use `MockResponse` + `make_mock_session` (custom clients)
or `MagicMock`/`AsyncMock` (library-backed providers). Integration tests require
real env vars and are auto-excluded via `-m 'not integration'` in `addopts`.

### Auth header

```python
from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

async def test_endpoint(app_client):
    resp = await app_client.get("/vehicles", headers=AUTH_HEADER)
```

### Functional test pattern

```python
from tests.functional.conftest import functional_app_client, make_fake_provider

async def test_status_returns_200():
    provider = make_fake_provider("demo", vehicles=[...], status={...})
    async with functional_app_client({"demo": provider}) as client:
        resp = await client.get("/vehicles/demo-ev/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
```

### Contract test: adding a new provider

Add an entry to `ALL_PROVIDERS` in `tests/contract/conftest.py`:
```python
("my_oem", "providers.my_oem.adapter", "MyOemProvider", _setup_my_oem),
```

Then implement `_setup_my_oem(provider)` to set required attributes via `__new__`.
The contract suite will automatically run all 16 interface assertions against it.

### Writing provider tests

See the detailed patterns in the original README section preserved below.

---

## Provider Test Patterns

### Custom-client providers (Ford, OnStar, Mercedes, etc.)

```python
from tests.helpers.aiohttp_mocks import MockResponse, make_mock_session
from tests.providers.conftest import make_custom_adapter

provider = make_custom_adapter(FordProvider)

async def test_lock():
    client._session = make_mock_session("post", MockResponse(200, json_data={"status":"ok"}))
    result = await client.lock("VIN")
    assert result["status"] == "ok"
```

### Library-backed providers (BMW, Tesla, Hyundai/Kia, etc.)

```python
from tests.providers.conftest import install_mock_module

install_mock_module("bimmer_connected")
install_mock_module("bimmer_connected.account")

with patch("bimmer_connected.account.MyBMWAccount") as MockAccount:
    from providers.bmw.adapter import BmwProvider
    provider = BmwProvider.__new__(BmwProvider)
    provider._authenticated = True
```

### Bypass `__init__` with `__new__`

All test fixtures use `__new__` to avoid side effects (HTTP calls, file reads,
subprocess spawns) during construction. Always set required attributes manually:
```python
provider = MyProvider.__new__(MyProvider)
provider._authenticated = False
provider._login_error = None
provider._otp_pending = False
```

<p align="center">
  <img src="architecture.svg" alt="Test Architecture" width="800" />
</p>

## Directory Structure

```
tests/
├── conftest.py              # Root fixtures: mock_kia_client, mock_registry, app_client, channel_client, etc.
├── helpers/
│   └── aiohttp_mocks.py     # MockResponse, make_mock_session, make_multi_response_session
├── core/                    # Core uniclaw package tests
│   ├── test_api.py          # FastAPI endpoint tests (all routes)
│   ├── test_auth.py         # AuthManager: login, OTP, session refresh, persistence
│   ├── test_config.py       # pydantic-settings configuration loading
│   ├── test_encrypt.py      # Secret encryption CLI
│   ├── test_main.py         # Startup lifecycle, provider registration
│   ├── test_models.py       # Pydantic request/response model validation
│   ├── test_mtls.py         # mTLS config resolution + server/client wiring
│   ├── test_registry.py     # VehicleRegistry: registration, lookup, multi-provider
│   ├── test_release_gate.py # Release gate: secret age + audit-chain integrity
│   ├── test_rotate_key.py   # Encryption key + JWT/client secret rotation CLI
│   ├── test_security.py     # Security hardening (timing attacks, non-root, file perms)
│   ├── test_formatters.py   # Structured logging formatter and redaction filter tests
│   ├── test_scripts.py      # CLI utility and entrypoint script tests
│   ├── test_oauth.py        # OAuth2 authorization server (JWT, scopes, client registry)
│   ├── test_channel_oauth.py # Channel OAuth2 (Slack, Discord, WA Business, Lark)
│   ├── test_startup.py      # Startup sequence and provider registration
│   ├── test_coverage_gaps.py # Coverage gap identification
│   ├── test_install_local.py # install-local.sh: syntax, security hardening, encryption lifecycle (57 tests)
│   ├── test_local_scripts.py # telegram_fallback.py + channel_suppression_monitor.py unit tests (88 tests)
│   └── test_entrypoint_security.py # entrypoint.py: wildcard-bind guard, secret logging hygiene (12 tests)
├── providers/               # One test file per vehicle provider (29 files)
│   ├── conftest.py          # Shared constants, assertion helpers, adapter factories
│   ├── test_contract.py     # Cross-provider parametrized interface tests
│   ├── test_audi.py
│   ├── test_bmw.py
│   ├── ...                  # (one file per provider)
│   └── test_xpeng.py
└── extensions/              # Extension tests (voice assistants, AI modes)
    ├── test_alexa.py        # Alexa skill: all intents, slot handling, error responses
    ├── test_google_home.py  # Google Home: Smart Home traits, QUERY/EXECUTE/SYNC
    └── test_command_router.py  # Command router: menu system, API calls, formatting (~232 tests)
```

## Running Tests

```bash
# Via Docker (recommended — matches CI environment)
docker compose run --rm test

# Locally
source .venv/bin/activate
pytest -v

# Single file or directory
pytest tests/providers/test_ford.py -v
pytest tests/core/ -v

# With coverage report
pytest --cov=uniclaw --cov=providers --cov=extensions --cov-report=term-missing tests/
```

## Key Conventions

### Async by default

`asyncio_mode = "auto"` is set in `pyproject.toml` — async test functions are auto-detected. No need for `@pytest.mark.asyncio` decorators.

### No real API calls

Every test uses mocked clients. Custom clients use `MockResponse` + `make_mock_session` from `tests/helpers/aiohttp_mocks.py`. Library-backed providers use `MagicMock` for their third-party library objects.

### Auth header

All authenticated API requests use `AUTH_HEADER` from `tests/conftest.py`:

```python
from tests.conftest import AUTH_HEADER

async def test_some_endpoint(app_client):
    resp = await app_client.get("/vehicles", headers=AUTH_HEADER)
    assert resp.status_code == 200
```

## Writing Provider Tests

Each provider has a single test file at `tests/providers/test_<provider>.py` organized with clear test class sections.

### Custom-client providers (16 providers: Ford, OnStar, Mercedes, etc.)

These providers include both a `client.py` (HTTP client) and an `adapter.py` (VehicleProvider subclass). Tests cover both:

```python
"""Tests for the Ford provider adapter and client."""

from tests.helpers.aiohttp_mocks import MockResponse, make_mock_session
from tests.providers.conftest import make_custom_adapter, assert_normalized_status

# ── Client Tests ──────────────────────────────────────────
class TestFordClient:
    """FordPassClient: init, auth, API methods, error handling."""

# ── Adapter: Lifecycle ────────────────────────────────────
class TestFordAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

# ── Adapter: Vehicle Discovery ────────────────────────────
class TestFordAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

# ── Adapter: Commands ─────────────────────────────────────
class TestFordAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

# ── Adapter: Status Parsing ───────────────────────────────
class TestFordAdapterStatusParsing:
    """_parse_status() with full data, empty data, edge cases."""

# ── Adapter: Error Handling ───────────────────────────────
class TestFordAdapterErrorHandling:
    """VehicleApiError passthrough, AuthError guards, exception wrapping."""
```

**Creating client instances:** Use `__new__` to bypass `__init__` side effects:

```python
def _make_client(cls, **extra):
    c = cls.__new__(cls)
    c._session = None
    c._token = None
    for k, v in extra.items():
        setattr(c, k, v)
    return c
```

**Creating adapter instances:** Use `make_custom_adapter()` from `tests/providers/conftest.py`:

```python
from tests.providers.conftest import make_custom_adapter

provider = make_custom_adapter(FordProvider)
# Sets _authenticated=True, _login_error=None, _client=AsyncMock()
```

**Mocking HTTP calls:** Use `MockResponse` and `make_mock_session`:

```python
from tests.helpers.aiohttp_mocks import MockResponse, make_mock_session

async def test_lock(self, mock_ssl):
    client = _make_client(FordPassClient, _token="tok", _vin="VIN")
    client._session = make_mock_session("post", MockResponse(200, json_data={"status": "ok"}))
    result = await client.lock("VIN")
    assert result["status"] == "ok"
```

### Library-backed providers (11 providers: BMW, Tesla, Hyundai/Kia, etc.)

These providers wrap a third-party pip package. The library must be mocked via `sys.modules` before the adapter module is imported:

```python
from tests.providers.conftest import install_mock_module, cleanup_modules

# At module level — mock the library before importing the adapter
install_mock_module("bimmer_connected")
install_mock_module("bimmer_connected.account")
install_mock_module("bimmer_connected.api.regions")

class TestBmwAdapterLifecycle:
    @pytest.fixture
    def provider(self):
        with (
            patch("bimmer_connected.account.MyBMWAccount") as MockAccount,
            patch("bimmer_connected.api.regions.Regions") as MockRegions,
        ):
            MockRegions.NORTH_AMERICA = "NA"
            from providers.bmw.adapter import BmwProvider

            p = BmwProvider(username="user", password="pass")
            p._account = MockAccount.return_value
            yield p
```

### Status normalization

All providers must return a normalized status dict with a consistent set of keys. Use `assert_normalized_status()` from `tests/providers/conftest.py` to validate:

```python
from tests.providers.conftest import assert_normalized_status

async def test_get_vehicle_status(self, provider):
    result = await provider.get_vehicle_status("VIN")
    assert_normalized_status(result)
    assert result["battery_percent"] == 78
```

Expected keys: `battery_percent`, `is_charging`, `is_plugged_in`, `battery_preconditioning`, `charge_remaining_minutes`, `charge_limits` (`ac`, `dc`), `ev_range_miles`, `fuel_range_miles`, `total_range_miles`, `doors_locked`, `doors` (`front_left`, `front_right`, `back_left`, `back_right`, `trunk`, `hood`), `engine_on`, `climate_on`, `climate_temp`, `defrost_on`, `location` (`lat`, `lon`), `odometer`, `battery_12v_percent`, `tire_pressure_warning`, `low_fuel_light`, `last_synced`.

## Writing Core Tests

Core tests live in `tests/core/` and test the `uniclaw` package (API routes, auth, config, models, encryption, security).

**API endpoint tests** use the `app_client` fixture from the root `conftest.py`:

```python
from tests.conftest import AUTH_HEADER

async def test_vehicles_list(app_client):
    resp = await app_client.get("/vehicles", headers=AUTH_HEADER)
    assert resp.status_code == 200
    vehicles = resp.json()["vehicles"]
    assert len(vehicles) == 1
```

**Model tests** directly instantiate Pydantic models and test validation:

```python
from uniclaw.models import ClimateRequest

def test_climate_defaults():
    req = ClimateRequest(temp=72)
    assert req.duration == 10
    assert req.defrost is False
```

## Writing Extension Tests

Extension tests live in `tests/extensions/` and test Alexa, Google Home, and command router integrations.

These tests mock the vehicle API calls (the extensions make HTTP requests to the vehicle service). Each intent/trait should be tested with both success and error cases.

### Command Router Tests (~232 tests)

`tests/extensions/test_command_router.py` covers the command mode extension, which provides a numbered menu system with no LLM dependency. Test classes cover:

- **`parse_command`** — Input parsing for numbered menu selections and free-text commands
- **`classify`** — Confidence-scored intent classification with prompt-injection resistance (injected writes never execute; conflicting writes flagged ambiguous)
- **`resolve_vehicle`** — Fuzzy single-vehicle resolution from free text
- **`build_api_call`** — Translating menu selections into vehicle API calls
- **`format_status`** — Formatting vehicle status responses for display
- **`format_location`** — Formatting location data with map links
- **`format_command_result`** — Formatting lock/unlock/climate/charge command results
- **`format_vehicle_menu`** — Building numbered vehicle selection menus
- **Chat completions endpoint** — OpenAI-compatible `/v1/chat/completions` serving menu responses
- **Health endpoint** — Liveness and readiness checks
- **Session management** — Per-user session state, menu navigation, timeouts
- **Multi-vehicle flow** — Vehicle selection across multiple providers

### Confirm-Button Tests

`tests/extensions/test_confirm_buttons.py` covers the owner-confirm human-in-the-loop gate for sensitive writes:

- **`ConfirmRenderer` discovery** — Auto-discovered channel adapters (Telegram, Slack, Discord) plus the universal numbered-text fallback
- **Native rendering** — Channel-native interactive payloads (Telegram inline keyboard, Slack Block Kit, Discord components)
- **Reply parsing** — Button `callback_data` and typed confirm/cancel keyword decisions
- **Confirm-button gate** — `ENABLE_CONFIRM_BUTTONS` flow: create intent → render → confirm approves+executes, cancel/foreign-intent rejects without executing

## Cross-Provider Contract Tests

`tests/providers/test_contract.py` contains parametrized tests that verify shared behaviour across all 16 custom-client providers:

- **Client initialization** — all clients start with no session/token
- **Session lifecycle** — `_ensure_session` creates session, `close` tears it down
- **Auth headers** — correct structure per client
- **Error mapping** — `_handle_response` maps 401 to `AuthError`, 429 to `RateError`, etc.
- **Adapter properties** — `provider_type`, `authenticated`, `login_error` all work
- **Command error wrapping** — all commands wrap exceptions in `VehicleApiError`

Do not split parametrized tests into individual provider files — they belong in `test_contract.py`.

## Shared Test Helpers

### `tests/conftest.py` (root)

| Fixture | Description |
|---------|-------------|
| `mock_kia_client` | MagicMock with AsyncMock methods for every Kia API call |
| `mock_kia_provider` | KiaProvider wrapping the mock client |
| `mock_registry` | VehicleRegistry with mock Kia provider + vehicle |
| `app_client` | httpx.AsyncClient wired to the FastAPI app |
| `_disable_rate_limit` | Auto-fixture: disables slowapi rate limiting |
| `mock_ssl` | Patches `ssl.create_default_context` |
| `AUTH_HEADER` | `{"Authorization": "Bearer test-token"}` |

### `tests/providers/conftest.py`

| Helper | Description |
|--------|-------------|
| `EXPECTED_STATUS_KEYS` | Set of all required keys in a normalized status dict |
| `EXPECTED_DOOR_KEYS` | Set of required door sub-keys |
| `assert_normalized_status(status)` | Assert a status dict has all required keys and sub-structure |
| `install_mock_module(name)` | Insert MagicMock into `sys.modules` for a library and its parents |
| `cleanup_modules(*prefixes)` | Remove all `sys.modules` entries matching prefixes |
| `make_custom_adapter(cls, **extra)` | Create adapter via `__new__`, set default attrs, skip `__init__` |

### `tests/helpers/aiohttp_mocks.py`

| Helper | Description |
|--------|-------------|
| `MockResponse(status, json_data, text, headers)` | Fake `aiohttp.ClientResponse` with async `.json()` and `.text()` |
| `make_mock_session(method, response)` | Returns a MagicMock session where `session.<method>()` returns `response` |
| `make_multi_response_session(responses)` | Returns a session that yields responses in sequence across calls |

## Checklist: Adding Tests for a New Provider

1. Create `tests/providers/test_<provider>.py`
2. Add docstring: `"""Tests for the <Provider> provider adapter and client."""`
3. If library-backed: mock the library via `install_mock_module()` before importing the adapter
4. If custom-client: use `MockResponse` + `make_mock_session` for HTTP mocking
5. Include test classes for: lifecycle, vehicle discovery, commands, status parsing, error handling
6. Validate status output with `assert_normalized_status()`
7. Test both success and error paths for `authenticate()`, `refresh_session()`, and all commands
8. Test `AuthError` guards (commands should fail when `authenticated is False`)
9. Run: `pytest tests/providers/test_<provider>.py -v`
10. Verify coverage: `pytest --cov=providers.<provider> --cov-report=term-missing tests/providers/test_<provider>.py`

## Checklist: Validating a Bug Fix

1. Write a test that reproduces the bug (should fail without the fix)
2. Apply the fix
3. Run the failing test to confirm it passes
4. Run the full suite to confirm no regressions: `docker compose run --rm test`
5. Place the test in the appropriate file based on what it tests:
   - API route bug → `tests/core/test_api.py`
   - Provider bug → `tests/providers/test_<provider>.py`
   - Auth bug → `tests/core/test_auth.py`
   - Extension bug → `tests/extensions/test_<extension>.py`

## Checklist: Validating a New Feature

1. Add tests for the happy path
2. Add tests for edge cases and error conditions
3. If the feature adds a new API endpoint, add tests in `tests/core/test_api.py`
4. If the feature adds a new provider command, add tests in the provider's test file
5. Run with coverage to ensure the new code is covered:
   ```bash
   pytest --cov=uniclaw --cov=providers --cov=extensions --cov-report=term-missing tests/
   ```
6. Ensure overall coverage stays above 95%

## Common Pitfalls

**PropertyMock class pollution:** Never use `type(instance).property = PropertyMock(...)` without restoring the original descriptor afterward. This replaces the class-level property for *all* instances and pollutes subsequent tests. Use `patch.object` context managers instead.

**sys.modules leaking between tests:** Library-backed provider tests must clean up `sys.modules` if they insert mock modules at the module level. Use `cleanup_modules()` in a fixture teardown if needed.

**pydantic-settings environment override:** `pydantic-settings` v2 prefers environment variables over `__init__` kwargs. Use `patch.dict(os.environ)` or `Settings.model_construct()` to control test values.

---

## Desktop Tests (Rust + Frontend)

### Rust Tests (76 tests)

Located in `desktop/src-tauri/src/` as `#[cfg(test)] mod tests` blocks within each source file.

```bash
# Via Docker (recommended)
docker compose --profile test run --rm rust-test

# With coverage
docker compose --profile test run --rm rust-test cargo llvm-cov --lcov

# Locally
cd desktop/src-tauri && cargo test
```

**Test files:**

| File | Tests | What's Tested |
|------|-------|---------------|
| `api.rs` | 11 | `api_base()` env fallback, `build_oauth_params()`, `parse_token_response()` JSON parsing |
| `docker.rs` | 19 | NDJSON parsing, `build_start_args()`, `build_logs_args()`, `parse_compose_version()` |
| `config.rs` | 29 | `is_sensitive()`, `generate_random_hex()`, template parsing, env file writing |
| `deep_link.rs` | 8 | OAuth callback URL parsing, partial params, duplicate params |

**Pattern:** Pure functions are extracted from `#[tauri::command]` handlers and tested independently, avoiding Tauri runtime dependencies.

### Frontend Tests (~163 tests)

Located in `desktop/src/**/__tests__/` directories. Uses vitest + @testing-library/react + jsdom.

```bash
cd desktop

# Run all tests
npm test

# Watch mode
npm run test:watch

# With coverage report
npm run test:coverage
```

**Directory structure:**

```
desktop/src/
├── utils/__tests__/format.test.ts          # capitalize, formatSyncTime
├── api/__tests__/
│   ├── client.test.ts                      # apiFetch, ApiError, Bearer token, timeout
│   ├── docker.test.ts                      # Tauri invoke wrappers
│   ├── vehicles.test.ts                    # Vehicle API functions
│   └── providers.test.ts                   # Provider API functions
├── stores/__tests__/
│   ├── authStore.test.ts                   # Token management, authenticate, expiry
│   └── settingsStore.test.ts               # Settings defaults and setters
├── hooks/__tests__/
│   ├── useVehicles.test.ts                 # Parallel fetch, status fallback
│   ├── useDocker.test.ts                   # Docker query config
│   ├── useProviders.test.ts                # Token-gated provider fetch
│   └── useSetupCheck.test.ts               # Tauri store read
├── components/__tests__/
│   ├── BatteryGauge.test.tsx               # Null, color thresholds, charging, clamp
│   ├── DoorDiagram.test.tsx                # Null, locked/unlocked states
│   ├── VehicleCard.test.tsx                # Heading, subtitle, link, status data
│   ├── CommandButton.test.tsx              # Click, feedback, disabled, pending
│   ├── StatusBar.test.tsx                  # Loading, count, dot colors
│   ├── Sidebar.test.tsx                    # Nav links, app name
│   └── LogViewer.test.tsx                  # Refresh, line selector, data
├── pages/__tests__/
│   ├── Dashboard.test.tsx                  # Auth warning, services, vehicles
│   ├── Settings.test.tsx                   # Poll interval, auto-start, compose path
│   ├── Logs.test.tsx                       # Service selector, LogViewer
│   ├── Providers.test.tsx                  # Provider list, add modal, OTP badge
│   └── SetupWizard.test.tsx                # Data exports, FieldInput rendering
└── __tests__/
    ├── setup.ts                            # Global Tauri API mocks
    ├── test-utils.tsx                      # renderWithProviders helper
    └── integration/
        ├── dashboard-flow.test.tsx          # Full dashboard with vehicles + services
        ├── vehicle-detail-flow.test.tsx     # Detail page, commands, loading
        └── setup-flow.test.tsx              # Wizard step navigation
```

**Test infrastructure:**

- `setup.ts` — Global mocks for all Tauri APIs (`invoke`, `plugin-store`, `plugin-shell`, `plugin-dialog`, `plugin-notification`, `plugin-process`, `plugin-log`)
- `test-utils.tsx` — `renderWithProviders()` wraps components in QueryClientProvider + BrowserRouter
- Integration tests use MemoryRouter + mocked fetch/invoke to test full page flows

**Key conventions:**

- Hooks are tested with `renderHook()` from `@testing-library/react`
- Zustand stores are set/reset via `useAuthStore.setState()` in beforeEach/afterEach
- React Query uses `retry: false` and `gcTime: 0` in test client
- Tauri `invoke` calls are mocked globally; individual tests override via `mockInvoke.mockImplementation()`
- API calls (`fetch`) are intercepted by replacing `globalThis.fetch` with `vi.fn()`
