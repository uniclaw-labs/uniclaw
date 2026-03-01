"""Subaru STARLINK provider — wraps subarulink into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class SubaruProvider(VehicleProvider):
    """VehicleProvider implementation for Subaru STARLINK."""

    def __init__(
        self,
        username: str,
        password: str,
        device_id: str,
        pin: str,
        device_name: str = "UniClaw",
    ):
        self._username = username
        self._password = password
        self._device_id = device_id
        self._pin = pin
        self._device_name = device_name
        self._controller = None
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "subaru"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Subaru OTP handled during initial device registration

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Subaru STARLINK via subarulink Controller."""
        try:
            from subarulink import Controller

            self._controller = Controller(
                websession=None,  # Controller creates its own session
                username=self._username,
                password=self._password,
                device_id=self._device_id,
                pin=self._pin,
                device_name=self._device_name,
            )
            await self._controller.connect()
            self._authenticated = True
            self._login_error = None

            vehicles = self._controller.get_vehicles()
            logger.info(
                "Subaru authentication successful — %d vehicle(s) found",
                len(vehicles),
            )
            return True
        except ImportError:
            self._login_error = "subarulink package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Subaru authentication failed: %s", e)
            raise AuthError(f"Subaru authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        """Subaru OTP is handled during device registration — no-op here."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the Subaru session by reconnecting."""
        try:
            if self._controller is not None:
                await self._controller.connect()
                self._authenticated = True
                logger.info("Subaru session refreshed successfully")
                return True
            return await self.authenticate()
        except Exception as e:
            logger.error("Subaru session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._controller = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        vehicles = []
        for vin in self._controller.get_vehicles():
            # subarulink provides VIN list; get details per vehicle
            data = await self._controller.get_data(vin)
            name = data.get("vehicle_name", "") if data else ""
            model = data.get("model_name", "") if data else ""
            year = str(data.get("model_year", "")) if data else ""
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name or f"Subaru {model}".strip(),
                    model=model,
                    year=year,
                    provider_type="subaru",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            data = await self._controller.get_data(vehicle_id)
            if data is None:
                raise VehicleApiError(
                    f"No data returned for Subaru vehicle {vehicle_id}"
                )
            return self._parse_status(data)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error(
                "Failed to get Subaru vehicle status for %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to get vehicle status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            await self._controller.update(vehicle_id)
            logger.info("Refreshed vehicle data for Subaru %s", vehicle_id)
        except Exception as e:
            logger.error(
                "Failed to refresh Subaru vehicle data for %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            await self._controller.lock(vehicle_id)
            logger.info("Locked Subaru %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to lock Subaru %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to lock vehicle: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            await self._controller.unlock(vehicle_id)
            logger.info("Unlocked Subaru %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to unlock Subaru %s: %s", vehicle_id, e)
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
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            # subarulink climate start accepts temperature and runtime
            climate_params = {
                "vin": vehicle_id,
                "temp": temp,
            }
            if duration is not None:
                climate_params["runtime"] = duration
            if defrost:
                climate_params["rear_defrost"] = "on"
            if heating:
                climate_params["rear_defrost"] = "on"
            if steering_wheel_heat > 0:
                climate_params["heated_steering_wheel"] = True
            if driver_seat > 0:
                climate_params["heated_seat_left"] = "hi" if driver_seat >= 3 else "lo"
            if passenger_seat > 0:
                climate_params["heated_seat_right"] = "hi" if passenger_seat >= 3 else "lo"

            await self._controller.remote_start(vehicle_id, climate_params)
            logger.info(
                "Started climate for Subaru %s (temp=%d F)", vehicle_id, temp
            )
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error("Failed to start climate for Subaru %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start climate: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            await self._controller.remote_stop(vehicle_id)
            logger.info("Stopped climate for Subaru %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to stop climate for Subaru %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop climate: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        try:
            await self._controller.charge_start(vehicle_id)
            logger.info("Started charging for Subaru %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to start charging for Subaru %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start charging: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        # subarulink may not support stop_charge; log a warning
        logger.warning(
            "Stop charge not natively supported for Subaru %s — command may be no-op",
            vehicle_id,
        )

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated or self._controller is None:
            raise AuthError("Not authenticated with Subaru STARLINK")

        # subarulink does not typically support setting charge limits via API
        logger.warning(
            "Set charge limits not supported for Subaru %s (ac=%d, dc=%d) — "
            "use the Subaru app to configure charge limits",
            vehicle_id,
            ac,
            dc,
        )

    async def check_action_status(self, vehicle_id: str) -> bool:
        # subarulink commands are fire-and-forget; assume completed
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (subaru)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Subaru scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Subaru scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Subaru scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._controller is not None:
            try:
                # subarulink Controller may not have an explicit close method;
                # set to None to release resources
                self._controller = None
            except Exception as e:
                logger.error("Error closing Subaru controller: %s", e)
        self._authenticated = False

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(data: dict) -> dict:
        """Parse subarulink vehicle data into a normalized status dict."""
        # EV / battery status
        ev_status = data.get("ev_status", {}) or {}
        battery_percent = ev_status.get("ev_battery_level")
        is_charging = ev_status.get("ev_is_charging", False)
        is_plugged_in = ev_status.get("ev_plugged_in", False)
        charge_remaining = ev_status.get("ev_charge_time_remaining")

        # Range
        ev_range_miles = ev_status.get("ev_range_miles")
        fuel_range_miles = data.get("dist_to_empty")
        # Convert km to miles if fuel range is in km
        if isinstance(fuel_range_miles, (int, float)) and fuel_range_miles > 500:
            # Heuristic: if > 500, likely in km
            fuel_range_miles = round(fuel_range_miles * 0.621371, 1)

        total_range = None
        if ev_range_miles is not None and fuel_range_miles is not None:
            total_range = ev_range_miles + fuel_range_miles
        elif ev_range_miles is not None:
            total_range = ev_range_miles
        elif fuel_range_miles is not None:
            total_range = fuel_range_miles

        # Door status
        doors_locked = data.get("door_lock_status") == "LOCKED"

        # Location
        lat = data.get("latitude")
        lon = data.get("longitude")

        # Odometer
        odometer = data.get("odometer")

        # Tire pressure
        tire_fl = data.get("tire_pressure_fl")
        tire_fr = data.get("tire_pressure_fr")
        tire_rl = data.get("tire_pressure_rl")
        tire_rr = data.get("tire_pressure_rr")
        tire_warning = False
        if all(v is not None for v in [tire_fl, tire_fr, tire_rl, tire_rr]):
            # Warning if any tire is significantly low (< 28 PSI)
            tire_warning = any(
                p < 28 for p in [tire_fl, tire_fr, tire_rl, tire_rr]
                if isinstance(p, (int, float))
            )

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": ev_status.get(
                "ev_battery_preconditioning", False
            ),
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {
                "ac": ev_status.get("ev_charge_limit_ac"),
                "dc": ev_status.get("ev_charge_limit_dc"),
            },
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": _bool_to_int(data.get("door_front_left_status") == "OPEN"),
                "front_right": _bool_to_int(data.get("door_front_right_status") == "OPEN"),
                "back_left": _bool_to_int(data.get("door_rear_left_status") == "OPEN"),
                "back_right": _bool_to_int(data.get("door_rear_right_status") == "OPEN"),
                "trunk": _bool_to_int(data.get("door_boot_status") == "OPEN"),
                "hood": _bool_to_int(data.get("door_engine_hood_status") == "OPEN"),
            },
            "engine_on": data.get("engine_running", False),
            "climate_on": data.get("climate_status") == "ON",
            "climate_temp": data.get("climate_set_temp"),
            "defrost_on": data.get("defrost_status") == "ON",
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": data.get("battery_voltage"),
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": data.get("fuel_level_low", False),
            "last_synced": data.get("last_updated"),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _bool_to_int(value) -> int:
    """Convert a boolean-like value to 0/1 for door status."""
    if value is None:
        return 0
    return 1 if value else 0
