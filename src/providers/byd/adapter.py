"""BYD vehicle provider — wraps BydClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider
from .client import BydClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class BydProvider(VehicleProvider):
    """VehicleProvider implementation for BYD vehicles."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = BydClient(username=username, password=password)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "byd"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # BYD uses username/password — no OTP flow

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            success = await self._client.authenticate()
            if success:
                self._authenticated = True
                self._login_error = None
                logger.info("BYD authentication successful")
                return True
            self._login_error = "Authentication returned False"
            return False
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("BYD authentication failed: %s", e)
            raise AuthError(f"BYD authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # BYD does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            success = await self._client.refresh_session()
            if success:
                self._authenticated = True
                logger.info("BYD session refreshed")
                return True
            self._authenticated = False
            self._login_error = "Session refresh failed"
            logger.warning("BYD session refresh failed")
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("BYD session refresh error: %s", e)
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
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            raw = await self._client.get_vehicles()
        except Exception as e:
            raise VehicleApiError(f"BYD failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vid = v.get("vin", v.get("vehicleId", v.get("id", "")))
            name = v.get("nickname", v.get("name", "BYD Vehicle"))
            model = v.get("model", v.get("modelName", v.get("series", "")))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=str(vid),
                    name=name,
                    model=model,
                    year=year,
                    provider_type="byd",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            status = await self._client.get_vehicle_status(vehicle_id)
            location = {}
            charging = {}
            try:
                location = await self._client.get_vehicle_location(vehicle_id)
            except Exception as e:
                logger.debug("BYD location unavailable: %s", e)
            try:
                charging = await self._client.get_vehicle_charging(vehicle_id)
            except Exception as e:
                logger.debug("BYD charging status unavailable: %s", e)
            return self._parse_status(status, location, charging)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            raise VehicleApiError(
                f"BYD failed to get vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.refresh_vehicle_data(vehicle_id)
            logger.info("BYD refresh requested for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"BYD failed to refresh vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.lock(vehicle_id)
            logger.info("BYD lock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.unlock(vehicle_id)
            logger.info("BYD unlock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.start_climate(
                vehicle_id=vehicle_id,
                temp_f=temp,
                defrost=defrost,
            )
            logger.info("BYD climate start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("BYD climate stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.start_charge(vehicle_id)
            logger.info("BYD charge start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("BYD charge stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"BYD stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with BYD")
        try:
            await self._client.set_charge_limits(
                vehicle_id=vehicle_id, ac_limit=ac, dc_limit=dc
            )
            logger.info(
                "BYD charge limits set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except Exception as e:
            raise VehicleApiError(
                f"BYD set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        try:
            return await self._client.check_action_status(vehicle_id)
        except Exception:
            return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (byd)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("BYD scheduled refresh succeeded")
                else:
                    logger.warning(
                        "BYD scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("BYD scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()
        logger.info("BYD provider closed")

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(status: dict, location: dict, charging: dict) -> dict:
        """Parse BYD API responses into normalized status dict.

        BYD vehicles are EV-focused (pure EV or PHEV), so fuel fields
        are included but may be None for pure EVs.
        """
        # Battery / SOC
        battery_pct = (
            status.get("soc")
            or status.get("batteryLevel")
            or status.get("battery_percent")
        )

        # Charging state
        charge_data = charging or status.get("charging", {})
        charge_state = str(
            charge_data.get("status", charge_data.get("chargingStatus", ""))
        ).lower()
        is_charging = charge_state in ("charging", "active", "fast_charging")
        plug_state = str(
            charge_data.get("plugState", charge_data.get("connectorStatus", ""))
        ).lower()
        is_plugged = plug_state in ("connected", "plugged", "locked")

        charge_minutes = charge_data.get(
            "remainingTime", charge_data.get("estimatedTime")
        )

        # Range
        ev_range_km = status.get("evRange", status.get("electricRange"))
        ev_range_miles = (
            round(float(ev_range_km) * 0.621371, 1)
            if ev_range_km is not None
            else None
        )

        fuel_range_km = status.get("fuelRange", status.get("gasolineRange"))
        fuel_range_miles = (
            round(float(fuel_range_km) * 0.621371, 1)
            if fuel_range_km is not None
            else None
        )

        total_range = None
        if ev_range_miles is not None and fuel_range_miles is not None:
            total_range = ev_range_miles + fuel_range_miles
        elif ev_range_miles is not None:
            total_range = ev_range_miles
        elif fuel_range_miles is not None:
            total_range = fuel_range_miles

        # Charge limits
        ac_limit = charge_data.get("acChargeLimit", charge_data.get("targetSoc"))
        dc_limit = charge_data.get("dcChargeLimit", ac_limit)

        # Location
        loc = location or status.get("location", {})
        lat = loc.get("latitude", loc.get("lat"))
        lon = loc.get("longitude", loc.get("lng", loc.get("lon")))

        # Doors
        doors_data = status.get("doors", status.get("doorStatus", {}))
        doors_locked = status.get("locked", status.get("doorLock", False))
        if isinstance(doors_data, dict):
            doors_locked = doors_data.get("locked", doors_locked)

        door_map = {
            "front_left": _bool_to_int(doors_data.get("frontLeft") if isinstance(doors_data, dict) else None),
            "front_right": _bool_to_int(doors_data.get("frontRight") if isinstance(doors_data, dict) else None),
            "back_left": _bool_to_int(doors_data.get("rearLeft", doors_data.get("backLeft")) if isinstance(doors_data, dict) else None),
            "back_right": _bool_to_int(doors_data.get("rearRight", doors_data.get("backRight")) if isinstance(doors_data, dict) else None),
            "trunk": _bool_to_int(doors_data.get("trunk") if isinstance(doors_data, dict) else None),
            "hood": _bool_to_int(doors_data.get("hood", doors_data.get("bonnet")) if isinstance(doors_data, dict) else None),
        }

        # Climate
        climate = status.get("climate", status.get("hvac", {}))
        climate_on = False
        climate_temp = None
        defrost_on = False
        if isinstance(climate, dict):
            climate_on = climate.get("active", climate.get("isOn", False))
            temp_c = climate.get("targetTemp", climate.get("setTemperature"))
            if temp_c is not None:
                try:
                    climate_temp = str(round(float(temp_c) * 9 / 5 + 32))
                except (TypeError, ValueError):
                    pass
            defrost_on = climate.get("defrost", False)

        # Engine / power state
        engine_on = status.get("engineOn", status.get("powerState") == "on")

        # Odometer
        odometer_km = status.get("odometer", status.get("mileage"))
        odometer = None
        if odometer_km is not None:
            try:
                odometer = round(float(odometer_km) * 0.621371)
            except (TypeError, ValueError):
                pass

        return {
            "battery_percent": _safe_int(battery_pct),
            "is_charging": is_charging,
            "is_plugged_in": is_plugged,
            "battery_preconditioning": status.get("batteryPreconditioning", False),
            "charge_remaining_minutes": _safe_int(charge_minutes),
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range,
            "doors_locked": bool(doors_locked),
            "doors": door_map,
            "engine_on": bool(engine_on),
            "climate_on": bool(climate_on),
            "climate_temp": climate_temp,
            "defrost_on": defrost_on,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": status.get("battery12v", status.get("auxBatteryLevel")),
            "tire_pressure_warning": status.get("tirePressureWarning", False),
            "low_fuel_light": status.get("lowFuelLight", False),
            "last_synced": status.get("lastUpdated", status.get("timestamp")),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _bool_to_int(value) -> int:
    """Convert a boolean or truthy value to 0/1 (open/closed)."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, str):
        return 1 if value.lower() in ("open", "true", "1") else 0
    return int(bool(value))


def _safe_int(value) -> int | None:
    """Safely convert to int, returning None on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
