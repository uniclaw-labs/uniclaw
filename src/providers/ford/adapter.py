"""Ford provider -- wraps FordPassClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import FordPassClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class FordProvider(VehicleProvider):
    """VehicleProvider implementation for Ford (FordPass)."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = FordPassClient(username=username, password=password)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "ford"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Ford does not use OTP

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
            logger.info("Ford authentication successful")
            return True
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Ford authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Ford authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # Ford does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("Ford session refreshed")
                return True
            # Fall back to full re-auth
            return await self.authenticate()
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Ford session refresh failed: %s", e)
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
            raise VehicleApiError(f"Ford failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("VIN", ""))
            name = v.get("nickName", v.get("vehicleName", vin))
            model = v.get("modelName", v.get("model", "Ford"))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="ford",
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
            raise VehicleApiError(f"Ford failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            await self._client.request_refresh(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford unlock failed: {e}") from e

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
            await self._client.start_climate(
                vin=vehicle_id,
                temp_f=temp,
                defrost=defrost,
                heated_steering=steering_wheel_heat > 0,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_climate(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            await self._client.set_charge_limits(vehicle_id, ac_limit=ac, dc_limit=dc)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Ford set charge limits failed: {e}") from e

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
            logger.info("Running scheduled session refresh (ford)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Ford scheduled refresh succeeded")
                else:
                    logger.warning("Ford scheduled refresh failed")
            except Exception as e:
                logger.error("Ford scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Ford's vehicle status into a normalized dict."""
        vs = raw.get("vehiclestatus", raw.get("vehicleStatus", raw))

        # Battery / EV info
        battery = vs.get("battery", {})
        ev = vs.get("elVehDTE", vs.get("electricVehicle", {}))
        battery_percent = (
            battery.get("batteryHealth", {}).get("value")
            or ev.get("chargeLevel", {}).get("value")
            or _safe_get(vs, "batteryFillLevel", "value")
        )
        if battery_percent is not None:
            try:
                battery_percent = int(float(battery_percent))
            except (ValueError, TypeError):
                battery_percent = None

        charging_status = _safe_get(vs, "chargingStatus", "value")
        is_charging = charging_status in ("ChargingAC", "ChargingDC", "Charging") if charging_status else False

        plug_status = _safe_get(vs, "plugStatus", "value")
        is_plugged_in = plug_status == "Connected" if plug_status else False

        # Ranges
        ev_range = _safe_float(_safe_get(vs, "elVehDTE", "value"))
        fuel_range = _safe_float(_safe_get(vs, "fuel", "distanceToEmpty"))
        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Doors
        door_status = vs.get("doorStatus", vs.get("doors", {}))
        doors_locked_raw = _safe_get(vs, "lockStatus", "value")
        doors_locked = doors_locked_raw == "LOCKED" if doors_locked_raw else None

        doors = {
            "front_left": _door_open(_safe_get(door_status, "driverDoor", "value")),
            "front_right": _door_open(_safe_get(door_status, "passengerDoor", "value")),
            "back_left": _door_open(_safe_get(door_status, "leftRearDoor", "value")),
            "back_right": _door_open(_safe_get(door_status, "rightRearDoor", "value")),
            "trunk": _door_open(_safe_get(door_status, "tailgate", "value")),
            "hood": _door_open(_safe_get(door_status, "hood", "value")),
        }

        # Engine / ignition
        ignition = _safe_get(vs, "ignitionStatus", "value")
        engine_on = ignition in ("Run", "On", "START") if ignition else False

        # Climate
        remote_start = vs.get("remoteStartStatus", {})
        climate_on = remote_start.get("value", 0) == 1 if remote_start else False
        climate_temp = _safe_get(remote_start, "remoteStartTemperature", "value")

        # Location
        gps = vs.get("gps", {})
        location = {
            "lat": _safe_float(gps.get("latitude")),
            "lon": _safe_float(gps.get("longitude")),
        }

        # Odometer
        odometer = _safe_float(_safe_get(vs, "odometer", "value"))

        # Tire pressure
        tire_pressure = vs.get("tirePressure", vs.get("TPMS", {}))
        tire_warning = False
        if tire_pressure:
            for key in tire_pressure:
                val = tire_pressure[key]
                if isinstance(val, dict) and val.get("value") == "Alert":
                    tire_warning = True
                    break

        # Low fuel
        fuel = vs.get("fuel", {})
        low_fuel = _safe_get(fuel, "fuelLevel") is not None and _safe_float(_safe_get(fuel, "fuelLevel")) is not None
        fuel_level = _safe_float(_safe_get(fuel, "fuelLevel"))
        low_fuel_light = fuel_level is not None and fuel_level < 10

        # Battery 12v
        battery_12v = _safe_float(_safe_get(battery, "batteryStatusActual", "value"))

        # Charge remaining time
        charge_minutes = _safe_float(_safe_get(vs, "chargeEndTime", "value"))

        # Charge limits
        charge_target = _safe_float(_safe_get(ev, "chargeTarget", "value"))

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": int(charge_minutes) if charge_minutes else None,
            "charge_limits": {
                "ac": int(charge_target) if charge_target else None,
                "dc": int(charge_target) if charge_target else None,
            },
            "ev_range_miles": ev_range,
            "fuel_range_miles": fuel_range,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": False,
            "location": location,
            "odometer": odometer,
            "battery_12v_percent": int(battery_12v) if battery_12v else None,
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel_light,
            "last_synced": vs.get("lastRefresh", vs.get("serverTime")),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_get(data: dict, *keys):
    """Safely traverse nested dicts."""
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return None
        if data is None:
            return None
    return data


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _door_open(value) -> int:
    """Convert Ford door status string to 0 (closed) / 1 (open)."""
    if value is None:
        return 0
    return 1 if str(value).upper() in ("OPEN", "AJAR") else 0
