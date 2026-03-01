"""BMW Connected Drive provider — wraps bimmer_connected into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class BmwProvider(VehicleProvider):
    """VehicleProvider implementation for BMW Connected Drive."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "NORTH_AMERICA",
    ):
        from bimmer_connected.api.regions import Regions

        region_map = {
            "NORTH_AMERICA": Regions.NORTH_AMERICA,
            "REST_OF_WORLD": Regions.REST_OF_WORLD,
            "CHINA": Regions.CHINA,
        }
        resolved_region = region_map.get(region.upper(), Regions.NORTH_AMERICA)

        from bimmer_connected.account import MyBMWAccount

        self._account = MyBMWAccount(username, password, resolved_region)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "bmw"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # BMW does not use OTP flow

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            await self._account.get_vehicles()
            self._authenticated = True
            self._login_error = None
            logger.info("BMW authentication successful")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("BMW authentication failed: %s", e)
            raise AuthError(f"BMW authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # BMW does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            await self._account.get_vehicles()
            self._authenticated = True
            logger.info("BMW session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("BMW session refresh failed: %s", e)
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
            await self._account.get_vehicles()
        except Exception as e:
            raise VehicleApiError(f"BMW failed to fetch vehicles: {e}") from e

        vehicles = []
        for vehicle in self._account.vehicles:
            vehicles.append(
                VehicleInfo(
                    id=vehicle.vin,
                    name=vehicle.name,
                    model=vehicle.brand.name if hasattr(vehicle, "brand") else "BMW",
                    year=str(getattr(vehicle, "year", "")),
                    provider_type="bmw",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    def _find_vehicle(self, vehicle_id: str):
        """Find a vehicle by VIN in the account."""
        for vehicle in self._account.vehicles:
            if vehicle.vin == vehicle_id:
                return vehicle
        raise VehicleApiError(f"BMW vehicle not found: {vehicle_id}")

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            return self._parse_status(vehicle)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW failed to get vehicle status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_vehicle_finder()
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_door_lock()
            logger.info("BMW lock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_door_unlock()
            logger.info("BMW unlock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW unlock failed: {e}") from e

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
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_air_conditioning()
            logger.info("BMW climate start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_air_conditioning_stop()
            logger.info("BMW climate stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_charge_start()
            logger.info("BMW charge start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_charge_stop()
            logger.info("BMW charge stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            await vehicle.remote_services.trigger_remote_charging_profile(
                target_soc=ac
            )
            logger.info(
                "BMW charge limits set for %s: ac=%d, dc=%d", vehicle_id, ac, dc
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"BMW set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # BMW remote services report status via event_id; for simplicity,
        # we consider the action finished once the command returns.
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self):
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (bmw)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("BMW scheduled refresh succeeded — session extended")
                else:
                    logger.warning(
                        "BMW scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("BMW scheduled refresh error: %s", e)

    async def close(self) -> None:
        logger.info("BMW provider closed")

    # ── BMW-Specific Status Parsing ────────────────────────────────

    @staticmethod
    def _parse_status(vehicle) -> dict:
        """Parse bimmer_connected vehicle object into a normalized status dict."""
        # Access sub-objects safely
        fuel_battery = getattr(vehicle, "fuel_and_battery", None)
        doors_windows = getattr(vehicle, "doors_and_windows", None)
        condition = getattr(vehicle, "condition_based_services", None)
        location_obj = getattr(vehicle, "vehicle_location", None)

        # Battery / charge info
        battery_percent = None
        is_charging = False
        is_plugged_in = False
        charge_remaining_minutes = None
        ev_range_miles = None
        fuel_range_miles = None
        total_range_miles = None
        ac_limit = None
        dc_limit = None

        if fuel_battery is not None:
            battery_percent = getattr(fuel_battery, "remaining_battery_percent", None)
            charging_status = getattr(fuel_battery, "charging_status", None)
            if charging_status is not None:
                is_charging = str(charging_status).upper() in (
                    "CHARGING", "PLUGGED_IN_CHARGING",
                )
                is_plugged_in = str(charging_status).upper() not in (
                    "UNPLUGGED", "NOT_CHARGING",
                )
            charge_remaining_minutes = getattr(
                fuel_battery, "charging_time_remaining", None
            )
            if charge_remaining_minutes is not None:
                # bimmer_connected returns a timedelta — convert to minutes
                if hasattr(charge_remaining_minutes, "total_seconds"):
                    charge_remaining_minutes = int(
                        charge_remaining_minutes.total_seconds() / 60
                    )

            ev_range_obj = getattr(fuel_battery, "remaining_range_electric", None)
            if ev_range_obj is not None:
                ev_range_miles = _to_miles(ev_range_obj)

            fuel_range_obj = getattr(fuel_battery, "remaining_range_fuel", None)
            if fuel_range_obj is not None:
                fuel_range_miles = _to_miles(fuel_range_obj)

            total_range_obj = getattr(fuel_battery, "remaining_range_total", None)
            if total_range_obj is not None:
                total_range_miles = _to_miles(total_range_obj)

            ac_limit = getattr(fuel_battery, "charging_target", None)
            dc_limit = ac_limit  # BMW uses a single target

        # Door status
        doors_locked = False
        doors = {
            "front_left": 0,
            "front_right": 0,
            "back_left": 0,
            "back_right": 0,
            "trunk": 0,
            "hood": 0,
        }
        if doors_windows is not None:
            door_lock_state = getattr(doors_windows, "door_lock_state", None)
            if door_lock_state is not None:
                doors_locked = str(door_lock_state).upper() in (
                    "LOCKED", "SECURED",
                )
            # Map individual door states (open=1, closed=0)
            for attr, key in [
                ("lids", None),
            ]:
                pass
            # Try accessing individual door lids
            lids = getattr(doors_windows, "lids", [])
            for lid in lids:
                lid_name = str(getattr(lid, "name", "")).lower()
                lid_state = getattr(lid, "state", None)
                is_open = 1 if lid_state is not None and str(lid_state).upper() == "OPEN" else 0
                if "front" in lid_name and "left" in lid_name:
                    doors["front_left"] = is_open
                elif "front" in lid_name and "right" in lid_name:
                    doors["front_right"] = is_open
                elif "rear" in lid_name and "left" in lid_name:
                    doors["back_left"] = is_open
                elif "rear" in lid_name and "right" in lid_name:
                    doors["back_right"] = is_open
                elif "trunk" in lid_name or "boot" in lid_name:
                    doors["trunk"] = is_open
                elif "hood" in lid_name or "bonnet" in lid_name:
                    doors["hood"] = is_open

        # Location
        location = {"lat": None, "lon": None}
        if location_obj is not None:
            loc = getattr(location_obj, "location", None)
            if loc is not None:
                location["lat"] = getattr(loc, "latitude", None)
                location["lon"] = getattr(loc, "longitude", None)

        # Odometer
        odometer = None
        mileage = getattr(vehicle, "mileage", None)
        if mileage is not None:
            odometer = _to_miles(mileage)

        # Climate
        climate_on = False
        climate_temp = None
        defrost_on = False
        climate_obj = getattr(vehicle, "climate", None)
        if climate_obj is not None:
            climate_on = getattr(climate_obj, "is_climate_on", False)
            climate_temp = getattr(climate_obj, "target_temperature", None)

        # Timestamps
        last_synced = None
        timestamp = getattr(vehicle, "timestamp", None)
        if timestamp is not None:
            if hasattr(timestamp, "isoformat"):
                last_synced = timestamp.isoformat()
            else:
                last_synced = str(timestamp)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_remaining_minutes,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": getattr(vehicle, "is_vehicle_active", False),
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": defrost_on,
            "location": location,
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": False,
            "low_fuel_light": False,
            "last_synced": last_synced,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _to_miles(value) -> float | None:
    """Convert a bimmer_connected distance value to miles.

    bimmer_connected uses pint-style quantities; try .value first,
    then fall back to (km, mi) tuple or raw float.
    """
    if value is None:
        return None
    # pint Quantity or similar — try .value and .units
    if hasattr(value, "value"):
        raw = value.value
        units = str(getattr(value, "units", "km")).lower()
        if "mi" in units:
            return float(raw)
        return round(float(raw) * 0.621371, 1)
    # Tuple (value, unit)
    if isinstance(value, tuple) and len(value) == 2:
        raw, unit = value
        if "mi" in str(unit).lower():
            return float(raw)
        return round(float(raw) * 0.621371, 1)
    # Raw numeric (assume km)
    try:
        return round(float(value) * 0.621371, 1)
    except (TypeError, ValueError):
        return None
