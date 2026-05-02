"""Integration test fixtures.

Integration tests make REAL API calls to live OEM services.
They are always skipped in CI (addopts = "-m 'not integration'" in pyproject.toml).

To run:
    pytest tests/integration/ -m integration -v

    # Or a specific provider:
    pytest tests/integration/providers/test_kia_live.py -m integration -v

Required env vars are checked per test file. Missing vars cause a pytest.skip,
not a failure, so running the full integration suite without credentials is safe.

Scoping rules:
    - session-scoped fixtures: live API clients that do a single auth per run
    - Each test is independently skippable via env var checks
    - Tests must be idempotent: they should READ data, not change vehicle state.
      Exception: a dedicated 'write' test class, marked @pytest.mark.destructive,
      which requires an additional ALLOW_WRITE=1 env var.
"""

import os

import pytest


def require_env(*var_names: str) -> dict[str, str]:
    """Return env vars as a dict, or skip the test if any are missing.

    Usage::

        @pytest.fixture(scope="session")
        def kia_creds():
            return require_env("KIA_USERNAME", "KIA_PASSWORD", "KIA_VEHICLE_ID")
    """
    missing = [v for v in var_names if not os.environ.get(v)]
    if missing:
        pytest.skip(f"Integration test requires env vars: {', '.join(missing)}")
    return {v: os.environ[v] for v in var_names}


def require_write_permission() -> None:
    """Skip unless the caller has explicitly opted into destructive tests."""
    if not os.environ.get("ALLOW_WRITE"):
        pytest.skip("Write/destructive tests require ALLOW_WRITE=1 env var")
