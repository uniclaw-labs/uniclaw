"""Porsche Connect provider — wraps pyporscheconnectapi into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class PorscheProvider(VehicleProvider):
    """VehicleProvider implementation for Porsche Connect."""

    def __init__(self, username: str, password: str):
        self._username = username
        self._password = password
        self._connection = None
        self._client = None
        self._authenticated = False
        self._login_error: str | None = None
        self._vehicles: list[dict] = []

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "porsche"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Porsche Connect does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Porsche Connect and discover vehicles."""
        try:
            from pyporscheconnectapi.connection import Connection
            from pyporscheconnectapi.client import Client

            self._connection = Connection(
                self._username,
                self._password,
            )
            self._client = Client(self._connection)

            # Fetch vehicles to verify auth works
            self._vehicles = await self._client.getVehicles()
            self._authenticated = True
            self._login_error = None
            logger.info(
                "Porsche authentication successful — %d vehicle(s) found",
                len(self._vehicles),
            )
            return True
        except ImportError:
            self._login_error = "pyporscheconnectapi package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Porsche authentication failed: %s", e)
            raise AuthError(f"Porsche authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        """Porsche Connect does not use OTP — no-op."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the Porsche session by re-authenticating."""
        try:
            if self._connection is not None:
                # Close existing connection before reconnecting
                try:
                    await self._connection.close()
                except Exception:
                    pass
            return await self.authenticate()
        except Exception as e:
            logger.error("Porsche session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._connection = None
        self._client = None
        self._vehicles = []

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        vehicles = []
        for v in self._vehicles:
            vin = v.get("vin", "")
            model_desc = v.get("modelDescription", "")
            model_year = v.get("modelYear", "")
            name = v.get("nickName") or v.get("modelDescription", "Porsche")
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model_desc,
                    year=str(model_year),
                    provider_type="porsche",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            overview = await self._client.getStoredOverview(vehicle_id)
            return self._parse_status(overview)
        except Exception as e:
            logger.error("Failed to get Porsche vehicle status for %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to get vehicle status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.getCurrentOverview(vehicle_id)
            logger.info("Refreshed vehicle data for Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to refresh Porsche vehicle data for %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.lock(vehicle_id)
            logger.info("Locked Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to lock Porsche %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to lock vehicle: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("Unlocked Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to unlock Porsche %s: %s", vehicle_id, e)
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
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            # Porsche API uses Celsius; convert from Fahrenheit
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await self._client.climateOn(vehicle_id, targetTemperature=temp_celsius)
            logger.info(
                "Started climate for Porsche %s (temp=%d F / %.1f C)",
                vehicle_id,
                temp,
                temp_celsius,
            )
        except Exception as e:
            logger.error("Failed to start climate for Porsche %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start climate: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.climateOff(vehicle_id)
            logger.info("Stopped climate for Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to stop climate for Porsche %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop climate: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.directChargingOn(vehicle_id)
            logger.info("Started charging for Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to start charging for Porsche %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start charging: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            await self._client.directChargingOff(vehicle_id)
            logger.info("Stopped charging for Porsche %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to stop charging for Porsche %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop charging: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Porsche Connect")

        try:
            # Porsche API typically supports setting a target charge level
            await self._client.setChargingProfile(
                vehicle_id,
                targetSoc=ac,  # Use AC limit as the primary target SOC
            )
            logger.info(
                "Set charge limits for Porsche %s (ac=%d, dc=%d)",
                vehicle_id,
                ac,
                dc,
            )
        except Exception as e:
            logger.error(
                "Failed to set charge limits for Porsche %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to set charge limits: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Porsche API actions are typically fire-and-forget;
        # assume completed after command succeeds
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (porsche)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Porsche scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Porsche scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Porsche scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._connection is not None:
            try:
                await self._connection.close()
            except Exception as e:
                logger.error("Error closing Porsche connection: %s", e)
        self._authenticated = False
        self._connection = None
        self._client = None

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(overview: dict) -> dict:
        """Parse Porsche stored overview into a normalized status dict."""
        battery = _deep_get(overview, "batteryLevel", {})
        charging = _deep_get(overview, "chargingStatus", {})
        mileage = _deep_get(overview, "mileage", {})
        location = _deep_get(overview, "parkingPosition", {})
        doors_data = _deep_get(overview, "doors", {})
        climate_data = _deep_get(overview, "climatiserOn", None)
        overall = _deep_get(overview, "overallStatus", {})

        # Battery SOC
        battery_percent = _deep_get(battery, "value") or _deep_get(
            overview, "batteryLevel.percent"
        )

        # Charging state
        is_charging = _deep_get(charging, "chargingState") == "CHARGING"
        is_plugged_in = _deep_get(charging, "plugState") == "CONNECTED"
        charge_remaining = _deep_get(charging, "remainingChargingTime")

        # Range
        ev_range = _deep_get(overview, "remainingRanges.electricalRange.distance.value")
        fuel_range = _deep_get(overview, "remainingRanges.conventionalRange.distance.value")

        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Convert km to miles if needed (Porsche API typically returns km)
        ev_range_miles = round(ev_range * 0.621371, 1) if ev_range is not None else None
        fuel_range_miles = round(fuel_range * 0.621371, 1) if fuel_range is not None else None
        total_range_miles = round(total_range * 0.621371, 1) if total_range is not None else None

        # Doors
        door_fl = _deep_get(doors_data, "frontLeft", 0)
        door_fr = _deep_get(doors_data, "frontRight", 0)
        door_bl = _deep_get(doors_data, "backLeft", 0)
        door_br = _deep_get(doors_data, "backRight", 0)
        trunk = _deep_get(doors_data, "trunk", 0)
        hood = _deep_get(doors_data, "hood", 0)

        # Locked status
        doors_locked = _deep_get(overview, "overallLockStatus") == "LOCKED"

        # Odometer
        odometer_km = _deep_get(mileage, "value") or _deep_get(
            overview, "mileage"
        )
        odometer = (
            round(odometer_km * 0.621371) if isinstance(odometer_km, (int, float)) else None
        )

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": _deep_get(
                overview, "batteryPreconditioning"
            ),
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {
                "ac": _deep_get(charging, "chargingTargetSoc"),
                "dc": _deep_get(charging, "dcChargingTargetSoc"),
            },
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": door_fl,
                "front_right": door_fr,
                "back_left": door_bl,
                "back_right": door_br,
                "trunk": trunk,
                "hood": hood,
            },
            "engine_on": _deep_get(overview, "engineRunning", False),
            "climate_on": climate_data if isinstance(climate_data, bool) else False,
            "climate_temp": _deep_get(overview, "climatiserTargetTemperature"),
            "defrost_on": _deep_get(overview, "defrostActive", False),
            "location": {
                "lat": _deep_get(location, "latitude"),
                "lon": _deep_get(location, "longitude"),
            },
            "odometer": odometer,
            "battery_12v_percent": _deep_get(overview, "battery12v.percent"),
            "tire_pressure_warning": _deep_get(
                overview, "tirePressure.warning", False
            ),
            "low_fuel_light": _deep_get(overview, "fuelLevel.low", False),
            "last_synced": _deep_get(overview, "lastUpdated"),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _deep_get(data, path, default=None):
    """Safely traverse nested dicts: _deep_get(d, 'a.b.c') == d['a']['b']['c'].

    Also accepts a single key (no dots) for simple dict.get().
    """
    if data is None:
        return default
    if not isinstance(path, str):
        return default

    keys = path.split(".")
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return default
        if data is None:
            return default
    return data
