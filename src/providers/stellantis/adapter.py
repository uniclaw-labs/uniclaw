"""Stellantis Connected Vehicle provider — wraps StellantisClient into VehicleProvider."""

import asyncio

from .client import StellantisClient
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class StellantisProvider(VehicleProvider):
    """VehicleProvider implementation for Stellantis Connected Vehicle.

    Supports: Citroen, Peugeot, DS, Opel, Vauxhall, Fiat, Jeep, Alfa Romeo.
    The brand parameter controls which OAuth2 realm and client_id to use.
    """

    def __init__(
        self,
        username: str,
        password: str,
        brand: str = "peugeot",
    ):
        self._client = StellantisClient(
            username=username,
            password=password,
            brand=brand,
        )
        self._brand = brand.lower()
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "stellantis"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Stellantis does not use OTP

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
            logger.info("Stellantis (%s) authentication successful", self._brand)
            return True
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Stellantis (%s) authentication failed: %s", self._brand, e)
            raise AuthError(
                f"Stellantis ({self._brand}) authentication failed: {e}"
            ) from e

    def submit_otp(self, code: str) -> None:
        # Stellantis does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            result = await self._client.refresh_session()
            if result:
                self._authenticated = True
                logger.info("Stellantis (%s) session refreshed", self._brand)
            else:
                self._authenticated = False
                self._login_error = "Session refresh failed"
            return result
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error(
                "Stellantis (%s) session refresh failed: %s", self._brand, e
            )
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
            "brand": self._brand,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        raw = await self._client.get_vehicles()
        vehicles = []
        for v in raw:
            vin = v.get("vin") or v.get("id", "")
            model = v.get("label") or v.get("modelLabel", "")
            brand_label = v.get("brand", self._brand).capitalize()
            name = v.get("shortLabel") or v.get("label") or f"{brand_label} {model}"
            year = v.get("modelYear") or v.get("year", "")
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=f"{brand_label} {model}".strip(),
                    year=str(year),
                    provider_type="stellantis",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            status = await self._client.get_vehicle_status(vehicle_id)
            # Also fetch navigation/location separately
            try:
                nav = await self._client.get_vehicle_navigation(vehicle_id)
            except Exception:
                nav = {}
            return self._parse_status(status, nav)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to get Stellantis vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.request_vehicle_data_sync(vehicle_id)
            logger.info(
                "Requested Stellantis vehicle data refresh for %s", vehicle_id
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to refresh Stellantis vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.lock(vehicle_id)
            logger.info("Stellantis lock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("Stellantis unlock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.start_climate(vehicle_id, temp=temp, defrost=defrost)
            logger.info(
                "Stellantis climate start sent for %s (temp=%d F)", vehicle_id, temp
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("Stellantis climate stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.start_charge(vehicle_id)
            logger.info("Stellantis charge start sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("Stellantis charge stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Stellantis stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            await self._client.set_charge_limits(
                vehicle_id, ac_limit=ac, dc_limit=dc
            )
            logger.info(
                "Stellantis charge limits set for %s (ac=%d, dc=%d)",
                vehicle_id, ac, dc,
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Stellantis set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        if not self._authenticated:
            raise AuthError("Not authenticated with Stellantis")

        try:
            return await self._client.check_action_status(vehicle_id)
        except Exception as e:
            logger.warning("Stellantis action status check failed: %s", e)
            return False

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info(
                "Running scheduled session refresh (stellantis/%s)...",
                self._brand,
            )
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Stellantis (%s) scheduled refresh succeeded", self._brand
                    )
                else:
                    logger.warning(
                        "Stellantis (%s) scheduled refresh failed — session may expire",
                        self._brand,
                    )
            except Exception as e:
                logger.error(
                    "Stellantis (%s) scheduled refresh error: %s", self._brand, e
                )

    async def close(self) -> None:
        await self._client.close()

    # ── Stellantis-Specific Status Parsing ─────────────────────────

    @staticmethod
    def _parse_status(status: dict, nav: dict) -> dict:
        """Parse Stellantis vehicle status + navigation into a normalized dict.

        Stellantis API returns status data in a nested structure with
        energy-specific blocks and generic vehicle data.
        """
        # Energy status (battery/fuel)
        energy = status.get("energy", [])
        ev_energy = {}
        fuel_energy = {}
        for e in energy if isinstance(energy, list) else []:
            energy_type = e.get("type", "").upper()
            if energy_type in ("ELECTRIC", "EV"):
                ev_energy = e
            elif energy_type in ("FUEL", "GASOLINE", "DIESEL"):
                fuel_energy = e

        # Battery
        battery_percent = _safe_int(
            ev_energy.get("level") or ev_energy.get("soc")
        )
        charging_info = ev_energy.get("charging", {})
        is_charging = (
            charging_info.get("chargingMode", "").upper() in ("SLOW", "FAST", "NORMAL")
            or charging_info.get("status", "").upper() == "IN_PROGRESS"
        )
        is_plugged_in = (
            charging_info.get("plugged", False)
            or ev_energy.get("plugStatus", "").upper() == "CONNECTED"
        )
        charge_remaining = _safe_int(
            charging_info.get("remainingTime") or charging_info.get("chargingRemainingTime")
        )

        # Range
        ev_range_km = _safe_float(ev_energy.get("autonomy") or ev_energy.get("range"))
        fuel_range_km = _safe_float(
            fuel_energy.get("autonomy") or fuel_energy.get("range")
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
        ac_limit = _safe_int(charging_info.get("targetSoc") or charging_info.get("chargingLimit"))
        dc_limit = _safe_int(charging_info.get("dcTargetSoc")) or ac_limit

        # Doors
        doors_data = status.get("doors", status.get("openings", {}))
        doors_locked = False

        # Stellantis uses a "lockedState" or "lockState" field
        lock_state = status.get("lockState") or status.get("lockedState") or ""
        if isinstance(lock_state, str):
            doors_locked = lock_state.upper() in ("LOCKED", "SUPER_LOCKED")
        elif isinstance(lock_state, bool):
            doors_locked = lock_state

        # Individual door states
        if isinstance(doors_data, list):
            # Some models return doors as a list of objects
            doors_map = {}
            for d in doors_data:
                door_name = d.get("name", "").lower()
                door_open = d.get("state", "").upper() in ("OPEN", "1")
                doors_map[door_name] = 1 if door_open else 0
            doors = {
                "front_left": doors_map.get("frontleft", doors_map.get("driver", 0)),
                "front_right": doors_map.get("frontright", doors_map.get("passenger", 0)),
                "back_left": doors_map.get("rearleft", 0),
                "back_right": doors_map.get("rearright", 0),
                "trunk": doors_map.get("trunk", doors_map.get("boot", 0)),
                "hood": doors_map.get("hood", doors_map.get("bonnet", 0)),
            }
        elif isinstance(doors_data, dict):
            doors = {
                "front_left": _door_state(doors_data.get("frontLeftDoor") or doors_data.get("driverDoor")),
                "front_right": _door_state(doors_data.get("frontRightDoor") or doors_data.get("passengerDoor")),
                "back_left": _door_state(doors_data.get("rearLeftDoor")),
                "back_right": _door_state(doors_data.get("rearRightDoor")),
                "trunk": _door_state(doors_data.get("trunk") or doors_data.get("boot")),
                "hood": _door_state(doors_data.get("hood") or doors_data.get("bonnet")),
            }
        else:
            doors = {
                "front_left": 0, "front_right": 0,
                "back_left": 0, "back_right": 0,
                "trunk": 0, "hood": 0,
            }

        # Location (from navigation endpoint)
        location = {"lat": None, "lon": None}
        if nav:
            position = nav.get("lastPosition", nav)
            geometry = position.get("geometry", {})
            coords = geometry.get("coordinates", [])
            if len(coords) >= 2:
                # GeoJSON: [longitude, latitude]
                location["lon"] = coords[0]
                location["lat"] = coords[1]
            else:
                location["lat"] = position.get("latitude") or position.get("lat")
                location["lon"] = position.get("longitude") or position.get("lon")

        # Odometer
        odometer_km = _safe_float(
            status.get("mileage") or status.get("odometer") or status.get("travelledDistance")
        )
        odometer = round(odometer_km * 0.621371) if odometer_km else None

        # Climate
        climate_data = status.get("preconditionning", status.get("preconditioning", {}))
        climate_on = False
        if isinstance(climate_data, dict):
            climate_status = climate_data.get("status", "")
            climate_on = climate_status.upper() in ("ENABLED", "ON", "ACTIVE")

        # Engine
        engine_on = False
        ignition = status.get("ignition", {})
        if isinstance(ignition, dict):
            engine_on = ignition.get("status", "").upper() in ("ON", "START", "RUNNING")

        # Low fuel
        fuel_level = _safe_int(
            fuel_energy.get("level") or fuel_energy.get("fuelLevel")
        )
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
            "climate_temp": None,  # Stellantis API does not expose target temp in status
            "defrost_on": False,
            "location": location,
            "odometer": odometer,
            "battery_12v_percent": _safe_int(status.get("battery", {}).get("voltage")),
            "tire_pressure_warning": status.get("tirePressure", {}).get(
                "warning", False
            ) if isinstance(status.get("tirePressure"), dict) else False,
            "low_fuel_light": low_fuel,
            "last_synced": status.get("updatedAt") or status.get("lastUpdate"),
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
    return 1 if s in ("OPEN", "1", "TRUE") else 0
