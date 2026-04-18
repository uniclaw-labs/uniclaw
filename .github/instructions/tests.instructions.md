---
description: "Use when writing or reviewing tests. Covers Docker-first execution, pytest fixture patterns, provider __new__ bypass, crypto fixtures, and async test setup."
applyTo: "tests/**"
---

# Test Guidelines

## Running Tests

**Canonical command** (matches CI exactly):
```bash
docker compose run --rm test pytest
```

For targeted runs without rebuilding the image:
```bash
docker compose run --rm test pytest tests/providers/test_kia.py -v
docker compose run --rm test pytest -k "oauth" -v
```

For local iteration without Docker:
```bash
pip install -e ".[test]" && pytest   # after running install-local.sh
```

## Fixtures — `tests/conftest.py`

| Fixture | Scope | Purpose |
|---|---|---|
| `client` | function | Async `TestClient` against the FastAPI app |
| `token_headers` | function | Pre-authed bearer token headers |
| `mock_provider` | function | `MagicMock` of `VehicleProvider` |

Import shared helpers from `tests/helpers/`:
```python
from tests.helpers.auth import make_token_headers
from tests.helpers.provider import make_mock_provider
```

## Async Tests

Use `pytest-asyncio` with `asyncio_mode = "auto"` (set in `pyproject.toml`).
Mark modules with `pytestmark = pytest.mark.asyncio` or rely on auto-mode:

```python
async def test_something():
    result = await some_coroutine()
    assert result == expected
```

Do **not** use `asyncio.run()` inside tests.

## Provider `__new__` Fixture Pattern

When using `__new__` to bypass `__init__` (e.g., to isolate one method without
running real auth), every attribute set in `__init__` must be manually added:

```python
@pytest.fixture
def auth_mgr():
    mgr = KiaAuthManager.__new__(KiaAuthManager)
    mgr._encryption_key = None          # ← required, always missing from __new__
    mgr.username = "user@example.com"
    mgr.password = "pw"
    mgr.region = "US"
    return mgr
```

The `_encryption_key = None` line is mandatory even if the test does not use
encryption — other methods check the attribute's presence with `hasattr`.

## Crypto Tests

The `encrypt` module uses Fernet with a key loaded from `ENCRYPTION_KEY` in the
environment. In tests, provide a valid Fernet key via the `encryption_key` fixture:

```python
from cryptography.fernet import Fernet

@pytest.fixture
def encryption_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("ENCRYPTION_KEY", key)
    return key
```

Tests in `tests/core/test_encrypt.py` depend on this fixture; do not remove it.

## What Belongs Where

```
tests/
  core/           # Config, crypto, error handling, OAuth, registry
  providers/      # Per-provider unit tests + cross-provider contract tests
  extensions/     # Channel adapter tests
  helpers/        # Shared fixtures/utilities — not tests themselves
```

## Mocking External HTTP

Use `respx` (already in test deps) for mocking `httpx` / `aiohttp` calls:

```python
import respx
import httpx

@respx.mock
async def test_api_call():
    respx.get("https://api.example.com/vehicles").mock(
        return_value=httpx.Response(200, json={"vehicles": []})
    )
    ...
```

For `aiohttp`, use `aioresponses` which is also in the test deps.
