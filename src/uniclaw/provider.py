"""Vehicle provider abstraction layer.

Defines the interface that all vehicle providers must implement,
plus shared data types.
"""

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .errors import AuthError
from .logging import get_logger

logger = get_logger(__name__)


@dataclass
class VehicleInfo:
    """Normalized vehicle information across all providers."""

    id: str
    name: str
    model: str
    year: str
    provider_type: str


class VehicleProvider(ABC):
    """Abstract base class for vehicle API providers.

    Each provider (Kia, Demo, etc.) implements this interface to
    expose a unified set of auth + vehicle operations.
    """

    # ── Properties ─────────────────────────────────────────────────

    @property
    @abstractmethod
    def provider_type(self) -> str:
        """Short identifier: 'kia', 'demo', etc."""

    @property
    @abstractmethod
    def authenticated(self) -> bool: ...

    @property
    @abstractmethod
    def otp_pending(self) -> bool: ...

    @property
    @abstractmethod
    def otp_destination(self) -> str | None: ...

    @property
    @abstractmethod
    def login_error(self) -> str | None: ...

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with the provider. Always returns bool.

        Delegates to _do_authenticate(). If a subclass raises AuthError,
        this wrapper catches it and returns False.
        """
        try:
            return await self._do_authenticate()
        except AuthError as e:
            logger.warning("%s authentication failed: %s", self.provider_type, e)
            return False

    @abstractmethod
    async def _do_authenticate(self) -> bool:
        """Provider-specific authentication logic.

        Return True if authenticated, False if OTP pending or soft failure.
        May raise AuthError for hard failures — the base class catches it.
        """

    @abstractmethod
    def submit_otp(self, code: str) -> None:
        """Submit an OTP code to complete authentication."""

    @abstractmethod
    async def refresh_session(self) -> bool:
        """Refresh the session. Returns True if successful."""

    @abstractmethod
    def invalidate(self) -> None:
        """Force re-authentication on next request."""

    @abstractmethod
    def get_auth_status(self) -> dict: ...

    # ── OAuth2 Consent Flow (optional, override in providers that support it) ──

    @property
    def supports_oauth2(self) -> bool:
        """True if this provider supports OAuth2 authorization code flow."""
        return False

    def get_authorization_url(self, state: str = "") -> str | None:
        """Return the OAuth2 authorization URL for user consent (if supported)."""
        return None

    async def exchange_auth_code(self, code: str) -> bool:
        """Exchange an OAuth2 authorization code for access/refresh tokens.

        Returns True on success. Raises NotImplementedError if not supported.
        """
        raise NotImplementedError(
            f"Provider '{self.provider_type}' does not support OAuth2 code exchange"
        )

    # ── Vehicle Discovery ──────────────────────────────────────────

    @abstractmethod
    async def get_vehicles(self) -> list[VehicleInfo]: ...

    # ── Vehicle Commands ───────────────────────────────────────────

    @abstractmethod
    async def get_vehicle_status(self, vehicle_id: str) -> dict: ...

    @abstractmethod
    async def refresh_vehicle_data(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def lock(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def unlock(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def start_climate(
        self,
        vehicle_id: str,
        temp: int = 72,
        defrost: bool = False,
        heating: bool = False,
        duration: int | None = None,
        steering_wheel_heat: int = 0,
        driver_seat: int = 0,
        passenger_seat: int = 0,
        left_rear_seat: int = 0,
        right_rear_seat: int = 0,
    ) -> None: ...

    @abstractmethod
    async def stop_climate(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def start_charge(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def stop_charge(self, vehicle_id: str) -> None: ...

    @abstractmethod
    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None: ...

    @abstractmethod
    async def check_action_status(self, vehicle_id: str) -> bool: ...

    # ── Lifecycle ──────────────────────────────────────────────────

    _keepalive_interval_hours: int = 4
    _keepalive_task: asyncio.Task | None = None

    async def start_keepalive(self) -> None:
        """Start background session refresh loop."""
        if self._keepalive_task is None or self._keepalive_task.done():
            self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        """Default keepalive loop — periodically calls refresh_session().

        Override in subclasses that need custom keepalive behavior.
        """
        while True:
            await asyncio.sleep(self._keepalive_interval_hours * 3600)
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("%s scheduled refresh succeeded", self.provider_type)
                else:
                    logger.warning(
                        "%s scheduled refresh failed — session may expire",
                        self.provider_type,
                    )
            except Exception as e:
                logger.error("%s scheduled refresh error: %s", self.provider_type, e)

    async def close(self) -> None:
        """Clean up resources. Override to add provider-specific cleanup."""
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            self._keepalive_task = None
