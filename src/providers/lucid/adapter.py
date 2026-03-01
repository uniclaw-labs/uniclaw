"""Lucid Motors provider — wraps LucidClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider
from .client import LucidClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class LucidProvider(VehicleProvider):
    """VehicleProvider implementation for Lucid Motors."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = LucidClient(username=username, password=password)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "lucid"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Lucid uses username/password — no OTP flow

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
                logger.info("Lucid authentication successful")
                return True
            self._login_error = "Authentication returned False"
            return False
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Lucid authentication failed: %s", e)
            raise AuthError(f"Lucid authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Lucid does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            success = await self._client.refresh_session()
            if success:
                self._authenticated = True
                logger.info("Lucid session refreshed")
                return True
            self._authenticated = False
            self._login_error = "Session refresh failed"
            logger.warning("Lucid session refresh failed")
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Lucid session refresh error: %s", e)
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
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            raw = await self._client.get_vehicles()
        except Exception as e:
            raise VehicleApiError(
                f"Lucid failed to fetch vehicles: {e}"
            ) from e

        vehicles = []
        for v in raw:
            vid = v.get("vehicle_id", v.get("id", ""))
            name = v.get("nickname", v.get("name", "Lucid Vehicle"))
            model = v.get("model", v.get("model_name", "Air"))
            year = str(v.get("model_year", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=str(vid),
                    name=name,
                    model=model,
                    year=year,
                    provider_type="lucid",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            status = await self._client.get_vehicle_status(vehicle_id)
            state = {}
            try:
                state = await self._client.get_vehicle_state(vehicle_id)
            except Exception as e:
                logger.debug("Lucid vehicle state unavailable: %s", e)
            return self._parse_status(status, state)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Lucid failed to get vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.refresh_vehicle_data(vehicle_id)
            logger.info("Lucid wake/refresh requested for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Lucid failed to refresh vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.lock(vehicle_id)
            logger.info("Lucid lock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Lucid lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.unlock(vehicle_id)
            logger.info("Lucid unlock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Lucid unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.start_climate(
                vehicle_id=vehicle_id,
                temp_f=temp,
                defrost=defrost,
            )
            logger.info("Lucid climate start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Lucid start climate failed: {e}"
            ) from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("Lucid climate stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Lucid stop climate failed: {e}"
            ) from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.start_charge(vehicle_id)
            logger.info("Lucid charge start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Lucid start charge failed: {e}"
            ) from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("Lucid charge stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Lucid stop charge failed: {e}"
            ) from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Lucid Motors")
        try:
            await self._client.set_charge_limits(
                vehicle_id=vehicle_id, ac_limit=ac, dc_limit=dc
            )
            logger.info(
                "Lucid charge limits set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except Exception as e:
            raise VehicleApiError(
                f"Lucid set charge limits failed: {e}"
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
            logger.info("Running scheduled session refresh (lucid)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Lucid scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Lucid scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Lucid scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()
        logger.info("Lucid provider closed")

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(status: dict, state: dict) -> dict:
        """Parse Lucid API responses into normalized status dict.

        Lucid Air is EV-only, so fuel-related fields are always None.
        """
        # Merge status and state dicts (state has more detail)
        merged = {**status, **state}
        battery = merged.get("battery", merged.get("battery_state", {}))
        charging = merged.get("charging", merged.get("charge_state", {}))
        doors_data = merged.get("doors", merged.get("body", {}))
        climate_data = merged.get("climate", merged.get("hvac", {}))
        location = merged.get("location", merged.get("gps", {}))

        # Battery
        battery_pct = (
            battery.get("percent", battery.get("soc"))
            if isinstance(battery, dict)
            else merged.get("battery_level")
        )

        # Charging
        is_charging = False
        is_plugged = False
        charge_minutes = None
        if isinstance(charging, dict):
            charge_state = charging.get("state", charging.get("status", ""))
            is_charging = str(charge_state).lower() in ("charging", "active")
            plug_state = charging.get("plug_state", charging.get("plug", ""))
            is_plugged = str(plug_state).lower() in (
                "connected", "plugged_in", "plugged", "locked",
            )
            charge_minutes = charging.get("minutes_remaining", charging.get("time_remaining"))

        # Range (Lucid reports miles natively)
        ev_range = merged.get("range_miles", merged.get("estimated_range"))
        if ev_range is None and isinstance(battery, dict):
            ev_range = battery.get("range_miles", battery.get("range"))

        # Charge limits
        ac_limit = None
        dc_limit = None
        if isinstance(charging, dict):
            ac_limit = charging.get("charge_limit", charging.get("target_soc"))
            dc_limit = charging.get("dc_charge_limit", ac_limit)

        # Doors
        doors_locked = merged.get("locked", False)
        if isinstance(doors_data, dict):
            doors_locked = doors_data.get("locked", doors_locked)

        door_map = {
            "front_left": 0, "front_right": 0,
            "back_left": 0, "back_right": 0,
            "trunk": 0, "hood": 0,
        }
        if isinstance(doors_data, dict):
            door_map["front_left"] = _bool_to_int(doors_data.get("front_left_open", doors_data.get("driver_front")))
            door_map["front_right"] = _bool_to_int(doors_data.get("front_right_open", doors_data.get("passenger_front")))
            door_map["back_left"] = _bool_to_int(doors_data.get("rear_left_open", doors_data.get("driver_rear")))
            door_map["back_right"] = _bool_to_int(doors_data.get("rear_right_open", doors_data.get("passenger_rear")))
            door_map["trunk"] = _bool_to_int(doors_data.get("trunk_open", doors_data.get("trunk")))
            door_map["hood"] = _bool_to_int(doors_data.get("frunk_open", doors_data.get("hood")))

        # Climate
        climate_on = False
        climate_temp = None
        defrost_on = False
        if isinstance(climate_data, dict):
            climate_on = climate_data.get("is_on", climate_data.get("active", False))
            temp_c = climate_data.get("target_temp_celsius", climate_data.get("set_temperature"))
            if temp_c is not None:
                climate_temp = str(round(float(temp_c) * 9 / 5 + 32))
            defrost_on = climate_data.get("defrost", False)

        # Location
        lat = None
        lon = None
        if isinstance(location, dict):
            lat = location.get("latitude", location.get("lat"))
            lon = location.get("longitude", location.get("lon"))

        # Odometer
        odometer = merged.get("odometer_miles", merged.get("odometer"))

        return {
            "battery_percent": battery_pct,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged,
            "battery_preconditioning": merged.get(
                "battery_preconditioning", False
            ),
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range,
            "fuel_range_miles": None,  # Lucid is EV-only
            "total_range_miles": ev_range,
            "doors_locked": doors_locked,
            "doors": door_map,
            "engine_on": merged.get("power_state") == "drive",
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": defrost_on,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": merged.get("battery_12v_percent"),
            "tire_pressure_warning": merged.get("tire_pressure_warning", False),
            "low_fuel_light": False,  # EV-only
            "last_synced": merged.get("last_updated", merged.get("timestamp")),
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
