"""Jaguar / Land Rover provider — wraps jlrpy into VehicleProvider.

Uses the ``jlrpy`` pip package which is a synchronous library.
All blocking calls are offloaded via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class JlrProvider(VehicleProvider):
    """VehicleProvider implementation for Jaguar / Land Rover via jlrpy."""

    def __init__(self, username: str, password: str):
        self._username = username
        self._password = password
        self._connection = None  # jlrpy.Connection instance
        self._authenticated = False
        self._login_error: str | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._vehicle_cache: dict[str, object] = {}

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "jlr"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # jlrpy does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with InControl Remote via jlrpy."""
        try:
            from jlrpy import Connection

            self._connection = await asyncio.to_thread(
                Connection, self._username, self._password
            )
            self._authenticated = True
            self._login_error = None
            logger.info("JLR authentication successful")
            return True
        except ImportError:
            self._login_error = "jlrpy package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as exc:
            self._authenticated = False
            self._login_error = str(exc)
            logger.error("JLR authentication failed: %s", exc)
            raise AuthError(f"JLR authentication failed: {exc}") from exc

    def submit_otp(self, code: str) -> None:
        """Not applicable for JLR — no OTP flow."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the session by re-creating the connection."""
        try:
            from jlrpy import Connection

            self._connection = await asyncio.to_thread(
                Connection, self._username, self._password
            )
            self._authenticated = True
            logger.info("JLR session refreshed successfully")
            return True
        except Exception as exc:
            self._authenticated = False
            logger.error("JLR session refresh failed: %s", exc)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._connection = None
        self._vehicle_cache.clear()

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        """Return all vehicles from the JLR InControl account."""
        if self._connection is None:
            raise AuthError("Not authenticated with JLR")

        raw_vehicles = await asyncio.to_thread(
            lambda: self._connection.vehicles
        )
        vehicles: list[VehicleInfo] = []
        self._vehicle_cache.clear()

        for v in raw_vehicles:
            vin = getattr(v, "vin", None) or ""
            nickname = getattr(v, "nickname", None) or ""
            model = getattr(v, "modelDescription", None) or getattr(v, "model", None) or ""
            year = getattr(v, "modelYear", None) or getattr(v, "registrationYear", None) or ""
            self._vehicle_cache[vin] = v
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=nickname if nickname else f"JLR {model}",
                    model=str(model),
                    year=str(year),
                    provider_type="jlr",
                )
            )
        logger.info("Discovered %d JLR vehicle(s)", len(vehicles))
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get normalized vehicle status for a JLR vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        raw = await asyncio.to_thread(vehicle.get_status)
        return self._parse_status(raw)

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        """Force a data refresh from the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        await asyncio.to_thread(vehicle.get_status)
        logger.info("Refreshed vehicle data for %s", vehicle_id)

    async def lock(self, vehicle_id: str) -> None:
        """Lock the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(vehicle.lock)
            logger.info("Locked vehicle %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(f"Failed to lock vehicle: {exc}") from exc

    async def unlock(self, vehicle_id: str) -> None:
        """Unlock the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(vehicle.unlock)
            logger.info("Unlocked vehicle %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(f"Failed to unlock vehicle: {exc}") from exc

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
        """Start climate via remote engine start on JLR."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            # jlrpy exposes climate as remote_engine_start with target temp
            # Convert Fahrenheit to Celsius for the JLR API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await asyncio.to_thread(
                vehicle.remote_engine_start, temp_celsius
            )
            logger.info(
                "Started climate for %s (temp=%d F / %.1f C)",
                vehicle_id,
                temp,
                temp_celsius,
            )
        except TypeError:
            # Some jlrpy versions don't accept temperature parameter
            try:
                await asyncio.to_thread(vehicle.remote_engine_start)
                logger.info("Started climate for %s (default temp)", vehicle_id)
            except Exception as exc:
                raise VehicleApiError(
                    f"Failed to start climate: {exc}"
                ) from exc
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start climate: {exc}"
            ) from exc

    async def stop_climate(self, vehicle_id: str) -> None:
        """Stop climate via remote engine stop on JLR."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(vehicle.remote_engine_stop)
            logger.info("Stopped climate for %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop climate: {exc}"
            ) from exc

    async def start_charge(self, vehicle_id: str) -> None:
        """Start charging the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(vehicle.charging_start)
            logger.info("Started charging for %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Charging not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start charging: {exc}"
            ) from exc

    async def stop_charge(self, vehicle_id: str) -> None:
        """Stop charging the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(vehicle.charging_stop)
            logger.info("Stopped charging for %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Charging not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop charging: {exc}"
            ) from exc

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        """Set charge limits. JLR may not support granular charge limits."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            await asyncio.to_thread(
                vehicle.set_max_soc, ac
            )
            logger.info(
                "Set charge limits for %s (ac=%d, dc=%d)", vehicle_id, ac, dc
            )
        except AttributeError:
            raise VehicleApiError(
                f"Charge limit setting not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to set charge limits: {exc}"
            ) from exc

    async def check_action_status(self, vehicle_id: str) -> bool:
        """Check if the last action completed. Returns True if done."""
        # jlrpy does not expose fine-grained action status tracking.
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        """Start the background session keepalive loop."""
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (jlr)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Scheduled refresh succeeded — session extended"
                    )
                else:
                    logger.warning(
                        "Scheduled refresh failed — session may expire"
                    )
            except Exception as exc:
                logger.error("Scheduled refresh error: %s", exc)

    async def close(self) -> None:
        """Clean up resources."""
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        self._connection = None
        self._vehicle_cache.clear()
        self._authenticated = False

    # ── Internal Helpers ───────────────────────────────────────────

    def _get_vehicle(self, vehicle_id: str):
        """Look up a vehicle by VIN from the local cache."""
        if self._connection is None:
            raise AuthError("Not authenticated with JLR")
        vehicle = self._vehicle_cache.get(vehicle_id)
        if vehicle is None:
            raise VehicleApiError(
                f"Vehicle '{vehicle_id}' not found. Call get_vehicles() first."
            )
        return vehicle

    @staticmethod
    def _parse_status(raw) -> dict:
        """Parse jlrpy status response into the normalized status dict.

        jlrpy returns status as a dict with 'vehicleStatus' containing a
        list of key-value pairs, or as a nested dict depending on version.
        """

        def _find_kv(items: list | None, key: str, default=None):
            """Find a value by key in a list of {key, value} dicts."""
            if not items:
                return default
            for item in items:
                if isinstance(item, dict) and item.get("key") == key:
                    return item.get("value", default)
            return default

        # Handle both dict and list-of-KV formats
        status_data = {}
        if isinstance(raw, dict):
            vs = raw.get("vehicleStatus", raw)
            if isinstance(vs, list):
                # List of {"key": ..., "value": ...} pairs
                for item in vs:
                    if isinstance(item, dict) and "key" in item:
                        status_data[item["key"]] = item.get("value")
            elif isinstance(vs, dict):
                status_data = vs
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and "key" in item:
                    status_data[item["key"]] = item.get("value")

        def _get(key: str, default=None):
            return status_data.get(key, default)

        def _get_int(key: str, default=None):
            val = status_data.get(key)
            if val is None:
                return default
            try:
                return int(val)
            except (ValueError, TypeError):
                return default

        def _get_float(key: str, default=None):
            val = status_data.get(key)
            if val is None:
                return default
            try:
                return float(val)
            except (ValueError, TypeError):
                return default

        def _get_bool(key: str, default=None):
            val = status_data.get(key)
            if val is None:
                return default
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.lower() in ("true", "1", "yes", "on", "active")
            return bool(val)

        # -- Battery / Charging --
        battery_pct = _get_int("EV_STATE_OF_CHARGE")
        is_charging = _get_bool("EV_CHARGING_STATUS")
        is_plugged = _get_bool("EV_IS_PLUGGED_IN")
        charge_minutes = _get_int("EV_MINUTES_TO_FULLY_CHARGED")
        ev_range_km = _get_float("EV_RANGE_ON_BATTERY_KM")
        ev_range_miles = (
            round(ev_range_km * 0.621371, 1) if ev_range_km is not None else None
        )
        fuel_range_km = _get_float("DISTANCE_TO_EMPTY_FUEL")
        fuel_range_miles = (
            round(fuel_range_km * 0.621371, 1) if fuel_range_km is not None else None
        )
        total_range = None
        if ev_range_miles is not None or fuel_range_miles is not None:
            total_range = (ev_range_miles or 0) + (fuel_range_miles or 0)

        # -- Doors --
        door_locked = _get_bool("DOOR_IS_ALL_DOORS_LOCKED")
        doors = {
            "front_left": _get_int("DOOR_FRONT_LEFT_LOCK_STATUS"),
            "front_right": _get_int("DOOR_FRONT_RIGHT_LOCK_STATUS"),
            "back_left": _get_int("DOOR_REAR_LEFT_LOCK_STATUS"),
            "back_right": _get_int("DOOR_REAR_RIGHT_LOCK_STATUS"),
            "trunk": _get_int("DOOR_BOOT_LOCK_STATUS"),
            "hood": _get_int("DOOR_ENGINE_HOOD_LOCK_STATUS"),
        }

        # -- Climate --
        climate_on = _get_bool("CLIMATE_STATUS_OPERATING_STATUS")
        climate_temp_c = _get_float("CLIMATE_STATUS_FFH_TEMPERATURE")
        if climate_temp_c is not None:
            climate_temp_f = str(round(climate_temp_c * 9 / 5 + 32))
        else:
            climate_temp_f = None

        # -- Location --
        lat = _get_float("POSITION_LATITUDE") or _get_float("position_latitude")
        lon = _get_float("POSITION_LONGITUDE") or _get_float("position_longitude")

        # -- Odometer --
        odometer_km = _get_float("ODOMETER")
        odometer = round(odometer_km * 0.621371) if odometer_km is not None else None

        # -- Engine --
        engine_on = _get_bool("VEHICLE_STATE_TYPE")

        # -- 12V --
        battery_12v = _get_int("BATTERY_VOLTAGE")

        # -- Tire --
        tire_warn = _get_bool("TYRE_STATUS_REAR_RIGHT") or _get_bool(
            "TYRE_PRESSURE_WARNING"
        )

        return {
            "battery_percent": battery_pct,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged,
            "battery_preconditioning": _get_bool("EV_PRECONDITION_OPERATING_STATUS"),
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": None, "dc": None},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range,
            "doors_locked": door_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp_f,
            "defrost_on": None,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": battery_12v,
            "tire_pressure_warning": tire_warn,
            "low_fuel_light": _get_bool("FUEL_LEVEL_PERC"),
            "last_synced": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
