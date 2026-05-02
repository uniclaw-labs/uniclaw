"""Vehicle registry — maps vehicle IDs to providers and manages lifecycle."""

from .errors import VehicleApiError
from .logging import get_logger
from .provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)


class VehicleNotFoundError(VehicleApiError):
    pass


class ProviderNotFoundError(VehicleApiError):
    pass


class VehicleRegistry:
    """Central registry mapping vehicle IDs to their providers."""

    def __init__(self):
        self._providers: dict[str, VehicleProvider] = {}
        self._vehicles: dict[str, str] = {}  # vehicle_id → provider_id
        self._vehicle_info: dict[str, VehicleInfo] = {}

    def register_provider(self, provider_id: str, provider: VehicleProvider) -> None:
        self._providers[provider_id] = provider
        logger.info("Registered provider: %s (%s)", provider_id, provider.provider_type)

    def get_provider(self, provider_id: str) -> VehicleProvider:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"Provider '{provider_id}' not found")
        return provider

    def get_provider_for_vehicle(self, vehicle_id: str) -> VehicleProvider:
        provider_id = self._vehicles.get(vehicle_id)
        if provider_id is None:
            raise VehicleNotFoundError(f"Vehicle '{vehicle_id}' not found")
        return self._providers[provider_id]

    def remove_vehicle(self, vehicle_id: str) -> None:
        """Remove a vehicle from the registry."""
        if vehicle_id not in self._vehicles:
            raise VehicleNotFoundError(f"Vehicle '{vehicle_id}' not found")
        del self._vehicles[vehicle_id]
        del self._vehicle_info[vehicle_id]
        logger.info("Removed vehicle: %s", vehicle_id)

    def list_vehicles(self) -> list[VehicleInfo]:
        return list(self._vehicle_info.values())

    def list_providers(self) -> list[dict]:
        result = []
        for pid, provider in self._providers.items():
            vehicle_count = sum(
                1 for vid, p in self._vehicles.items() if p == pid
            )
            result.append(
                {
                    "id": pid,
                    "type": provider.provider_type,
                    "authenticated": provider.authenticated,
                    "otp_pending": provider.otp_pending,
                    "vehicle_count": vehicle_count,
                }
            )
        return result

    async def discover_vehicles(self, provider_id: str) -> None:
        """Discover vehicles for a specific provider and update the map."""
        provider = self.get_provider(provider_id)
        if not provider.authenticated:
            return
        try:
            vehicles = await provider.get_vehicles()
            for v in vehicles:
                v.provider_type = provider_id  # use registry key, not adapter self-label
                self._vehicles[v.id] = provider_id
                self._vehicle_info[v.id] = v
            logger.info(
                "Discovered %d vehicle(s) from %s: %s",
                len(vehicles),
                provider_id,
                [v.id for v in vehicles],
            )
        except Exception as e:
            logger.error("Vehicle discovery failed for %s: %s", provider_id, e)

    async def authenticate_all(self) -> None:
        """Authenticate all providers and discover their vehicles.

        For TeslaPy (tesla_personal), attempts cache-based authentication first.
        If no valid cached token exists, logs and skips — the user must
        authenticate manually via the desktop app's provider setup.
        """
        for pid, provider in self._providers.items():
            try:
                success = await provider.authenticate()
                if success:
                    logger.info("Provider %s authenticated", pid)
                    await provider.start_keepalive()
                    await self.discover_vehicles(pid)
                elif provider.otp_pending:
                    logger.info(
                        "Provider %s waiting for OTP via %s",
                        pid,
                        provider.otp_destination,
                    )
                else:
                    logger.warning("Provider %s auth failed: %s", pid, provider.login_error)
            except Exception as e:
                if provider.provider_type == "tesla_personal":
                    # Browser-based OAuth2 is required and no valid cache was found.
                    # This is expected in headless Docker. The user must authenticate
                    # manually via the desktop app.
                    logger.info(
                        "TeslaPy requires browser-based OAuth2 (no valid cache): %s "
                        "- use desktop app to authenticate manually",
                        e,
                    )
                else:
                    logger.error("Provider %s auth error: %s", pid, e)

    async def close_all(self) -> None:
        for pid, provider in self._providers.items():
            try:
                await provider.close()
            except Exception as e:
                logger.error("Error closing provider %s: %s", pid, e)
