"""Functional test fixtures.

Functional tests exercise the full FastAPI request path:
  HTTP request → middleware → route → registry → provider adapter → response

The FastAPI app is real. Provider HTTP clients are replaced with AsyncMocks
so no real OEM API calls are made. This catches bugs that unit tests miss
(e.g. Starlette middleware wrapping exceptions, registry routing, OAuth2
bearer enforcement, response serialisation).

Usage:
    Build a functional_app_client by registering a fake provider:

        @pytest.fixture
        def client(functional_app_client):
            provider = make_fake_provider("tesla_fleet", vehicles=[...])
            return functional_app_client(providers={"tesla_fleet": provider})

    Then in the test:
        resp = await client.get("/vehicles/energy_123/status", headers=AUTH_HEADER)
        assert resp.status_code == 200
"""

import asyncio
import os
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

# ── Auth header (mirrors tests/conftest.py) ──────────────────────────

os.environ.setdefault("OAUTH_JWT_SECRET", "test-jwt-secret-32-chars-minimum!")
os.environ.setdefault("OAUTH_ZEROCLAW_CLIENT_ID", "zeroclaw-test")
os.environ.setdefault("OAUTH_ZEROCLAW_CLIENT_SECRET", "zeroclaw-test-secret")
os.environ.setdefault("OAUTH_ALEXA_CLIENT_ID", "alexa-test")
os.environ.setdefault("OAUTH_ALEXA_CLIENT_SECRET", "alexa-test-secret")
os.environ.setdefault("OAUTH_GOOGLE_HOME_CLIENT_ID", "google-home-test")
os.environ.setdefault("OAUTH_GOOGLE_HOME_CLIENT_SECRET", "google-home-test-secret")
os.environ.setdefault("OAUTH_COMMAND_ROUTER_CLIENT_ID", "command-router-test")
os.environ.setdefault("OAUTH_COMMAND_ROUTER_CLIENT_SECRET", "command-router-test-secret")
os.environ.setdefault("OAUTH_DESKTOP_CLIENT_ID", "desktop-test")
os.environ.setdefault("OAUTH_DESKTOP_CLIENT_SECRET", "desktop-test-secret")


def _make_read_token() -> str:
    from uniclaw.oauth import create_access_token

    return create_access_token(
        client_id="desktop-test",
        scopes=["vehicles:read", "providers:read"],
        jwt_secret=os.environ["OAUTH_JWT_SECRET"],
        expires_in=10 * 365 * 24 * 3600,
    )


AUTH_HEADER = {"Authorization": f"Bearer {_make_read_token()}"}


# Write-scoped JWT signed with the test secret — valid for 10 years in tests.
def _make_write_token() -> str:
    import time

    import jwt as _jwt

    from uniclaw.oauth import JWT_AUDIENCE, JWT_ISSUER

    payload = {
        "sub": "zeroclaw-test",
        "scopes": ["vehicles:read", "vehicles:write"],
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": int(time.time()),
        "exp": int(time.time()) + 10 * 365 * 24 * 3600,
    }
    return _jwt.encode(payload, os.environ["OAUTH_JWT_SECRET"], algorithm="HS256")


WRITE_AUTH_HEADER = {"Authorization": f"Bearer {_make_write_token()}"}


# ── Fake provider builder ─────────────────────────────────────────────


def make_fake_provider(
    provider_type: str,
    vehicles: list[dict] | None = None,
    status: dict | None = None,
) -> MagicMock:
    """Return a mock VehicleProvider wired up with sensible defaults.

    Every method is an AsyncMock so callers can override specific methods to
    simulate error conditions (e.g. OAuthExpired on first call) without
    touching the rest of the interface.

    Args:
        provider_type: Provider type string returned by provider.provider_type
        vehicles: List of VehicleInfo-like dicts (id, name, model, year)
        status: Normalized status dict returned by get_vehicle_status
    """
    from uniclaw.provider import VehicleInfo

    _vehicles = vehicles or []
    _status = status or _default_status()

    vehicle_infos = [
        VehicleInfo(
            id=v["id"],
            name=v.get("name", "Test Vehicle"),
            model=v.get("model", "EV"),
            year=v.get("year", "2024"),
            provider_type=provider_type,
        )
        for v in _vehicles
    ]

    p = MagicMock()
    p.provider_type = provider_type
    p.authenticated = True
    p.otp_pending = False
    p.otp_destination = None
    p.login_error = None

    p.authenticate = AsyncMock(return_value=True)
    p.start_keepalive = AsyncMock(return_value=None)
    p.get_vehicles = AsyncMock(return_value=vehicle_infos)
    p.get_vehicle_status = AsyncMock(return_value=_status)
    p.refresh_vehicle_data = AsyncMock(return_value=None)
    p.lock = AsyncMock(return_value=None)
    p.unlock = AsyncMock(return_value=None)
    p.start_climate = AsyncMock(return_value=None)
    p.stop_climate = AsyncMock(return_value=None)
    p.start_charge = AsyncMock(return_value=None)
    p.stop_charge = AsyncMock(return_value=None)
    p.set_charge_limits = AsyncMock(return_value=None)
    p.check_action_status = AsyncMock(return_value=True)
    p.refresh_session = AsyncMock(return_value=True)
    p.get_auth_status = MagicMock(
        return_value={
            "authenticated": True,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": None,
        }
    )
    p.close = AsyncMock()
    return p


def _default_status() -> dict:
    return {
        "battery_percent": 82,
        "is_charging": False,
        "is_plugged_in": True,
        "battery_preconditioning": False,
        "charge_remaining_minutes": None,
        "charge_limits": {"ac": 80, "dc": 100},
        "ev_range_miles": 220.0,
        "fuel_range_miles": None,
        "total_range_miles": 220.0,
        "doors_locked": True,
        "doors": {
            "front_left": 0,
            "front_right": 0,
            "back_left": 0,
            "back_right": 0,
            "trunk": 0,
            "hood": 0,
        },
        "engine_on": False,
        "climate_on": False,
        "climate_temp": "72",
        "defrost_on": False,
        "location": {"lat": 37.4988, "lon": -122.2536},
        "odometer": 15000,
        "battery_12v_percent": 95,
        "tire_pressure_warning": False,
        "low_fuel_light": False,
        "last_synced": "2026-05-02T15:00:00Z",
    }


# ── Registry builder ──────────────────────────────────────────────────


def make_registry(providers: dict[str, Any], vehicle_map: dict[str, str]) -> Any:
    """Build a VehicleRegistry from a {provider_id: provider} dict.

    vehicle_map is {vehicle_id: provider_id}.
    """
    from uniclaw.provider import VehicleInfo
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    for provider_id, provider in providers.items():
        reg.register_provider(provider_id, provider)

    for vehicle_id, provider_id in vehicle_map.items():
        reg._vehicles[vehicle_id] = provider_id
        reg._vehicle_info[vehicle_id] = VehicleInfo(
            id=vehicle_id,
            name=f"Test {provider_id.upper()} vehicle",
            model="EV",
            year="2024",
            provider_type=provider_id,
        )
    return reg


# ── App client factory ────────────────────────────────────────────────


@pytest.fixture
def functional_app_client():
    """Factory fixture that returns an async HTTP client pointed at the real app.

    Usage::

        async def test_something(functional_app_client):
            provider = make_fake_provider("tesla_fleet", vehicles=[{"id": "energy_123"}])
            provider_map = {"tesla_fleet": provider}
            vehicle_map = {"energy_123": "tesla_fleet"}

            async with functional_app_client(provider_map, vehicle_map) as client:
                resp = await client.get("/vehicles/energy_123/status", headers=AUTH_HEADER)
                assert resp.status_code == 200
    """
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _make_client(
        providers: dict[str, Any],
        vehicle_map: dict[str, str],
    ):
        import uniclaw.main as main_mod
        from uniclaw.channel_oauth import build_channel_oauth_registry
        from uniclaw.main import app
        from uniclaw.oauth import build_client_registry
        from uniclaw.revocation import RevocationStore as _RevocationStore

        # Disable rate limiter
        try:
            from uniclaw.deps import limiter

            limiter.enabled = False
        except (ImportError, AttributeError):
            pass

        registry = make_registry(providers, vehicle_map)
        main_mod.registry = registry
        main_mod._oauth_client_registry = build_client_registry(main_mod.settings)
        main_mod._channel_oauth_registry = build_channel_oauth_registry(main_mod.settings)

        app.state.settings = main_mod.settings
        app.state.registry = registry
        app.state.oauth_client_registry = main_mod._oauth_client_registry
        app.state.revocation_store = _RevocationStore()
        app.state.oauth_states = {}
        app.state.oauth_states_lock = asyncio.Lock()
        app.state.channel_oauth_registry = main_mod._channel_oauth_registry
        app.state.channel_oauth_states = {}
        app.state.channel_oauth_states_lock = asyncio.Lock()
        app.state.tesla_fleet_oauth_states = {}
        app.state.tesla_fleet_oauth_states_lock = asyncio.Lock()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client

        try:
            from uniclaw.deps import limiter

            limiter.enabled = True
        except (ImportError, AttributeError):
            pass

    return _make_client
