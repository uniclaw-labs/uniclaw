"""Skoda Connect provider — wraps skodaconnect into VehicleProvider."""

import asyncio

import aiohttp

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class SkodaProvider(VehicleProvider):
    """VehicleProvider implementation for Skoda Connect."""

    def __init__(self, username: str, password: str):
        self._username = username
        self._password = password
        self._connection = None
        self._session: aiohttp.ClientSession | None = None
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "skoda"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Skoda Connect does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Skoda Connect."""
        try:
            from skodaconnect import Connection

            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
            self._connection = Connection(
                self._session,
                self._username,
                self._password,
            )
            await self._connection.doLogin()
            await self._connection.update()
            self._authenticated = True
            self._login_error = None
            logger.info(
                "Skoda authentication successful — %d vehicle(s) found",
                len(self._connection.vehicles),
            )
            return True
        except ImportError:
            self._login_error = "skodaconnect package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Skoda authentication failed: %s", e)
            raise AuthError(f"Skoda authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        """Skoda Connect does not use OTP — no-op."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the Skoda session by re-logging in."""
        try:
            if self._connection is not None:
                await self._connection.doLogin()
                await self._connection.update()
                self._authenticated = True
                logger.info("Skoda session refreshed successfully")
                return True
            return await self.authenticate()
        except Exception as e:
            logger.error("Skoda session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._connection = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated or self._connection is None:
            raise AuthError("Not authenticated with Skoda Connect")

        vehicles = []
        for vehicle in self._connection.vehicles:
            vin = vehicle.vin or ""
            name = getattr(vehicle, "nickname", None) or getattr(
                vehicle, "model", "Skoda"
            )
            model = getattr(vehicle, "model", "")
            year = str(getattr(vehicle, "model_year", ""))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="skoda",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    def _find_vehicle(self, vehicle_id: str):
        """Find a vehicle object by VIN."""
        if self._connection is None:
            raise AuthError("Not authenticated with Skoda Connect")
        for vehicle in self._connection.vehicles:
            if vehicle.vin == vehicle_id:
                return vehicle
        raise VehicleApiError(f"Vehicle {vehicle_id} not found in Skoda Connect")

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            return self._parse_status(vehicle)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to get Skoda vehicle status for %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to get vehicle status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated or self._connection is None:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            await self._connection.update()
            logger.info("Refreshed vehicle data for Skoda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to refresh Skoda vehicle data for %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_lock("lock")
            logger.info("Locked Skoda %s", vehicle_id)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to lock Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to lock vehicle: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_lock("unlock")
            logger.info("Unlocked Skoda %s", vehicle_id)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to unlock Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to unlock vehicle: {e}") from e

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
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            # Convert Fahrenheit to Celsius for Skoda API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await vehicle.set_climatisation(
                mode="electric",
                temp=temp_celsius,
            )
            logger.info(
                "Started climate for Skoda %s (temp=%d F / %.1f C)",
                vehicle_id,
                temp,
                temp_celsius,
            )
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to start climate for Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start climate: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_climatisation(mode="off")
            logger.info("Stopped climate for Skoda %s", vehicle_id)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to stop climate for Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop climate: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_charger("start")
            logger.info("Started charging for Skoda %s", vehicle_id)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to start charging for Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start charging: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_charger("stop")
            logger.info("Stopped charging for Skoda %s", vehicle_id)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to stop charging for Skoda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop charging: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Skoda Connect")

        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.set_charge_limit(limit=ac)
            logger.info(
                "Set charge limits for Skoda %s (ac=%d, dc=%d)",
                vehicle_id,
                ac,
                dc,
            )
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error(
                "Failed to set charge limits for Skoda %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to set charge limits: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Skoda Connect actions are typically asynchronous;
        # return True to indicate command was dispatched
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (skoda)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Skoda scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Skoda scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Skoda scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            try:
                await self._session.close()
            except Exception as e:
                logger.error("Error closing Skoda session: %s", e)
        self._authenticated = False
        self._connection = None
        self._session = None

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(vehicle) -> dict:
        """Parse Skoda vehicle object properties into a normalized status dict."""
        # Battery / charge state
        battery_percent = getattr(vehicle, "battery_level", None)
        is_charging = getattr(vehicle, "charging", None)
        is_plugged_in = getattr(vehicle, "external_power", None)

        # Charge time remaining (minutes)
        charge_remaining = getattr(vehicle, "charge_max_ampere", None)
        charge_time_left = getattr(vehicle, "charging_time_left", None)
        if isinstance(charge_time_left, str):
            # Try to parse "HH:MM" format
            try:
                parts = charge_time_left.split(":")
                charge_remaining = int(parts[0]) * 60 + int(parts[1])
            except (ValueError, IndexError):
                charge_remaining = None
        elif isinstance(charge_time_left, (int, float)):
            charge_remaining = int(charge_time_left)

        # Range
        ev_range = getattr(vehicle, "electric_range", None)
        fuel_range = getattr(vehicle, "combustion_range", None)
        total_range = getattr(vehicle, "combined_range", None)

        # Convert km to miles
        ev_range_miles = (
            round(ev_range * 0.621371, 1) if isinstance(ev_range, (int, float)) else None
        )
        fuel_range_miles = (
            round(fuel_range * 0.621371, 1)
            if isinstance(fuel_range, (int, float))
            else None
        )
        total_range_miles = (
            round(total_range * 0.621371, 1)
            if isinstance(total_range, (int, float))
            else None
        )

        # Doors
        door_locked = getattr(vehicle, "door_locked", None)
        doors = {
            "front_left": _bool_to_int(getattr(vehicle, "door_left_front_open", None)),
            "front_right": _bool_to_int(getattr(vehicle, "door_right_front_open", None)),
            "back_left": _bool_to_int(getattr(vehicle, "door_left_back_open", None)),
            "back_right": _bool_to_int(getattr(vehicle, "door_right_back_open", None)),
            "trunk": _bool_to_int(getattr(vehicle, "trunk_open", None)),
            "hood": _bool_to_int(getattr(vehicle, "hood_open", None)),
        }

        # Climate
        climate_on = getattr(vehicle, "climatisation_on", None)
        climate_temp = getattr(vehicle, "climatisation_target_temperature", None)
        # Convert Celsius to Fahrenheit for display
        if isinstance(climate_temp, (int, float)):
            climate_temp = str(round(climate_temp * 9 / 5 + 32))

        # Location
        lat = getattr(vehicle, "position_latitude", None)
        lon = getattr(vehicle, "position_longitude", None)

        # Odometer (convert km to miles)
        odometer_km = getattr(vehicle, "odometer", None)
        odometer = (
            round(odometer_km * 0.621371) if isinstance(odometer_km, (int, float)) else None
        )

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": getattr(
                vehicle, "battery_preconditioning", None
            ),
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {
                "ac": getattr(vehicle, "charge_max_ac_setting", None),
                "dc": getattr(vehicle, "charge_max_dc_setting", None),
            },
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": door_locked,
            "doors": doors,
            "engine_on": getattr(vehicle, "engine_running", None),
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": getattr(vehicle, "window_heater", None),
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": getattr(vehicle, "battery_12v", None),
            "tire_pressure_warning": getattr(
                vehicle, "tire_pressure_warning", False
            ),
            "low_fuel_light": getattr(vehicle, "fuel_level_low", False),
            "last_synced": getattr(vehicle, "last_connected", None),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _bool_to_int(value) -> int:
    """Convert a boolean-like value to 0/1 for door status."""
    if value is None:
        return 0
    return 1 if value else 0
