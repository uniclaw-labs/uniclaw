"""Toyota provider -- wraps ToyotaClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import ToyotaClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class ToyotaProvider(VehicleProvider):
    """VehicleProvider implementation for Toyota Connected Services."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "NA",
    ):
        self._client = ToyotaClient(
            username=username, password=password, region=region
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "toyota"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Toyota does not use OTP in this flow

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
            logger.info("Toyota authentication successful")
            return True
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Toyota authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Toyota authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # Toyota does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("Toyota session refreshed")
                return True
            return await self.authenticate()
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Toyota session refresh failed: %s", e)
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
            raise VehicleApiError(f"Toyota failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("VIN", ""))
            name = v.get("nickName", v.get("alias", v.get("vehicleName", vin)))
            model = v.get("modelName", v.get("model", "Toyota"))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="toyota",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            raw = await self._client.get_full_status(vehicle_id)
            return self._parse_status(raw)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            await self._client.request_refresh(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota unlock failed: {e}") from e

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
                duration_minutes=duration or 10,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_climate(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            await self._client.set_charge_schedule(
                vehicle_id, ac_limit=ac, dc_limit=dc
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Toyota set charge limits failed: {e}") from e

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
            logger.info("Running scheduled session refresh (toyota)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Toyota scheduled refresh succeeded")
                else:
                    logger.warning("Toyota scheduled refresh failed")
            except Exception as e:
                logger.error("Toyota scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Toyota multi-endpoint status into a normalized dict."""
        status_data = raw.get("status", {})
        location_data = raw.get("location", {})
        health_data = raw.get("health", {})

        # The status payload may be nested
        vs = status_data.get("vehicleStatus", status_data.get("payload", status_data))

        # Battery / EV
        ev = vs.get("electricVehicle", vs.get("evStatus", {}))
        battery_percent = _safe_int(
            ev.get("batteryLevel", ev.get("soc", ev.get("chargeLevel")))
        )

        charging_status = ev.get("chargingStatus", ev.get("chargeStatus", ""))
        is_charging = str(charging_status).upper() in (
            "CHARGING", "ACTIVE", "IN_PROGRESS"
        )

        plug_status = ev.get("plugStatus", ev.get("connectorStatus", ""))
        is_plugged_in = str(plug_status).upper() in (
            "CONNECTED", "PLUGGED_IN", "ATTACHED"
        )

        # Range
        ev_range_data = ev.get("cruisingRange", ev.get("evRange", {}))
        ev_range_km = _safe_float(
            ev_range_data.get("value") if isinstance(ev_range_data, dict) else ev_range_data
        )
        ev_range = round(ev_range_km * 0.621371, 1) if ev_range_km is not None else None

        fuel_data = vs.get("fuel", vs.get("fuelStatus", {}))
        fuel_range_km = _safe_float(
            fuel_data.get("cruisingRange", fuel_data.get("fuelRange", fuel_data.get("distanceToEmpty")))
        )
        if isinstance(fuel_range_km, dict):
            fuel_range_km = _safe_float(fuel_range_km.get("value"))
        fuel_range = round(fuel_range_km * 0.621371, 1) if fuel_range_km is not None else None

        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Charge time
        charge_minutes = _safe_int(
            ev.get("remainingChargeTime", ev.get("chargeTimeRemaining"))
        )

        # Charge limits
        ac_limit = _safe_int(ev.get("acTargetPercent", ev.get("chargeTargetAC")))
        dc_limit = _safe_int(ev.get("dcTargetPercent", ev.get("chargeTargetDC")))

        # Doors
        door_data = vs.get("doors", vs.get("doorStatus", {}))
        lock_status = vs.get("lockStatus", door_data.get("overallLockStatus", ""))
        doors_locked = str(lock_status).upper() in ("LOCKED", "ALL_LOCKED") if lock_status else None

        doors = {
            "front_left": _door_val(door_data, "driverDoor", "frontLeftDoor"),
            "front_right": _door_val(door_data, "passengerDoor", "frontRightDoor"),
            "back_left": _door_val(door_data, "rearLeftDoor", "backLeftDoor"),
            "back_right": _door_val(door_data, "rearRightDoor", "backRightDoor"),
            "trunk": _door_val(door_data, "trunk", "tailgate"),
            "hood": _door_val(door_data, "hood", "bonnet"),
        }

        # Engine
        engine = vs.get("engineStatus", vs.get("engine", ""))
        engine_on = str(engine).upper() in ("RUNNING", "ON") if engine else False

        # Climate
        climate = vs.get("climateStatus", vs.get("hvac", {}))
        climate_on = False
        climate_temp = None
        if isinstance(climate, dict):
            climate_on = climate.get("active", False)
            climate_temp = climate.get("temperature", climate.get("setTemperature"))
        elif climate:
            climate_on = str(climate).upper() in ("ON", "ACTIVE")

        # Location
        loc = location_data.get("location", location_data)
        lat = _safe_float(loc.get("latitude", loc.get("lat")))
        lon = _safe_float(loc.get("longitude", loc.get("lng", loc.get("lon"))))

        # Odometer (km -> miles)
        odo_data = vs.get("odometer", {})
        odo_km = _safe_float(
            odo_data.get("value") if isinstance(odo_data, dict) else odo_data
        )
        odometer = round(odo_km * 0.621371, 1) if odo_km is not None else None

        # Tire pressure
        tires = vs.get("tirePressure", vs.get("tireStatus", {}))
        tire_warning = False
        if isinstance(tires, dict):
            for key, val in tires.items():
                if isinstance(val, dict) and val.get("warning"):
                    tire_warning = True
                    break

        # Fuel level
        fuel_level = _safe_float(fuel_data.get("fuelLevel", fuel_data.get("level")))
        low_fuel = fuel_level is not None and fuel_level < 10

        # 12v battery
        battery_12v = _safe_float(vs.get("battery12v", vs.get("auxBattery", {}).get("level")))

        # Timestamp
        last_synced = vs.get("lastUpdated", vs.get("timestamp", status_data.get("timestamp")))

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range,
            "fuel_range_miles": fuel_range,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": False,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": int(battery_12v) if battery_12v is not None else None,
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel,
            "last_synced": str(last_synced) if last_synced else None,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_float(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _safe_int(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None


def _door_val(data: dict, *keys: str) -> int:
    """Get door open/close status: 0=closed, 1=open."""
    for key in keys:
        val = data.get(key)
        if val is not None:
            if isinstance(val, dict):
                val = val.get("status", val.get("value"))
            return 1 if str(val).upper() in ("OPEN", "AJAR", "TRUE") else 0
    return 0
