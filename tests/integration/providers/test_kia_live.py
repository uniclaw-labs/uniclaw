"""Integration tests: live Kia Connect API.

Requires:
    KIA_USERNAME    — Kia Connect account email
    KIA_PASSWORD    — Kia Connect account password
    KIA_VEHICLE_ID  — 6-character vehicle identifier (e.g. 018173)

Optional:
    ALLOW_WRITE=1   — enables command tests (lock, unlock, climate)

Run:
    pytest tests/integration/providers/test_kia_live.py -m integration -v
"""

import os

import pytest

from tests.integration.conftest import require_env, require_write_permission

pytestmark = pytest.mark.integration


# ── Session-scoped provider (one auth per test run) ───────────────────


@pytest.fixture(scope="session")
def kia_provider():
    creds = require_env("KIA_USERNAME", "KIA_PASSWORD", "KIA_VEHICLE_ID")
    from providers.kia.adapter import KiaProvider

    provider = KiaProvider(
        username=creds["KIA_USERNAME"],
        password=creds["KIA_PASSWORD"],
        vehicle_id=creds["KIA_VEHICLE_ID"],
    )
    return provider


@pytest.fixture(scope="session")
async def authenticated_kia(kia_provider):
    result = await kia_provider.authenticate()
    assert result is True, "Kia authentication failed — check credentials"
    return kia_provider


# ── Read-only tests ───────────────────────────────────────────────────


async def test_kia_authenticate(authenticated_kia):
    """Live: authenticate() returns True and provider.authenticated is True."""
    assert authenticated_kia.authenticated is True


async def test_kia_get_vehicles(authenticated_kia):
    """Live: get_vehicles() returns at least one VehicleInfo."""
    from uniclaw.provider import VehicleInfo

    vehicles = await authenticated_kia.get_vehicles()
    assert isinstance(vehicles, list)
    assert len(vehicles) >= 1
    for v in vehicles:
        assert isinstance(v, VehicleInfo)
        assert v.provider_type == "kia"


async def test_kia_get_vehicle_status(authenticated_kia):
    """Live: get_vehicle_status() returns a normalized dict with required keys."""
    from tests.providers.conftest import assert_normalized_status

    vehicle_id = os.environ["KIA_VEHICLE_ID"]
    status = await authenticated_kia.get_vehicle_status(vehicle_id)
    assert_normalized_status(status)


async def test_kia_refresh_session(authenticated_kia):
    """Live: refresh_session() succeeds after initial auth."""
    result = await authenticated_kia.refresh_session()
    assert result is True


# ── Write tests (require ALLOW_WRITE=1) ───────────────────────────────


class TestKiaWriteCommands:
    """Destructive tests: change vehicle state. Require ALLOW_WRITE=1."""

    @pytest.fixture(autouse=True)
    def _require_write(self):
        require_write_permission()

    async def test_lock(self, authenticated_kia):
        vehicle_id = os.environ["KIA_VEHICLE_ID"]
        await authenticated_kia.lock(vehicle_id)

    async def test_unlock(self, authenticated_kia):
        vehicle_id = os.environ["KIA_VEHICLE_ID"]
        await authenticated_kia.unlock(vehicle_id)
