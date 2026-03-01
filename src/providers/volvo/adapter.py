"""Volvo provider -- wraps VolvoClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import VolvoClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class VolvoProvider(VehicleProvider):
    """VehicleProvider implementation for Volvo Cars (AAOS platform)."""

    def __init__(
        self,
        username: str,
        password: str,
        vcc_api_key: str,
    ):
        self._client = VolvoClient(
            username=username, password=password, vcc_api_key=vcc_api_key
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "volvo"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Volvo does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            await self._client.authenticate()
            self._authenticated = True
            self._login_error = None
            logger.info("Volvo authentication successful")
            return True
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Volvo authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Volvo authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # Volvo does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("Volvo session refreshed")
                return True
            return await self.authenticate()
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Volvo session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        self._authenticated = False
        self._login_error = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        try:
            raw = await self._client.get_vehicles()
        except Exception as e:
            raise VehicleApiError(f"Volvo failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("id", ""))
            name = v.get("description", v.get("nickname", vin))
            model = v.get("modelName", v.get("descriptions", {}).get("model", "Volvo"))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="volvo",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            raw = await self._client.get_vehicle_status(vehicle_id)
            return self._parse_status(raw)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            await self._client.request_refresh(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo unlock failed: {e}") from e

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
        try:
            await self._client.start_climatization(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_climatization(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charging(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charging(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            await self._client.set_charge_limit(vehicle_id, limit_percent=ac)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Volvo set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        try:
            return await self._client.check_command_status(vehicle_id)
        except Exception:
            return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (volvo)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Volvo scheduled refresh succeeded")
                else:
                    logger.warning("Volvo scheduled refresh failed")
            except Exception as e:
                logger.error("Volvo scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Volvo multi-endpoint status into a normalized dict."""
        doors_data = raw.get("doors", {})
        diag_data = raw.get("diagnostics", {})
        odo_data = raw.get("odometer", {})
        warnings_data = raw.get("warnings", {})
        recharge_data = raw.get("recharge", {})

        # Recharge / battery status
        recharge = recharge_data.get("data", recharge_data)
        battery_level = _data_value(recharge, "batteryChargeLevel", "batteryLevel")
        battery_percent = _safe_int(battery_level)

        charging_status = _data_value(recharge, "chargingSystemStatus", "chargingStatus")
        is_charging = str(charging_status).upper() in (
            "CHARGING", "STARTED", "ACTIVE"
        ) if charging_status else False

        connection_status = _data_value(recharge, "chargingConnectionStatus", "connectionStatus")
        is_plugged_in = str(connection_status).upper() in (
            "CONNECTED", "PLUGGED_IN", "VEHICLE_PLUGGED_IN_AC", "VEHICLE_PLUGGED_IN_DC"
        ) if connection_status else False

        # Range (km -> miles)
        ev_range_km = _safe_float(_data_value(recharge, "electricRange", "electricalRange"))
        ev_range = round(ev_range_km * 0.621371, 1) if ev_range_km is not None else None

        # Estimated charging time
        charge_minutes = _safe_float(_data_value(recharge, "estimatedChargingTime", "chargingTimeRemaining"))

        # Fuel range from diagnostics
        diag = diag_data.get("data", diag_data)
        fuel_range_km = _safe_float(_data_value(diag, "fuelRange"))
        fuel_range = round(fuel_range_km * 0.621371, 1) if fuel_range_km is not None else None

        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Doors
        doors_info = doors_data.get("data", doors_data)
        front_left = _door_open_value(doors_info, "frontLeftDoor")
        front_right = _door_open_value(doors_info, "frontRightDoor")
        back_left = _door_open_value(doors_info, "rearLeftDoor")
        back_right = _door_open_value(doors_info, "rearRightDoor")
        trunk = _door_open_value(doors_info, "tailgate", "trunk")
        hood = _door_open_value(doors_info, "hood", "bonnet")

        # Lock status
        central_lock = _data_value(doors_info, "centralLock", "lockStatus")
        doors_locked = str(central_lock).upper() in ("LOCKED", "LOCK") if central_lock else None

        # Engine status
        engine_status = _data_value(diag, "engineStatus")
        engine_on = str(engine_status).upper() in ("RUNNING", "ON") if engine_status else False

        # Odometer (km -> miles)
        odo_info = odo_data.get("data", odo_data)
        odo_km = _safe_float(_data_value(odo_info, "odometer"))
        odometer = round(odo_km * 0.621371, 1) if odo_km is not None else None

        # Warnings
        warn_info = warnings_data.get("data", warnings_data)
        tire_warning = _data_value(warn_info, "tyrePressureWarning") is not None
        low_fuel = _data_value(warn_info, "lowFuelWarning") is not None

        # Timestamp
        last_synced = None
        for container in [recharge_data, doors_data, diag_data, odo_data]:
            ts = container.get("timestamp", container.get("data", {}).get("timestamp"))
            if ts:
                last_synced = str(ts)
                break

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": int(charge_minutes) if charge_minutes else None,
            "charge_limits": {"ac": None, "dc": None},
            "ev_range_miles": ev_range,
            "fuel_range_miles": fuel_range,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": front_left,
                "front_right": front_right,
                "back_left": back_left,
                "back_right": back_right,
                "trunk": trunk,
                "hood": hood,
            },
            "engine_on": engine_on,
            "climate_on": False,
            "climate_temp": None,
            "defrost_on": False,
            "location": {"lat": None, "lon": None},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel,
            "last_synced": last_synced,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _safe_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None


def _data_value(data: dict, *keys: str):
    """Try multiple keys to find a value in Volvo's data structure.

    Volvo API returns data in nested structures like:
    {"key": {"value": "X", "unit": "Y", "timestamp": "Z"}}
    """
    for key in keys:
        val = data.get(key)
        if val is not None:
            if isinstance(val, dict):
                return val.get("value", val)
            return val
    return None


def _door_open_value(data: dict, *keys: str) -> int:
    """Get door open/close status: 0=closed, 1=open."""
    val = _data_value(data, *keys)
    if val is None:
        return 0
    if isinstance(val, dict):
        val = val.get("value", val.get("status"))
    return 1 if str(val).upper() in ("OPEN", "AJAR", "TRUE") else 0
