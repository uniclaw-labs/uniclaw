"""Tests for VehicleRegistry — core functionality and edge cases."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from providers import DemoProvider
from uniclaw.provider import VehicleInfo, VehicleProvider
from uniclaw.registry import (
    ProviderNotFoundError,
    VehicleNotFoundError,
    VehicleRegistry,
)

pytestmark = pytest.mark.asyncio


# =========================================================================
# Helpers
# =========================================================================


def _make_mock_provider(
    *,
    provider_type: str = "mock",
    authenticated: bool = True,
    otp_pending: bool = False,
    otp_destination: str | None = None,
    login_error: str | None = None,
) -> MagicMock:
    """Build a MagicMock that satisfies the VehicleProvider interface."""
    p = MagicMock(spec=VehicleProvider)
    p.provider_type = provider_type
    p.authenticated = authenticated
    p.otp_pending = otp_pending
    p.otp_destination = otp_destination
    p.login_error = login_error
    p.authenticate = AsyncMock(return_value=authenticated)
    p.start_keepalive = AsyncMock()
    p.get_vehicles = AsyncMock(
        return_value=[
            VehicleInfo(
                id="mock-v1", name="Mock Car", model="M1", year="2025", provider_type=provider_type
            ),
        ]
    )
    p.close = AsyncMock()
    return p


# =========================================================================
# TestVehicleRegistry (from test_provider.py)
# =========================================================================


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
            id="demo-ev-001",
            name="Demo EV",
            model="Model X",
            year="2025",
            provider_type="demo",
        )
        reg._vehicle_info["demo-sedan-002"] = VehicleInfo(
            id="demo-sedan-002",
            name="Demo Sedan",
            model="Accord",
            year="2024",
            provider_type="demo",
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

    def test_remove_vehicle(self, registry_with_demo):
        registry_with_demo.remove_vehicle("demo-ev-001")
        assert len(registry_with_demo.list_vehicles()) == 1
        remaining = registry_with_demo.list_vehicles()[0]
        assert remaining.id == "demo-sedan-002"
        # Provider vehicle count should decrease
        providers = registry_with_demo.list_providers()
        assert providers[0]["vehicle_count"] == 1

    def test_remove_vehicle_not_found(self, registry_with_demo):
        with pytest.raises(VehicleNotFoundError):
            registry_with_demo.remove_vehicle("nonexistent")

    def test_remove_vehicle_double_remove(self, registry_with_demo):
        registry_with_demo.remove_vehicle("demo-ev-001")
        with pytest.raises(VehicleNotFoundError):
            registry_with_demo.remove_vehicle("demo-ev-001")

    async def test_close_all(self, registry_with_demo):
        await registry_with_demo.close_all()  # Should not raise


# =========================================================================
# Registry edge cases (from test_remaining_gaps.py)
# =========================================================================


class TestRegistryDiscoverEdgeCases:
    """discover_vehicles() when provider not authenticated or raises exception."""

    async def test_discover_skips_unauthenticated_provider(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider(authenticated=False)
        reg.register_provider("unauth", provider)

        await reg.discover_vehicles("unauth")

        # get_vehicles should NOT have been called
        provider.get_vehicles.assert_not_called()
        # No vehicles should be registered
        assert reg.list_vehicles() == []

    async def test_discover_handles_exception(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider(authenticated=True)
        provider.get_vehicles = AsyncMock(side_effect=RuntimeError("network fail"))
        reg.register_provider("err", provider)

        # Should not raise
        await reg.discover_vehicles("err")
        # No vehicles registered due to the error
        assert reg.list_vehicles() == []

    async def test_discover_unknown_provider_raises(self):
        reg = VehicleRegistry()
        with pytest.raises(ProviderNotFoundError):
            await reg.discover_vehicles("nonexistent")


class TestRegistryAuthenticateAll:
    """authenticate_all() with OTP pending, failure, and exception during auth."""

    async def test_authenticate_all_otp_pending(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider(
            authenticated=False, otp_pending=True, otp_destination="EMAIL"
        )
        provider.authenticate = AsyncMock(return_value=False)
        reg.register_provider("otp-provider", provider)

        # Should not raise, should not call start_keepalive or discover_vehicles
        await reg.authenticate_all()

        provider.authenticate.assert_called_once()
        provider.start_keepalive.assert_not_called()

    async def test_authenticate_all_auth_failure(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider(
            authenticated=False, otp_pending=False, login_error="bad creds"
        )
        provider.authenticate = AsyncMock(return_value=False)
        reg.register_provider("fail-provider", provider)

        await reg.authenticate_all()

        provider.authenticate.assert_called_once()
        provider.start_keepalive.assert_not_called()

    async def test_authenticate_all_exception_during_auth(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider()
        provider.authenticate = AsyncMock(side_effect=RuntimeError("kaboom"))
        reg.register_provider("crash-provider", provider)

        # Should not raise -- exception is caught and logged
        await reg.authenticate_all()

        provider.authenticate.assert_called_once()
        provider.start_keepalive.assert_not_called()

    async def test_authenticate_all_success_discovers_vehicles(self):
        reg = VehicleRegistry()
        provider = _make_mock_provider(authenticated=True)
        provider.authenticate = AsyncMock(return_value=True)
        reg.register_provider("good", provider)

        await reg.authenticate_all()

        provider.authenticate.assert_called_once()
        provider.start_keepalive.assert_called_once()
        # Vehicles should be discovered
        assert len(reg.list_vehicles()) == 1
        assert reg.list_vehicles()[0].id == "mock-v1"


class TestRegistryCloseAll:
    """close_all() with exception during close."""

    async def test_close_all_with_exception(self):
        reg = VehicleRegistry()
        provider_ok = _make_mock_provider(provider_type="ok")
        provider_err = _make_mock_provider(provider_type="err")
        provider_err.close = AsyncMock(side_effect=RuntimeError("close fail"))

        reg.register_provider("ok", provider_ok)
        reg.register_provider("err", provider_err)

        # Should not raise -- exception is caught and logged
        await reg.close_all()

        provider_ok.close.assert_called_once()
        provider_err.close.assert_called_once()

    async def test_close_all_empty_registry(self):
        reg = VehicleRegistry()
        # Should not raise with no providers
        await reg.close_all()


# =========================================================================
# providers/__init__.py lazy-import (from test_remaining_gaps.py)
# =========================================================================


class TestProvidersLazyImport:
    """Test the __getattr__ lazy-import mechanism in providers/__init__.py."""

    def test_getattr_nonexistent_raises_attribute_error(self):
        import providers as providers_pkg

        with pytest.raises(AttributeError, match="has no attribute"):
            providers_pkg.__getattr__("NonExistentProvider")

    def test_getattr_demo_provider_already_imported(self):
        """DemoProvider is eagerly imported, not lazy -- should be directly accessible."""
        from providers import DemoProvider

        assert DemoProvider is not None
        assert hasattr(DemoProvider, "authenticate")

    def test_getattr_kia_provider_already_imported(self):
        """KiaProvider is eagerly imported."""
        from providers import KiaProvider

        assert KiaProvider is not None

    def test_getattr_ford_provider_lazy_import(self):
        """FordProvider should be lazy-loadable via __getattr__."""
        import providers as providers_pkg

        # Use __getattr__ directly to test the lazy path
        FordProvider = providers_pkg.__getattr__("FordProvider")
        assert FordProvider is not None
        assert hasattr(FordProvider, "authenticate")

    def test_getattr_bmw_provider_lazy_import(self):
        """BmwProvider should be lazy-loadable via __getattr__."""
        import providers as providers_pkg

        BmwProvider = providers_pkg.__getattr__("BmwProvider")
        assert BmwProvider is not None

    def test_getattr_is_case_sensitive(self):
        """Lazy import lookup is case-sensitive."""
        import providers as providers_pkg

        with pytest.raises(AttributeError):
            providers_pkg.__getattr__("fordprovider")

        with pytest.raises(AttributeError):
            providers_pkg.__getattr__("FORDPROVIDER")
