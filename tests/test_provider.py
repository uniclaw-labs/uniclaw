"""Tests for provider abstractions: KiaProvider, DemoProvider, VehicleRegistry."""

import pytest

from providers import DemoProvider
from uniclaw.provider import VehicleInfo
from uniclaw.registry import (
    ProviderNotFoundError,
    VehicleNotFoundError,
    VehicleRegistry,
)

pytestmark = pytest.mark.asyncio


# ── DemoProvider ───────────────────────────────────────────────────


class TestDemoProvider:
    @pytest.fixture
    def demo(self):
        return DemoProvider()

    async def test_always_authenticated(self, demo):
        assert demo.authenticated is True
        assert demo.otp_pending is False
        assert demo.provider_type == "demo"

    async def test_authenticate(self, demo):
        assert await demo.authenticate() is True

    async def test_get_vehicles(self, demo):
        vehicles = await demo.get_vehicles()
        assert len(vehicles) == 2
        assert vehicles[0].id == "demo-ev-001"
        assert vehicles[1].id == "demo-sedan-002"
        assert all(v.provider_type == "demo" for v in vehicles)

    async def test_get_vehicle_status(self, demo):
        status = await demo.get_vehicle_status("demo-ev-001")
        assert status["battery_percent"] == 75
        assert status["doors_locked"] is True
        assert "last_synced" in status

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

    async def test_auth_status(self, demo):
        status = demo.get_auth_status()
        assert status["authenticated"] is True
        assert status["otp_pending"] is False


# ── KiaProvider (via mock) ─────────────────────────────────────────


class TestKiaProvider:
    async def test_provider_type(self, mock_kia_provider):
        assert mock_kia_provider.provider_type == "kia"

    async def test_authenticated(self, mock_kia_provider):
        assert mock_kia_provider.authenticated is True

    async def test_get_vehicles(self, mock_kia_provider):
        vehicles = await mock_kia_provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "TEST123"
        assert vehicles[0].provider_type == "kia"

    async def test_get_vehicle_status(self, mock_kia_provider, mock_kia_client):
        status = await mock_kia_provider.get_vehicle_status("TEST123")
        assert status["battery_percent"] == 78
        assert status["doors_locked"] is True
        assert status["ev_range_miles"] == 215.5
        mock_kia_client.get_cached_vehicle_status.assert_called_once_with("TEST123")

    async def test_lock(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.lock("TEST123")
        mock_kia_client.lock.assert_called_once_with("TEST123")

    async def test_unlock(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.unlock("TEST123")
        mock_kia_client.unlock.assert_called_once_with("TEST123")

    async def test_start_climate(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.start_climate("TEST123", temp=68, defrost=True)
        mock_kia_client.start_climate.assert_called_once()

    async def test_stop_climate(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.stop_climate("TEST123")
        mock_kia_client.stop_climate.assert_called_once_with("TEST123")

    async def test_start_charge(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.start_charge("TEST123")
        mock_kia_client.start_charge.assert_called_once_with("TEST123")

    async def test_stop_charge(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.stop_charge("TEST123")
        mock_kia_client.stop_charge.assert_called_once_with("TEST123")

    async def test_set_charge_limits(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.set_charge_limits("TEST123", ac=80, dc=90)
        mock_kia_client.set_charge_limits.assert_called_once_with(
            vehicle_id="TEST123", ac_limit=80, dc_limit=90
        )

    async def test_check_action_status(self, mock_kia_provider, mock_kia_client):
        result = await mock_kia_provider.check_action_status("TEST123")
        assert result is True


# ── VehicleRegistry ────────────────────────────────────────────────


class TestVehicleRegistry:
    @pytest.fixture
    def registry_with_demo(self):
        reg = VehicleRegistry()
        demo = DemoProvider()
        reg.register_provider("demo", demo)
        # Manually populate vehicle map (normally done by discover_vehicles)
        reg._vehicles["demo-ev-001"] = "demo"
        reg._vehicles["demo-sedan-002"] = "demo"
        reg._vehicle_info["demo-ev-001"] = VehicleInfo(
            id="demo-ev-001", name="Demo EV", model="Model X",
            year="2025", provider_type="demo",
        )
        reg._vehicle_info["demo-sedan-002"] = VehicleInfo(
            id="demo-sedan-002", name="Demo Sedan", model="Accord",
            year="2024", provider_type="demo",
        )
        return reg

    def test_get_provider(self, registry_with_demo):
        provider = registry_with_demo.get_provider("demo")
        assert provider.provider_type == "demo"

    def test_get_provider_not_found(self, registry_with_demo):
        with pytest.raises(ProviderNotFoundError):
            registry_with_demo.get_provider("tesla")

    def test_get_provider_for_vehicle(self, registry_with_demo):
        provider = registry_with_demo.get_provider_for_vehicle("demo-ev-001")
        assert provider.provider_type == "demo"

    def test_vehicle_not_found(self, registry_with_demo):
        with pytest.raises(VehicleNotFoundError):
            registry_with_demo.get_provider_for_vehicle("nonexistent")

    def test_list_vehicles(self, registry_with_demo):
        vehicles = registry_with_demo.list_vehicles()
        assert len(vehicles) == 2
        ids = {v.id for v in vehicles}
        assert "demo-ev-001" in ids
        assert "demo-sedan-002" in ids

    def test_list_providers(self, registry_with_demo):
        providers = registry_with_demo.list_providers()
        assert len(providers) == 1
        assert providers[0]["id"] == "demo"
        assert providers[0]["type"] == "demo"
        assert providers[0]["authenticated"] is True
        assert providers[0]["vehicle_count"] == 2

    async def test_discover_vehicles(self):
        reg = VehicleRegistry()
        demo = DemoProvider()
        reg.register_provider("demo", demo)
        await reg.discover_vehicles("demo")
        vehicles = reg.list_vehicles()
        assert len(vehicles) == 2

    async def test_multi_provider(self, mock_kia_provider):
        reg = VehicleRegistry()
        reg.register_provider("kia", mock_kia_provider)
        reg.register_provider("demo", DemoProvider())
        # Discover both
        await reg.discover_vehicles("kia")
        await reg.discover_vehicles("demo")
        vehicles = reg.list_vehicles()
        assert len(vehicles) == 3  # 1 kia + 2 demo
        providers = reg.list_providers()
        assert len(providers) == 2

    async def test_close_all(self, registry_with_demo):
        await registry_with_demo.close_all()  # Should not raise
