"""CUPRA / SEAT Connect provider — wraps CupraClient into VehicleProvider."""

import asyncio

from .client import CupraClient
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class CupraProvider(VehicleProvider):
    """VehicleProvider implementation for CUPRA / SEAT Connect."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = CupraClient(
            username=username,
            password=password,
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "cupra"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # CUPRA does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            await self._client.login()
            self._authenticated = True
            self._login_error = None
            logger.info("CUPRA authentication successful")
            return True
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("CUPRA authentication failed: %s", e)
            raise AuthError(f"CUPRA authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # CUPRA does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            result = await self._client.refresh_session()
            if result:
                self._authenticated = True
                logger.info("CUPRA session refreshed")
            else:
                self._authenticated = False
                self._login_error = "Session refresh failed"
            return result
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("CUPRA session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        self._authenticated = False
        self._client._access_token = None
        self._client._token_expiry = 0

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        raw = await self._client.get_vehicles()
        vehicles = []
        for v in raw:
            vin = v.get("vin") or v.get("VIN", "")
            name = (
                v.get("nickname")
                or v.get("name")
                or v.get("modelName", "")
            )
            model = v.get("modelName") or v.get("model", "")
            year = v.get("modelYear") or v.get("year", "")
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name or f"CUPRA {model}",
                    model=model,
                    year=str(year),
                    provider_type="cupra",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            status = await self._client.get_vehicle_status(vehicle_id)
            # Fetch parking position separately
            try:
                position = await self._client.get_vehicle_position(vehicle_id)
            except Exception:
                position = {}
            return self._parse_status(status, position)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to get CUPRA vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.request_vehicle_data_sync(vehicle_id)
            logger.info("Requested CUPRA vehicle data refresh for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to refresh CUPRA vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.lock(vehicle_id)
            logger.info("CUPRA lock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("CUPRA unlock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.start_climate(vehicle_id, temp=temp, defrost=defrost)
            logger.info(
                "CUPRA climate start sent for %s (temp=%d F)", vehicle_id, temp
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("CUPRA climate stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.start_charge(vehicle_id)
            logger.info("CUPRA charge start sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("CUPRA charge stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"CUPRA stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            await self._client.set_charge_limits(
                vehicle_id, ac_limit=ac, dc_limit=dc
            )
            logger.info(
                "CUPRA charge limits set for %s (ac=%d, dc=%d)",
                vehicle_id, ac, dc,
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"CUPRA set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        if not self._authenticated:
            raise AuthError("Not authenticated with CUPRA")

        try:
            return await self._client.check_action_status(vehicle_id)
        except Exception as e:
            logger.warning("CUPRA action status check failed: %s", e)
            return False

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (cupra)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("CUPRA scheduled refresh succeeded")
                else:
                    logger.warning(
                        "CUPRA scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("CUPRA scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── CUPRA-Specific Status Parsing ──────────────────────────────

    @staticmethod
    def _parse_status(status: dict, position: dict) -> dict:
        """Parse CUPRA/VW Group vehicle status into a normalized status dict.

        The VW Group API nests status data under various sub-objects:
        - vehicle_status or vehicleStatus
        - charging or chargingStatus
        - climatisation or climatisationStatus
        - etc.
        """
        # The status may be nested under different keys
        vs = status.get("vehicleStatus", status.get("vehicle_status", status))

        # Battery / EV status
        ev = vs.get("batteryStatus", vs.get("chargingStatus", {}))
        battery_percent = _safe_int(
            ev.get("currentSOC_pct")
            or ev.get("stateOfCharge")
            or ev.get("batteryLevel")
        )

        charging_state = (
            ev.get("chargingState", "")
            or ev.get("chargeState", "")
        )
        is_charging = str(charging_state).upper() in (
            "CHARGING", "CHARGE_PURPOSE_CHARGING",
        )
        plug_state = ev.get("plugState", ev.get("plugStatus", ""))
        is_plugged_in = str(plug_state).upper() in (
            "CONNECTED", "PLUGGED", "LOCKED",
        )

        # Charge time remaining (minutes)
        charge_remaining = _safe_int(
            ev.get("remainingChargingTimeToComplete_min")
            or ev.get("remainingChargingTime")
        )

        # Range
        ev_range_km = _safe_float(
            ev.get("cruisingRangeElectric_km")
            or ev.get("electricRange")
            or ev.get("rangeElectric")
        )
        fuel_range_km = _safe_float(
            vs.get("fuelRange_km")
            or vs.get("rangeGasoline")
            or vs.get("fuelRange")
        )
        ev_range_miles = _km_to_miles(ev_range_km)
        fuel_range_miles = _km_to_miles(fuel_range_km)
        total_range_miles = None
        if ev_range_miles is not None and fuel_range_miles is not None:
            total_range_miles = round(ev_range_miles + fuel_range_miles, 1)
        elif ev_range_miles is not None:
            total_range_miles = ev_range_miles
        elif fuel_range_miles is not None:
            total_range_miles = fuel_range_miles

        # Charge limits
        charge_settings = vs.get("chargeSettings", vs.get("chargingSettings", {}))
        ac_limit = _safe_int(
            charge_settings.get("targetSOC_pct")
            or charge_settings.get("maxChargeCurrentAC")
            or ev.get("targetSOC_pct")
        )
        dc_limit = _safe_int(charge_settings.get("targetSOC_pct_dc")) or ac_limit

        # Doors
        doors_data = vs.get("doorStatus", vs.get("doors", {}))
        if isinstance(doors_data, dict):
            doors = {
                "front_left": _door_state(
                    doors_data.get("frontLeft") or doors_data.get("doorFrontLeftOpen")
                ),
                "front_right": _door_state(
                    doors_data.get("frontRight") or doors_data.get("doorFrontRightOpen")
                ),
                "back_left": _door_state(
                    doors_data.get("rearLeft") or doors_data.get("doorRearLeftOpen")
                ),
                "back_right": _door_state(
                    doors_data.get("rearRight") or doors_data.get("doorRearRightOpen")
                ),
                "trunk": _door_state(
                    doors_data.get("trunk") or doors_data.get("trunkOpen")
                ),
                "hood": _door_state(
                    doors_data.get("hood") or doors_data.get("hoodOpen")
                ),
            }
        else:
            doors = {
                "front_left": 0, "front_right": 0,
                "back_left": 0, "back_right": 0,
                "trunk": 0, "hood": 0,
            }

        # Lock status
        lock_data = vs.get("lockStatus", vs.get("doorLockStatus", {}))
        if isinstance(lock_data, dict):
            lock_state = lock_data.get("lockState", lock_data.get("overallStatus", ""))
            doors_locked = str(lock_state).upper() in ("LOCKED", "SAFE", "CLOSED")
        elif isinstance(lock_data, str):
            doors_locked = lock_data.upper() in ("LOCKED", "SAFE", "CLOSED")
        else:
            doors_locked = False

        # Climate
        climate = vs.get("climatisationStatus", vs.get("climatisation", {}))
        climate_state = climate.get("climatisationState", climate.get("status", ""))
        climate_on = str(climate_state).upper() in ("ON", "HEATING", "COOLING", "VENTILATION")

        # Target temperature (VW Group uses deci-Celsius, e.g., 215 = 21.5C)
        target_temp_raw = climate.get("targetTemperature", climate.get("targetTemperature_C"))
        climate_temp = None
        if target_temp_raw is not None:
            temp_c = _safe_float(target_temp_raw)
            if temp_c is not None:
                # If value > 100, it is in deci-Celsius
                if temp_c > 100:
                    temp_c = temp_c / 10.0
                # Convert Celsius to Fahrenheit
                climate_temp = round(temp_c * 9 / 5 + 32)

        # Location (from parking position endpoint)
        location = {"lat": None, "lon": None}
        if position:
            location["lat"] = position.get("lat") or position.get("latitude")
            location["lon"] = position.get("lng") or position.get("longitude") or position.get("lon")

        # Odometer
        odometer_km = _safe_float(
            vs.get("odometer_km") or vs.get("odometer") or vs.get("mileage")
        )
        odometer = round(odometer_km * 0.621371) if odometer_km else None

        # Engine
        engine_status = vs.get("engineStatus", "")
        engine_on = str(engine_status).upper() in ("ON", "RUNNING")

        # Tire pressure
        tire_data = vs.get("tirePressure", vs.get("tyreStatus", {}))
        tire_warning = False
        if isinstance(tire_data, dict):
            for key, val in tire_data.items():
                if isinstance(val, dict) and val.get("warning"):
                    tire_warning = True
                    break
                if isinstance(val, str) and val.upper() in ("WARNING", "LOW", "CRITICAL"):
                    tire_warning = True
                    break

        # 12V battery
        battery_12v = _safe_int(
            vs.get("batteryVoltage") or vs.get("battery12v")
        )

        # Low fuel
        fuel_level = _safe_int(vs.get("fuelLevel") or vs.get("fuelLevel_pct"))
        low_fuel = fuel_level is not None and fuel_level < 10

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": False,
            "location": location,
            "odometer": odometer,
            "battery_12v_percent": battery_12v,
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel,
            "last_synced": vs.get("carCapturedTimestamp") or vs.get("lastUpdated"),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_int(value, default=None) -> int | None:
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _safe_float(value, default=None) -> float | None:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _km_to_miles(km_value) -> float | None:
    """Convert km to miles."""
    if km_value is None:
        return None
    return round(km_value * 0.621371, 1)


def _door_state(value) -> int:
    """Convert a door status value to 0 (closed) or 1 (open)."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return 1 if value else 0
    s = str(value).upper()
    return 1 if s in ("OPEN", "1", "TRUE", "YES") else 0
