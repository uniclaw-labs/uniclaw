"""Tests for the Demo provider adapter.

Source: providers/demo/adapter.py
"""

import pytest

from providers import DemoProvider
from uniclaw.provider import VehicleInfo

pytestmark = pytest.mark.asyncio


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestDemoAdapterLifecycle:
    """authenticate, close, auth_status."""

    @pytest.fixture
    def demo(self):
        return DemoProvider()

    async def test_always_authenticated(self, demo):
        assert demo.authenticated is True
        assert demo.otp_pending is False
        assert demo.provider_type == "demo"

    async def test_authenticate(self, demo):
        assert await demo.authenticate() is True

    async def test_auth_status(self, demo):
        status = demo.get_auth_status()
        assert status["authenticated"] is True
        assert status["otp_pending"] is False


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestDemoAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    @pytest.fixture
    def demo(self):
        return DemoProvider()

    async def test_get_vehicles(self, demo):
        vehicles = await demo.get_vehicles()
        assert len(vehicles) == 2
        assert vehicles[0].id == "demo-ev-001"
        assert vehicles[1].id == "demo-sedan-002"
        assert all(v.provider_type == "demo" for v in vehicles)


# ── Adapter: Commands ───────────────────────────────────────────


class TestDemoAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge."""

    @pytest.fixture
    def demo(self):
        return DemoProvider()

    async def test_commands_succeed(self, demo):
        await demo.lock("demo-ev-001")
        await demo.unlock("demo-ev-001")
        await demo.start_climate("demo-ev-001", temp=72)
        await demo.stop_climate("demo-ev-001")
        await demo.start_charge("demo-ev-001")
        await demo.stop_charge("demo-ev-001")
        await demo.set_charge_limits("demo-ev-001", ac=80, dc=90)
        await demo.refresh_vehicle_data("demo-ev-001")

    async def test_action_status(self, demo):
        assert await demo.check_action_status("demo-ev-001") is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestDemoAdapterStatusParsing:
    """get_vehicle_status() correctness."""

    @pytest.fixture
    def demo(self):
        return DemoProvider()

    async def test_get_vehicle_status(self, demo):
        status = await demo.get_vehicle_status("demo-ev-001")
        assert status["battery_percent"] == 75
        assert status["doors_locked"] is True
        assert "last_synced" in status

    async def test_get_vehicle_status_unknown_id(self, demo):
        """Covers fallback to demo-ev-001 for unknown vehicle ID."""
        status = await demo.get_vehicle_status("unknown-id")
        assert status["battery_percent"] == 75
        assert "last_synced" in status

    async def test_get_vehicle_status_sedan(self, demo):
        """Covers demo-sedan-002 path."""
        status = await demo.get_vehicle_status("demo-sedan-002")
        assert status["battery_percent"] is None
        assert status["fuel_range_miles"] == 320.0


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestDemoAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    @pytest.fixture
    def demo(self):
        return DemoProvider()

    def test_otp_destination(self, demo):
        """Cover line 111: otp_destination property."""
        assert demo.otp_destination is None

    def test_login_error(self, demo):
        """Cover line 115: login_error property."""
        assert demo.login_error is None

    def test_submit_otp(self, demo):
        """Cover line 123: submit_otp no-op."""
        demo.submit_otp("123456")

    async def test_refresh_session(self, demo):
        """Cover line 126: refresh_session returns True."""
        result = await demo.refresh_session()
        assert result is True

    def test_invalidate(self, demo):
        """Cover line 129: invalidate no-op."""
        demo.invalidate()
        assert demo.authenticated is True

    async def test_start_keepalive(self, demo):
        """Cover line 197: start_keepalive no-op."""
        await demo.start_keepalive()

    async def test_close(self, demo):
        """Cover line 200: close no-op."""
        await demo.close()
