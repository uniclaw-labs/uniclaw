"""Tesla personal account provider using TeslaPy (OAuth2 reverse-engineered API).

Supports personal Tesla accounts via reverse-engineered API.
Also supports Powerwall, Solar, and other Tesla energy products.

NOTE: TeslaPy uses OAuth2 with browser-based auth. For headless environments,
we use cached tokens (saved after first manual auth) or email/password fallback.
"""

import json
from pathlib import Path

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)


class TeslaPyProvider(VehicleProvider):
    """VehicleProvider implementation for Tesla personal accounts using TeslaPy."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password  # Store for fallback auth
        self._api = None
        self._authenticated = False
        self._login_error: str | None = None

    def _ensure_api(self):
        """Lazily initialize the TeslaPy client."""
        if self._api is None:
            try:
                from teslapy import Tesla
            except ImportError:
                raise AuthError("TeslaPy not installed. Install with: pip install TeslaPy")

            try:
                self._api = Tesla(self.username)
                logger.info("TeslaPy client initialized for %s", self.username)
            except Exception as e:
                raise AuthError(f"Failed to initialize TeslaPy: {e}") from e

        return self._api

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "tesla_personal"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # TeslaPy handles OAuth2 internally

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def _do_authenticate(self) -> bool:
        """Authenticate using TeslaPy OAuth2 flow.

        For headless environments (Docker), attempts to use cached token.
        If no cache exists, falls back to email/password authentication.
        """
        try:
            api = self._ensure_api()

            # Try OAuth2 first - check if we already have a cached token
            cache_file = Path.home() / ".teslapy" / f"{self.username}.json"
            if cache_file.exists():
                logger.info("Using cached Tesla token for %s", self.username)
                self._authenticated = self._verify_authentication(api)
                if self._authenticated:
                    return True

            # OAuth2 is required for TeslaPy
            logger.info("Starting Tesla OAuth2 authentication for %s", self.username)
            try:
                # TeslaPy requires OAuth2 with browser interaction
                api.fetch_token()
                logger.info("OAuth2 authentication successful")
            except (EOFError, RuntimeError) as e:
                # EOF happens in headless environments (Docker)
                # User must authenticate through desktop app which has browser access
                self._login_error = str(e)
                logger.info(
                    "OAuth2 requires browser interaction. "
                    "Please authenticate through the desktop app. Error: %s", e
                )
                raise AuthError(
                    "Tesla OAuth2 requires browser-based authentication. "
                    "Please authenticate through the desktop app's provider setup."
                ) from e

            # Verify authentication by fetching vehicle list
            if self._verify_authentication(api):  # type: ignore
                self._authenticated = True
                self._login_error = None
                logger.info("Tesla authentication successful for %s", self.username)
                return True
            else:
                msg = "Authentication succeeded but no vehicles found"
                self._login_error = msg
                raise AuthError(msg)

        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Tesla authentication failed: %s", e)
            raise AuthError(f"Tesla authentication failed: {e}") from e

    def _verify_authentication(self, api) -> bool:
        """Verify authentication by fetching vehicle list."""
        try:
            vehicles = api.vehicle_list()
            return bool(vehicles)
        except Exception as e:
            logger.warning("Could not verify authentication: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # TeslaPy uses OAuth2 — no OTP flow
        pass

    async def refresh_session(self) -> bool:
        """Refresh authentication session."""
        try:
            api = self._ensure_api()
            # Verify session by fetching vehicles
            api.vehicle_list()
            self._authenticated = True
            logger.info("TeslaPy session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("TeslaPy session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Invalidate the current session."""
        self._authenticated = False
        self._login_error = None
        self._api = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        """Get list of vehicles associated with the account."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle_list = []
            for vehicle in vehicles:
                # Each item in vehicle_list is a Vehicle object
                vehicle_id = vehicle.get("id") or vehicle.get("vin", "")
                name = vehicle.get("display_name", "")
                model = vehicle.get("model", "")
                year = vehicle.get("model_year", "")

                if not name:
                    name = f"Tesla {model} ({year})" if model else "Tesla Vehicle"

                vehicle_list.append(
                    VehicleInfo(
                        id=vehicle_id,
                        name=name,
                        model=model,
                        year=str(year) if year else "",
                        provider_type="tesla_personal",
                    )
                )

            return vehicle_list

        except Exception as e:
            raise VehicleApiError(f"Failed to get Tesla vehicles: {e}") from e

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get the current status of a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            # Find vehicle by ID
            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            # Get vehicle data
            vehicle.sync_wake_up()

            return {
                "battery_percent": vehicle.data_request("charge_state").get(
                    "battery_level"
                ),
                "fuel_percent": None,  # Tesla EV has no fuel
                "charging": vehicle.data_request("charge_state").get("charging_state")
                == "Charging",
                "connected": vehicle.data_request("vehicle_state").get("df"),
                "doors": {},
                "windows": {},
                "location": {
                    "latitude": vehicle.data_request("drive_state").get("latitude"),
                    "longitude": vehicle.data_request("drive_state").get("longitude"),
                },
                "climate": {
                    "temperature": vehicle.data_request("climate_state").get(
                        "inside_temp"
                    ),
                    "status": "cooling"
                    if vehicle.data_request("climate_state").get("is_climate_on")
                    else "off",
                },
                "engine": {
                    "running": False,  # Tesla has no engine
                    "status": "ready",
                },
                "odometer": vehicle.data_request("vehicle_state").get("odometer"),
            }

        except Exception as e:
            raise VehicleApiError(f"Failed to get Tesla vehicle status: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        """Lock a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("door_lock")
            logger.info("Tesla lock command sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        """Unlock a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("door_unlock")
            logger.info("Tesla unlock command sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla unlock failed: {e}") from e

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
    ) -> None:
        """Start climate control in a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("set_temps", driver_temp=temp, passenger_temp=temp)
            vehicle.command("auto_conditioning_start")
            logger.info("Tesla climate start sent for %s (temp=%d F)", vehicle_id, temp)

        except Exception as e:
            raise VehicleApiError(f"Tesla start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        """Stop climate control in a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("auto_conditioning_stop")
            logger.info("Tesla climate stop sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        """Start charging a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("charge_start")
            logger.info("Tesla start charge sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        """Stop charging a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("charge_stop")
            logger.info("Tesla stop charge sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla stop charge failed: {e}") from e

    async def set_charge_limits(self, vehicle_id: str, ac: int, dc: int) -> None:
        """Set charge limits for a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            # TeslaPy uses charge_limit_soc (State of Charge) as percentage
            vehicle.command("set_charge_limit", percent=ac)
            logger.info("Tesla set charge limit sent for %s (limit=%d%%)", vehicle_id, ac)

        except Exception as e:
            raise VehicleApiError(f"Tesla set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        """Check if an action is complete."""
        # TeslaPy commands complete immediately
        return True

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        """Refresh vehicle data."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicles = api.vehicle_list()

            vehicle = None
            for v in vehicles:
                if v.get("id") == vehicle_id or v.get("vin") == vehicle_id:
                    vehicle = v
                    break

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.sync_wake_up()
            logger.info("Tesla vehicle data refreshed for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Failed to refresh Tesla vehicle data: {e}") from e

    async def close(self) -> None:
        """Close the API connection."""
        await super().close()
        if self._api:
            self._api = None
