"""Mazda Connected Services provider — wraps pymazda into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class MazdaProvider(VehicleProvider):
    """VehicleProvider implementation for Mazda Connected Services."""

    def __init__(
        self,
        email: str,
        password: str,
        region: str = "MNAO",
    ):
        self._email = email
        self._password = password
        self._region = region
        self._client = None
        self._authenticated = False
        self._login_error: str | None = None
        self._vehicles: list[dict] = []

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "mazda"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Mazda Connected Services does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Mazda Connected Services and discover vehicles."""
        try:
            import pymazda

            self._client = pymazda.Client(
                self._email,
                self._password,
                self._region,
            )
            self._vehicles = await self._client.get_vehicles()
            self._authenticated = True
            self._login_error = None
            logger.info(
                "Mazda authentication successful — %d vehicle(s) found",
                len(self._vehicles),
            )
            return True
        except ImportError:
            self._login_error = "pymazda package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Mazda authentication failed: %s", e)
            raise AuthError(f"Mazda authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        """Mazda Connected Services does not use OTP — no-op."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the Mazda session by re-creating the client."""
        try:
            # Close existing client before reconnecting
            if self._client is not None:
                try:
                    await self._client.close()
                except Exception:
                    pass
            return await self.authenticate()
        except Exception as e:
            logger.error("Mazda session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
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
            raise AuthError("Not authenticated with Mazda Connected Services")

        vehicles = []
        for v in self._vehicles:
            vehicle_id = str(v.get("id", ""))
            vin = v.get("vin", "")
            nickname = v.get("nickname", "")
            car_line = v.get("carlineName", "")
            model_year = v.get("modelYear", "")
            model_code = v.get("modelCode", "")
            name = nickname or car_line or f"Mazda {model_code}"
            vehicles.append(
                VehicleInfo(
                    id=vehicle_id,
                    name=name,
                    model=car_line,
                    year=str(model_year),
                    provider_type="mazda",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            status = await self._client.get_vehicle_status(int(vehicle_id))

            # Try to get EV status if available
            ev_status = None
            try:
                ev_status = await self._client.get_ev_vehicle_status(
                    int(vehicle_id)
                )
            except Exception:
                # Vehicle may not be an EV — ignore
                pass

            return self._parse_status(status, ev_status)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            logger.error(
                "Failed to get Mazda vehicle status for %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to get vehicle status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            # pymazda get_vehicle_status fetches fresh data
            await self._client.get_vehicle_status(int(vehicle_id))
            logger.info("Refreshed vehicle data for Mazda %s", vehicle_id)
        except Exception as e:
            logger.error(
                "Failed to refresh Mazda vehicle data for %s: %s", vehicle_id, e
            )
            raise VehicleApiError(f"Failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            await self._client.lock_doors(int(vehicle_id))
            logger.info("Locked Mazda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to lock Mazda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to lock vehicle: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            await self._client.unlock_doors(int(vehicle_id))
            logger.info("Unlocked Mazda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to unlock Mazda %s: %s", vehicle_id, e)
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
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            # Mazda uses start_engine for remote start with climate
            await self._client.start_engine(int(vehicle_id))
            logger.info(
                "Started climate (engine) for Mazda %s (temp=%d F)",
                vehicle_id,
                temp,
            )
        except Exception as e:
            logger.error("Failed to start climate for Mazda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start climate: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            await self._client.stop_engine(int(vehicle_id))
            logger.info("Stopped climate (engine) for Mazda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to stop climate for Mazda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop climate: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            await self._client.start_charging(int(vehicle_id))
            logger.info("Started charging for Mazda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to start charging for Mazda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to start charging: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        try:
            await self._client.stop_charging(int(vehicle_id))
            logger.info("Stopped charging for Mazda %s", vehicle_id)
        except Exception as e:
            logger.error("Failed to stop charging for Mazda %s: %s", vehicle_id, e)
            raise VehicleApiError(f"Failed to stop charging: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated or self._client is None:
            raise AuthError("Not authenticated with Mazda Connected Services")

        # pymazda does not natively support setting charge limits
        logger.warning(
            "Set charge limits not supported for Mazda %s (ac=%d, dc=%d) — "
            "use the MyMazda app to configure charge limits",
            vehicle_id,
            ac,
            dc,
        )

    async def check_action_status(self, vehicle_id: str) -> bool:
        # pymazda commands are fire-and-forget; assume completed
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (mazda)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Mazda scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Mazda scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Mazda scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.close()
            except Exception as e:
                logger.error("Error closing Mazda client: %s", e)
        self._authenticated = False
        self._client = None

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(status: dict, ev_status: dict | None = None) -> dict:
        """Parse pymazda status + EV status into a normalized status dict."""
        # Extract nested status sections
        alert_info = _deep_get(status, "alertInfo", {})
        remote_info = _deep_get(status, "remoteInfo", {})
        position = _deep_get(remote_info, "PositionInfo.Position", {})
        door_info = _deep_get(remote_info, "ResidualFuel", {})

        # Battery / EV data (only if ev_status present)
        battery_percent = None
        is_charging = None
        is_plugged_in = None
        charge_remaining = None
        ev_range_miles = None
        charge_limit_ac = None
        charge_limit_dc = None
        battery_preconditioning = None

        if ev_status is not None:
            charge_info = _deep_get(ev_status, "chargeInfo", {})
            battery_percent = _deep_get(charge_info, "batteryLevelPercentage")
            is_charging = _deep_get(charge_info, "charging", False)
            is_plugged_in = _deep_get(charge_info, "pluggedIn", False)
            charge_remaining = _deep_get(
                charge_info, "basicChargeTimeMinutes"
            )
            ev_range_km = _deep_get(charge_info, "drivingRangeKm")
            ev_range_miles = (
                round(ev_range_km * 0.621371, 1)
                if isinstance(ev_range_km, (int, float))
                else None
            )
            charge_limit_ac = _deep_get(charge_info, "chargeRateAcLimit")
            charge_limit_dc = _deep_get(charge_info, "chargeRateDcLimit")
            battery_preconditioning = _deep_get(
                ev_status, "hvacInfo.interiorTemperatureCelsius"
            ) is not None

        # Fuel range
        fuel_remaining = _deep_get(remote_info, "ResidualFuel.RemainFuelLit")
        fuel_range_km = _deep_get(remote_info, "ResidualFuel.RemainFuelRange")
        fuel_range_miles = (
            round(fuel_range_km * 0.621371, 1)
            if isinstance(fuel_range_km, (int, float))
            else None
        )

        # Total range
        total_range_miles = None
        if ev_range_miles is not None and fuel_range_miles is not None:
            total_range_miles = ev_range_miles + fuel_range_miles
        elif ev_range_miles is not None:
            total_range_miles = ev_range_miles
        elif fuel_range_miles is not None:
            total_range_miles = fuel_range_miles

        # Doors
        door_open = _deep_get(remote_info, "Door", {})
        doors_locked = not _deep_get(door_open, "DrLockSts", False)

        # Engine / climate
        engine_on = _deep_get(remote_info, "Running.EngineStatus", False)

        # Location
        lat = _deep_get(position, "Latitude")
        lon = _deep_get(position, "Longitude")

        # Odometer (km -> miles)
        odometer_km = _deep_get(remote_info, "OdoDisp")
        odometer = (
            round(odometer_km * 0.621371)
            if isinstance(odometer_km, (int, float))
            else None
        )

        # Tire pressure
        tire_warning = (
            _deep_get(alert_info, "TirePressureWarning.Warning", False)
        )

        # Low fuel
        low_fuel = _deep_get(alert_info, "FuelWarning", False)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": battery_preconditioning,
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {"ac": charge_limit_ac, "dc": charge_limit_dc},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": _bool_to_int(
                    _deep_get(door_open, "DrFrontLeft", False)
                ),
                "front_right": _bool_to_int(
                    _deep_get(door_open, "DrFrontRight", False)
                ),
                "back_left": _bool_to_int(
                    _deep_get(door_open, "DrRearLeft", False)
                ),
                "back_right": _bool_to_int(
                    _deep_get(door_open, "DrRearRight", False)
                ),
                "trunk": _bool_to_int(
                    _deep_get(door_open, "Trunk", False)
                ),
                "hood": _bool_to_int(
                    _deep_get(door_open, "Hood", False)
                ),
            },
            "engine_on": engine_on,
            "climate_on": _deep_get(
                remote_info, "HVACInfo.InCarTemp"
            ) is not None and engine_on,
            "climate_temp": _deep_get(remote_info, "HVACInfo.InCarTemp"),
            "defrost_on": _deep_get(
                remote_info, "HVACInfo.FrontDefroster", False
            ),
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": _deep_get(
                remote_info, "BatteryInfo.SOC"
            ),
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel,
            "last_synced": _deep_get(remote_info, "OccurrenceDate"),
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


def _bool_to_int(value) -> int:
    """Convert a boolean-like value to 0/1 for door status."""
    if value is None:
        return 0
    return 1 if value else 0
