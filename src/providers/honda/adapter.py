"""Honda Connect provider — wraps HondaClient into VehicleProvider."""

import asyncio

from .client import HondaClient
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class HondaProvider(VehicleProvider):
    """VehicleProvider implementation for Honda Connect / HondaLink."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "NA",
    ):
        self._client = HondaClient(
            username=username,
            password=password,
            region=region,
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "honda"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Honda Connect does not use OTP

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
            logger.info("Honda authentication successful")
            return True
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Honda authentication failed: %s", e)
            raise AuthError(f"Honda authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Honda Connect does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            result = await self._client.refresh_session()
            if result:
                self._authenticated = True
                logger.info("Honda session refreshed")
            else:
                self._authenticated = False
                self._login_error = "Session refresh failed"
            return result
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Honda session refresh failed: %s", e)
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
            "region": self._client.region,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        raw = await self._client.get_vehicles()
        vehicles = []
        for v in raw:
            vin = v.get("vin") or v.get("VIN", "")
            name = v.get("nickName") or v.get("nickname") or v.get("modelName", "")
            model = v.get("modelName") or v.get("model", "")
            year = v.get("modelYear") or v.get("year", "")
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name or f"Honda {model}",
                    model=model,
                    year=str(year),
                    provider_type="honda",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            raw = await self._client.get_vehicle_status(vehicle_id)
            return self._parse_status(raw)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to get Honda vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.request_vehicle_data_sync(vehicle_id)
            logger.info("Requested Honda vehicle data refresh for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to refresh Honda vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.lock(vehicle_id)
            logger.info("Honda lock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("Honda unlock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.start_climate(
                vehicle_id, temp=temp, defrost=defrost
            )
            logger.info(
                "Honda climate start sent for %s (temp=%d F)", vehicle_id, temp
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("Honda climate stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.start_charge(vehicle_id)
            logger.info("Honda charge start sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("Honda charge stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            await self._client.set_charge_limits(vehicle_id, ac_limit=ac, dc_limit=dc)
            logger.info(
                "Honda charge limits set for %s (ac=%d, dc=%d)",
                vehicle_id, ac, dc,
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Honda set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        if not self._authenticated:
            raise AuthError("Not authenticated with Honda Connect")

        try:
            return await self._client.check_action_status(vehicle_id)
        except Exception as e:
            logger.warning("Honda action status check failed: %s", e)
            return False

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (honda)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Honda scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Honda scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Honda scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Honda-Specific Status Parsing ──────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Honda vehicle status into a normalized status dict."""
        # Honda status may be nested under different keys depending on region
        status = raw.get("status", raw)
        ev = status.get("evStatus", status.get("electricStatus", {}))
        doors_data = status.get("doorStatus", status.get("doors", {}))
        location = status.get("location", status.get("vehicleLocation", {}))
        climate = status.get("climateStatus", status.get("climate", {}))

        # Battery / charge info
        battery_percent = (
            ev.get("batteryLevel")
            or ev.get("batteryPercent")
            or ev.get("soc")
            or status.get("batteryLevel")
        )

        is_charging = _str_bool(
            ev.get("chargingStatus") or ev.get("isCharging"),
            ["CHARGING", "true", "True", "1"],
        )
        is_plugged_in = _str_bool(
            ev.get("plugStatus") or ev.get("isPluggedIn"),
            ["CONNECTED", "PLUGGED_IN", "true", "True", "1"],
        )

        # Charge time remaining
        charge_remaining = ev.get("remainingChargeTime") or ev.get(
            "chargeTimeRemaining"
        )
        if isinstance(charge_remaining, dict):
            charge_remaining = (
                _safe_int(charge_remaining.get("hours", 0)) * 60
                + _safe_int(charge_remaining.get("minutes", 0))
            )

        # Range
        ev_range_km = ev.get("rangeElectric") or ev.get("evRange")
        fuel_range_km = status.get("fuelRange") or status.get("rangeFuel")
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
        ac_limit = ev.get("chargeLimit") or ev.get("targetSoc")
        dc_limit = ev.get("dcChargeLimit") or ac_limit

        # Doors
        doors_locked = _str_bool(
            status.get("doorLockStatus") or doors_data.get("locked"),
            ["LOCKED", "ALL_LOCKED", "true", "True", "1"],
        )

        # Door open/closed states (1=open, 0=closed)
        doors = {
            "front_left": _door_state(doors_data.get("frontLeft") or doors_data.get("driverDoor")),
            "front_right": _door_state(doors_data.get("frontRight") or doors_data.get("passengerDoor")),
            "back_left": _door_state(doors_data.get("rearLeft") or doors_data.get("rearLeftDoor")),
            "back_right": _door_state(doors_data.get("rearRight") or doors_data.get("rearRightDoor")),
            "trunk": _door_state(doors_data.get("trunk") or doors_data.get("tailgate")),
            "hood": _door_state(doors_data.get("hood") or doors_data.get("bonnet")),
        }

        # Location
        loc = {"lat": None, "lon": None}
        if isinstance(location, dict):
            loc["lat"] = location.get("latitude") or location.get("lat")
            loc["lon"] = location.get("longitude") or location.get("lon")

        # Odometer
        odometer_km = status.get("odometer") or status.get("mileage")
        odometer = _km_to_miles(odometer_km)
        if odometer is not None:
            odometer = round(odometer)

        return {
            "battery_percent": _safe_int(battery_percent),
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": _str_bool(
                ev.get("batteryPreconditioning"),
                ["true", "True", "1", "ON"],
            ),
            "charge_remaining_minutes": _safe_int(charge_remaining),
            "charge_limits": {
                "ac": _safe_int(ac_limit),
                "dc": _safe_int(dc_limit),
            },
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": _str_bool(
                status.get("engineStatus") or status.get("engineOn"),
                ["RUNNING", "ON", "true", "True", "1"],
            ),
            "climate_on": _str_bool(
                climate.get("status") or climate.get("climateOn"),
                ["ON", "RUNNING", "true", "True", "1"],
            ),
            "climate_temp": _safe_int(
                climate.get("targetTemperature") or climate.get("setTemp")
            ),
            "defrost_on": _str_bool(
                climate.get("defrost") or climate.get("defrostOn"),
                ["ON", "true", "True", "1"],
            ),
            "location": loc,
            "odometer": odometer,
            "battery_12v_percent": _safe_int(
                status.get("battery12vLevel") or status.get("auxiliaryBattery")
            ),
            "tire_pressure_warning": _str_bool(
                status.get("tirePressureWarning"),
                ["true", "True", "1", "WARNING"],
            ),
            "low_fuel_light": _str_bool(
                status.get("lowFuelLight") or status.get("fuelWarning"),
                ["true", "True", "1", "ON"],
            ),
            "last_synced": status.get("lastUpdated") or status.get("timestamp"),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _deep_get(data: dict, path: str, default=None):
    """Safely traverse nested dicts."""
    if data is None:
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
    val = _safe_float(km_value)
    if val is None:
        return None
    return round(val * 0.621371, 1)


def _str_bool(value, true_values: list[str]) -> bool:
    """Convert various string/bool/int values to a boolean."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value) in true_values


def _door_state(value) -> int:
    """Convert a door status value to 0 (closed) or 1 (open)."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return 1 if value else 0
    s = str(value).upper()
    return 1 if s in ("OPEN", "1", "TRUE") else 0
