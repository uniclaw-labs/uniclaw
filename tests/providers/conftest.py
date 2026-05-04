"""Shared fixtures and helpers for provider tests.

Provides constants, assertion helpers, module-mocking utilities,
and adapter factory functions used across all provider test files.
"""

import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── Expected normalized status keys ─────────────────────────────────

EXPECTED_STATUS_KEYS = {
    "battery_percent",
    "is_charging",
    "is_plugged_in",
    "battery_preconditioning",
    "charge_remaining_minutes",
    "charge_limits",
    "ev_range_miles",
    "fuel_range_miles",
    "total_range_miles",
    "doors_locked",
    "doors",
    "engine_on",
    "climate_on",
    "climate_temp",
    "defrost_on",
    "location",
    "odometer",
    "battery_12v_percent",
    "tire_pressure_warning",
    "low_fuel_light",
    "last_synced",
}

EXPECTED_DOOR_KEYS = {
    "front_left",
    "front_right",
    "back_left",
    "back_right",
    "trunk",
    "hood",
}


# ── Assertion helpers ───────────────────────────────────────────────


def assert_normalized_status(status: dict) -> None:
    """Verify all expected keys are present in a normalized status dict."""
    assert isinstance(status, dict)
    assert set(status.keys()) >= EXPECTED_STATUS_KEYS, (
        f"Missing keys: {EXPECTED_STATUS_KEYS - set(status.keys())}"
    )
    assert isinstance(status["doors"], dict)
    assert set(status["doors"].keys()) >= EXPECTED_DOOR_KEYS, (
        f"Missing door keys: {EXPECTED_DOOR_KEYS - set(status['doors'].keys())}"
    )
    assert isinstance(status["location"], dict)
    assert "lat" in status["location"]
    assert "lon" in status["location"]
    assert isinstance(status["charge_limits"], dict)
    assert "ac" in status["charge_limits"]
    assert "dc" in status["charge_limits"]


# ── sys.modules mocking utilities ───────────────────────────────────


def install_mock_module(name: str) -> None:
    """Insert a MagicMock into sys.modules for *name* and all parent packages.

    Always force-replaces to avoid conflicts between fixtures.
    """
    parts = name.split(".")
    for i in range(1, len(parts) + 1):
        mod_name = ".".join(parts[:i])
        sys.modules[mod_name] = MagicMock()


def cleanup_modules(*prefixes: str) -> None:
    """Remove all sys.modules entries that start with any of *prefixes*."""
    to_remove = [k for k in sys.modules if any(k == p or k.startswith(p + ".") for p in prefixes)]
    for k in to_remove:
        sys.modules.pop(k, None)


# ── Adapter factory helpers ─────────────────────────────────────────


def make_custom_adapter(cls, **extra):
    """Create a custom-client adapter instance bypassing __init__.

    Sets default attributes (_authenticated, _login_error, _client)
    and any additional attributes from **extra.
    """
    obj = cls.__new__(cls)
    obj._authenticated = True
    obj._login_error = None
    obj._client = AsyncMock()
    for k, v in extra.items():
        setattr(obj, k, v)
    return obj


# ── Fixtures ────────────────────────────────────────────────────────


@pytest.fixture
def mock_ssl():
    """Patch SSL context creation for custom clients."""
    with patch("ssl.create_default_context", return_value=MagicMock()):
        yield
