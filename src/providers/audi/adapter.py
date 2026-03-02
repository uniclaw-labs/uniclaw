"""Audi Connect provider — wraps audiconnectpy into VehicleProvider."""

import asyncio
from functools import partial

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class AudiProvider(VehicleProvider):
    """VehicleProvider implementation for Audi Connect via audiconnectpy."""

    def __init__(
        self,
        username: str,
        password: str,
        country: str = "US",
        spin: str = "",
    ):
        self._username = username
        self._password = password
        self._country = country
        self._spin = spin
        self._api = None
        self._authenticated = False
        self._login_error: str | None = None

    def _ensure_api(self):
        """Lazily initialize the AudiConnect API client."""
        if self._api is None:
            try:
                from audiconnectpy import AudiConnect
            except ImportError:
                raise VehicleApiError(
                    "audiconnectpy package is not installed — "
                    "Audi provider is unavailable"
                )

            self._api = AudiConnect(
                username=self._username,
                password=self._password,
                country=self._country,
                spin=self._spin,
            )
        return self._api

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "audi"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Audi does not use OTP flow

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            api = self._ensure_api()
            await api.async_update()
            self._authenticated = True
            self._login_error = None
            logger.info("Audi authentication successful")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Audi authentication failed: %s", e)
            raise AuthError(f"Audi authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Audi does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            api = self._ensure_api()
            await api.async_update()
            self._authenticated = True
            logger.info("Audi session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Audi session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        self._authenticated = False
        self._login_error = None
        self._api = None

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
            api = self._ensure_api()
            if not api.vehicles:
                await api.async_update()
        except Exception as e:
            raise VehicleApiError(
                f"Audi failed to fetch vehicles: {e}"
            ) from e

        vehicles = []
        for vin, vehicle in api.vehicles.items():
            name = _safe_attr(vehicle, "title", vin)
            model = _safe_attr(vehicle, "model", "Audi")
            year = str(_safe_attr(vehicle, "model_year", ""))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="audi",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    def _find_vehicle(self, vehicle_id: str):
        """Find a vehicle by VIN in the API vehicles dict."""
        api = self._ensure_api()
        vehicle = api.vehicles.get(vehicle_id)
        if vehicle is None:
            raise VehicleApiError(f"Audi vehicle not found: {vehicle_id}")
        return vehicle

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            return self._parse_status(vehicle)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Audi failed to get vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.async_update()
            logger.info("Audi vehicle data refreshed for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Audi failed to refresh vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_lock"):
                await vehicle.async_lock()
            elif hasattr(vehicle, "lock"):
                await asyncio.to_thread(vehicle.lock)
            else:
                raise VehicleApiError("Audi lock not supported for this vehicle")
            logger.info("Audi lock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_unlock"):
                await vehicle.async_unlock()
            elif hasattr(vehicle, "unlock"):
                await asyncio.to_thread(vehicle.unlock)
            else:
                raise VehicleApiError("Audi unlock not supported for this vehicle")
            logger.info("Audi unlock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi unlock failed: {e}") from e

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
            # Convert Fahrenheit to Celsius for Audi API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            if hasattr(vehicle, "async_climater_on"):
                await vehicle.async_climater_on(temperature=temp_celsius)
            elif hasattr(vehicle, "climater_on"):
                await asyncio.to_thread(
                    partial(vehicle.climater_on, temperature=temp_celsius)
                )
            else:
                raise VehicleApiError(
                    "Audi climate start not supported for this vehicle"
                )
            logger.info(
                "Audi climate start command sent for %s (%.1f°C)",
                vehicle_id,
                temp_celsius,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_climater_off"):
                await vehicle.async_climater_off()
            elif hasattr(vehicle, "climater_off"):
                await asyncio.to_thread(vehicle.climater_off)
            else:
                raise VehicleApiError(
                    "Audi climate stop not supported for this vehicle"
                )
            logger.info("Audi climate stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_charger_on"):
                await vehicle.async_charger_on()
            elif hasattr(vehicle, "charger_on"):
                await asyncio.to_thread(vehicle.charger_on)
            else:
                raise VehicleApiError(
                    "Audi charge start not supported for this vehicle"
                )
            logger.info("Audi charge start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_charger_off"):
                await vehicle.async_charger_off()
            elif hasattr(vehicle, "charger_off"):
                await asyncio.to_thread(vehicle.charger_off)
            else:
                raise VehicleApiError(
                    "Audi charge stop not supported for this vehicle"
                )
            logger.info("Audi charge stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Audi stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            vehicle = self._find_vehicle(vehicle_id)
            if hasattr(vehicle, "async_set_charge_limit"):
                await vehicle.async_set_charge_limit(limit=ac)
            elif hasattr(vehicle, "set_charge_limit"):
                await asyncio.to_thread(
                    partial(vehicle.set_charge_limit, limit=ac)
                )
            else:
                logger.warning(
                    "Audi set_charge_limits not supported — skipping for %s",
                    vehicle_id,
                )
                return
            logger.info(
                "Audi charge limits set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Audi set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # audiconnectpy commands are fire-and-forget
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self):
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (audi)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Audi scheduled refresh succeeded — session extended"
                    )
                else:
                    logger.warning(
                        "Audi scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Audi scheduled refresh error: %s", e)

    async def close(self) -> None:
        logger.info("Audi provider closed")

    # ── Audi-Specific Status Parsing ───────────────────────────────

    @staticmethod
    def _parse_status(vehicle) -> dict:
        """Parse audiconnectpy vehicle object into a normalized status dict."""
        # Battery / charge info
        battery_percent = _safe_attr(vehicle, "state_of_charge", None)
        charging_state = _safe_attr(vehicle, "charging_state", None)
        is_charging = False
        if charging_state is not None:
            is_charging = str(charging_state).lower() in (
                "charging", "conserving",
            )

        plug_state = _safe_attr(vehicle, "plug_state", None)
        is_plugged_in = False
        if plug_state is not None:
            is_plugged_in = str(plug_state).lower() in (
                "connected", "plugged",
            )

        charge_remaining_minutes = _safe_attr(
            vehicle, "remaining_charging_time", None
        )
        if charge_remaining_minutes is not None:
            try:
                charge_remaining_minutes = int(charge_remaining_minutes)
            except (TypeError, ValueError):
                charge_remaining_minutes = None

        ev_range_km = _safe_attr(vehicle, "electric_range", None)
        ev_range_miles = None
        if ev_range_km is not None:
            try:
                ev_range_miles = round(float(ev_range_km) * 0.621371, 1)
            except (TypeError, ValueError):
                pass

        fuel_range_km = _safe_attr(vehicle, "fuel_range", None)
        fuel_range_miles = None
        if fuel_range_km is not None:
            try:
                fuel_range_miles = round(float(fuel_range_km) * 0.621371, 1)
            except (TypeError, ValueError):
                pass

        total_range_miles = None
        if ev_range_miles is not None and fuel_range_miles is not None:
            total_range_miles = ev_range_miles + fuel_range_miles
        elif ev_range_miles is not None:
            total_range_miles = ev_range_miles
        elif fuel_range_miles is not None:
            total_range_miles = fuel_range_miles

        ac_limit = _safe_attr(vehicle, "charge_limit", None)

        # Door status
        doors_locked_val = _safe_attr(vehicle, "doors_trunk_status", None)
        doors_locked = False
        if doors_locked_val is not None:
            doors_locked = str(doors_locked_val).lower() in (
                "locked", "closed_locked",
            )

        # Try individual door states from audiconnectpy
        door_front_left = _safe_door(vehicle, "door_front_left")
        door_front_right = _safe_door(vehicle, "door_front_right")
        door_rear_left = _safe_door(vehicle, "door_rear_left")
        door_rear_right = _safe_door(vehicle, "door_rear_right")
        trunk = _safe_door(vehicle, "trunk_open")
        hood = _safe_door(vehicle, "hood_open")

        # Location
        lat = _safe_attr(vehicle, "latitude", None)
        lon = _safe_attr(vehicle, "longitude", None)
        if lat is not None:
            try:
                lat = float(lat)
            except (TypeError, ValueError):
                lat = None
        if lon is not None:
            try:
                lon = float(lon)
            except (TypeError, ValueError):
                lon = None

        # Odometer
        odometer_km = _safe_attr(vehicle, "odometer", None)
        odometer = None
        if odometer_km is not None:
            try:
                odometer = round(float(odometer_km) * 0.621371, 1)
            except (TypeError, ValueError):
                pass

        # Climate
        climate_state = _safe_attr(vehicle, "climatisation_state", None)
        climate_on = False
        if climate_state is not None:
            climate_on = str(climate_state).lower() in ("on", "heating", "cooling")

        climate_temp_c = _safe_attr(vehicle, "climatisation_target_temperature", None)
        climate_temp = None
        if climate_temp_c is not None:
            try:
                climate_temp = str(round(float(climate_temp_c) * 9 / 5 + 32))
            except (TypeError, ValueError):
                pass

        # Engine
        engine_on = False
        engine_state = _safe_attr(vehicle, "engine_state", None)
        if engine_state is not None:
            engine_on = str(engine_state).lower() in ("on", "running")

        # 12V battery
        battery_12v = _safe_attr(vehicle, "battery_level_12v", None)

        # Timestamp
        last_synced = None
        ts = _safe_attr(vehicle, "last_update_time", None)
        if ts is not None:
            if hasattr(ts, "isoformat"):
                last_synced = ts.isoformat()
            else:
                last_synced = str(ts)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_remaining_minutes,
            "charge_limits": {"ac": ac_limit, "dc": None},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": door_front_left,
                "front_right": door_front_right,
                "back_left": door_rear_left,
                "back_right": door_rear_right,
                "trunk": trunk,
                "hood": hood,
            },
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": False,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": battery_12v,
            "tire_pressure_warning": False,
            "low_fuel_light": False,
            "last_synced": last_synced,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_attr(obj, attr: str, default=None):
    """Safely get an attribute from an object."""
    try:
        value = getattr(obj, attr, default)
        return value if value is not None else default
    except Exception:
        return default


def _safe_door(vehicle, attr: str) -> int:
    """Get door open state as 0 (closed) or 1 (open)."""
    val = _safe_attr(vehicle, attr, None)
    if val is None:
        return 0
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, (int, float)):
        return 1 if val else 0
    return 1 if str(val).lower() in ("open", "true", "1") else 0
