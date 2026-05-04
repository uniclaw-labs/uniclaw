"""Functional tests: GET /vehicles/{id}/status across provider types.

Tests the full HTTP path for status retrieval — route, registry lookup,
provider dispatch, response serialisation — with different provider types
registered. Add a new parametrize entry when a new provider is added.
"""

import pytest

from tests.functional.conftest import AUTH_HEADER, make_fake_provider

pytestmark = pytest.mark.functional

# ── Provider fixtures ─────────────────────────────────────────────────

_STATUS_TEMPLATE = {
    "battery_percent": 75,
    "is_charging": True,
    "is_plugged_in": True,
    "battery_preconditioning": False,
    "charge_remaining_minutes": 45,
    "charge_limits": {"ac": 80, "dc": 100},
    "ev_range_miles": 180.0,
    "fuel_range_miles": None,
    "total_range_miles": 180.0,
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
    "climate_temp": "70",
    "defrost_on": False,
    "location": {"lat": 37.5, "lon": -122.0},
    "odometer": 5000,
    "battery_12v_percent": 92,
    "tire_pressure_warning": False,
    "low_fuel_light": False,
    "last_synced": "2026-05-02T12:00:00Z",
}

# (provider_id, vehicle_id) pairs — add entries as new providers are validated
_PROVIDER_VEHICLES = [
    ("tesla_fleet", "energy_2252484191732320"),
    ("kia", "018173"),
    ("bmw", "bmw_vin_001"),
    ("ford", "ford_vin_001"),
    ("demo", "demo-1"),
]


@pytest.mark.parametrize("provider_id,vehicle_id", _PROVIDER_VEHICLES)
async def test_status_returns_200_for_provider(functional_app_client, provider_id, vehicle_id):
    """GET /vehicles/{id}/status returns 200 for every supported provider type."""
    provider = make_fake_provider(
        provider_id,
        vehicles=[{"id": vehicle_id}],
        status=_STATUS_TEMPLATE,
    )

    async with functional_app_client({provider_id: provider}, {vehicle_id: provider_id}) as client:
        resp = await client.get(f"/vehicles/{vehicle_id}/status", headers=AUTH_HEADER)

    assert resp.status_code == 200, (
        f"Expected 200 for {provider_id}, got {resp.status_code}: {resp.text}"
    )
    data = resp.json()
    assert data["battery_percent"] == 75
    assert data["is_charging"] is True
    provider.get_vehicle_status.assert_awaited_once_with(vehicle_id)


@pytest.mark.parametrize("provider_id,vehicle_id", _PROVIDER_VEHICLES)
async def test_status_response_is_json(functional_app_client, provider_id, vehicle_id):
    """Status response must be application/json for all providers."""
    provider = make_fake_provider(provider_id, vehicles=[{"id": vehicle_id}])

    async with functional_app_client({provider_id: provider}, {vehicle_id: provider_id}) as client:
        resp = await client.get(f"/vehicles/{vehicle_id}/status", headers=AUTH_HEADER)

    assert "application/json" in resp.headers.get("content-type", "")


async def test_multi_provider_registry_routes_correctly(functional_app_client):
    """When two providers are registered, status routes to the correct one."""
    kia_status = {**_STATUS_TEMPLATE, "battery_percent": 60}
    tesla_status = {**_STATUS_TEMPLATE, "battery_percent": 90}

    kia_provider = make_fake_provider("kia", vehicles=[{"id": "kia_vin"}], status=kia_status)
    tesla_provider = make_fake_provider(
        "tesla_fleet", vehicles=[{"id": "energy_999"}], status=tesla_status
    )

    providers = {"kia": kia_provider, "tesla_fleet": tesla_provider}
    vehicles = {"kia_vin": "kia", "energy_999": "tesla_fleet"}

    async with functional_app_client(providers, vehicles) as client:
        kia_resp = await client.get("/vehicles/kia_vin/status", headers=AUTH_HEADER)
        tesla_resp = await client.get("/vehicles/energy_999/status", headers=AUTH_HEADER)

    assert kia_resp.json()["battery_percent"] == 60
    assert tesla_resp.json()["battery_percent"] == 90
    kia_provider.get_vehicle_status.assert_awaited_once_with("kia_vin")
    tesla_provider.get_vehicle_status.assert_awaited_once_with("energy_999")
