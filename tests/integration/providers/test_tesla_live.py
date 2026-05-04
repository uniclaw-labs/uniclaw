"""Integration tests: live Tesla Fleet API.

Requires:
    TESLA_ACCESS_TOKEN   — valid Fleet API access token
    TESLA_REFRESH_TOKEN  — refresh token (for token rotation test)
    TESLA_CLIENT_ID      — Fleet API OAuth2 client ID
    TESLA_CLIENT_SECRET  — Fleet API OAuth2 client secret

Optional:
    TESLA_ENERGY_SITE_ID — e.g. 2252484191732320  (enables Powerwall tests)
    ALLOW_WRITE=1        — enables wake_up / charge commands

Run:
    pytest tests/integration/providers/test_tesla_live.py -m integration -v
"""

import os

import pytest

from tests.integration.conftest import require_env

pytestmark = pytest.mark.integration

ENERGY_PREFIX = "energy_"


# ── Session-scoped provider ───────────────────────────────────────────


@pytest.fixture(scope="session")
def tesla_provider():
    creds = require_env(
        "TESLA_ACCESS_TOKEN",
        "TESLA_REFRESH_TOKEN",
        "TESLA_CLIENT_ID",
        "TESLA_CLIENT_SECRET",
    )
    from providers.tesla.adapter import TeslaProvider

    return TeslaProvider(
        access_token=creds["TESLA_ACCESS_TOKEN"],
        refresh_token=creds["TESLA_REFRESH_TOKEN"],
        client_id=creds["TESLA_CLIENT_ID"],
        client_secret=creds["TESLA_CLIENT_SECRET"],
        fleet_region=os.environ.get("TESLA_FLEET_REGION", "na"),
    )


@pytest.fixture(scope="session")
async def authenticated_tesla(tesla_provider):
    result = await tesla_provider.authenticate()
    assert result is True, "Tesla Fleet API authentication failed — check credentials"
    return tesla_provider


# ── Read-only tests ───────────────────────────────────────────────────


async def test_tesla_authenticate(authenticated_tesla):
    assert authenticated_tesla.authenticated is True


async def test_tesla_get_vehicles(authenticated_tesla):
    from uniclaw.provider import VehicleInfo

    vehicles = await authenticated_tesla.get_vehicles()
    assert isinstance(vehicles, list)
    for v in vehicles:
        assert isinstance(v, VehicleInfo)
        assert v.provider_type == "tesla"


async def test_tesla_energy_site_status(authenticated_tesla):
    """Live: get_vehicle_status() for a Powerwall site returns generation_kw etc."""
    energy_site_id = os.environ.get("TESLA_ENERGY_SITE_ID")
    if not energy_site_id:
        pytest.skip("TESLA_ENERGY_SITE_ID not set")

    from tests.providers.conftest import assert_normalized_status

    vehicle_id = f"{ENERGY_PREFIX}{energy_site_id}"
    status = await authenticated_tesla.get_vehicle_status(vehicle_id)
    assert_normalized_status(status)
    assert "generation_kw" in status or "battery_percent" in status


async def test_tesla_token_refresh_cycle(tesla_provider):
    """Live: _try_refresh_token() obtains a new access token and writes cache."""
    import json
    import os
    import tempfile

    require_env("TESLA_CLIENT_ID", "TESLA_CLIENT_SECRET", "TESLA_REFRESH_TOKEN")

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        cache_path = f.name

    try:
        tesla_provider._token_cache_path = cache_path
        result = await tesla_provider._try_refresh_token()
        assert result is True, "Token refresh failed — check TESLA_REFRESH_TOKEN"
        assert tesla_provider._access_token  # must be a non-empty string

        with open(cache_path) as fh:
            data = json.loads(fh.read())
        assert "access_token" in data
        assert "refresh_token" in data
    finally:
        os.unlink(cache_path)
