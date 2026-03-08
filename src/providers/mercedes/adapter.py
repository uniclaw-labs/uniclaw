"""Mercedes provider -- wraps MercedesClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import MercedesClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class MercedesProvider(VehicleProvider):
    """VehicleProvider implementation for Mercedes-Benz (Mercedes me connect).

    Mercedes uses OAuth2 authorization_code flow. The provider needs
    either an auth code to exchange, or pre-existing access/refresh tokens.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        access_token: str = "",
        refresh_token: str = "",
    ):
        self._client = MercedesClient(
            client_id=client_id,
            client_secret=client_secret,
            access_token=access_token,
            refresh_token=refresh_token,
        )
        self._authenticated = bool(access_token)
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "mercedes"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Mercedes uses OAuth2 redirect, not OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Attempt to authenticate by refreshing existing tokens."""
        try:
            if self._client._refresh_token:
                refreshed = await self._client.refresh_auth()
                if refreshed:
                    self._authenticated = True
                    self._login_error = None
                    logger.info("Mercedes authentication successful via refresh")
                    return True

            if self._client._access_token and self._client.is_token_valid:
                self._authenticated = True
                self._login_error = None
                return True

            self._login_error = (
                "Mercedes requires OAuth2 authorization. "
                "Provide access_token and refresh_token."
            )
            return False
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Mercedes authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Mercedes authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # Mercedes does not use OTP -- this could be used to submit
        # an OAuth2 auth code in a creative way
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("Mercedes session refreshed")
                return True
            self._authenticated = False
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Mercedes session refresh failed: %s", e)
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
            "authorization_url": self._client.get_authorization_url(),
            "oauth2_supported": True,
        }

    # ── OAuth2 Consent Flow ─────────────────────────────────────────

    @property
    def supports_oauth2(self) -> bool:
        return True

    def get_authorization_url(self, state: str = "") -> str | None:
        return self._client.get_authorization_url(state=state)

    async def exchange_auth_code(self, code: str) -> bool:
        """Exchange an OAuth2 authorization code for tokens and mark as authenticated."""
        try:
            success = await self._client.exchange_auth_code(code)
            if success:
                self._authenticated = True
                self._login_error = None
                await self.start_keepalive()
                logger.info("Mercedes authenticated via OAuth2 code exchange")
            return success
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Mercedes OAuth2 code exchange failed: %s", e)
            return False

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        try:
            raw = await self._client.get_vehicles()
        except Exception as e:
            raise VehicleApiError(f"Mercedes failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("finOrVin", ""))
            name = v.get("licensePlate", v.get("nickname", vin))
            model = v.get("salesDesignation", v.get("modelName", "Mercedes-Benz"))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="mercedes",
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
            raise VehicleApiError(f"Mercedes failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        # Mercedes data is server-side cached; re-fetching is the refresh
        try:
            await self._client.get_vehicle_status(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes unlock failed: {e}") from e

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
            # Convert Fahrenheit to Celsius for Mercedes API
            temp_c = round((temp - 32) * 5 / 9, 1)
            await self._client.configure_precondition(vehicle_id, temp_celsius=temp_c)
            await self._client.start_precondition(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_precondition(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            # Mercedes uses a single charge limit (max SoC)
            await self._client.set_charge_limit(vehicle_id, limit_percent=ac)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Mercedes set charge limits failed: {e}") from e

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
            logger.info("Running scheduled session refresh (mercedes)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Mercedes scheduled refresh succeeded")
                else:
                    logger.warning("Mercedes scheduled refresh failed")
            except Exception as e:
                logger.error("Mercedes scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Mercedes multi-container status into a normalized dict."""
        ev_data = raw.get("ev", {})
        fuel_data = raw.get("fuel", {})
        lock_data = raw.get("lock", {})
        location_data = raw.get("location", {})
        odo_data = raw.get("odometer", {})

        # EV status - Mercedes returns data in resource arrays
        ev_resources = _extract_resources(ev_data)
        fuel_resources = _extract_resources(fuel_data)
        lock_resources = _extract_resources(lock_data)
        loc_resources = _extract_resources(location_data)
        odo_resources = _extract_resources(odo_data)

        # Battery
        battery_percent = _resource_float(ev_resources, "soc", "stateOfCharge")
        is_charging = _resource_str(ev_resources, "chargingactive") == "true"
        is_plugged_in = _resource_str(ev_resources, "chargingStatus") not in (
            None, "UNPLUGGED", "false"
        )

        # Range (Mercedes reports in km, convert to miles)
        ev_range_km = _resource_float(ev_resources, "rangeelectric", "electricRange")
        fuel_range_km = _resource_float(fuel_resources, "rangeliquid", "fuelRange")
        ev_range = round(ev_range_km * 0.621371, 1) if ev_range_km is not None else None
        fuel_range = round(fuel_range_km * 0.621371, 1) if fuel_range_km is not None else None
        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Charge time
        charge_minutes = _resource_float(
            ev_resources, "chargingTimeRemaining", "endofchargetime"
        )

        # Charge limits
        max_soc = _resource_float(ev_resources, "maxSoc", "maxStateOfCharge")

        # Lock status
        door_lock_overall = _resource_str(
            lock_resources, "doorlockstatusvehicle", "doorLockStatusOverall"
        )
        doors_locked = door_lock_overall in ("LOCKED", "1", "2") if door_lock_overall else None

        # Door open/close status
        doors = {
            "front_left": _door_val(lock_resources, "doorstatusfrontleft", "doorFrontLeft"),
            "front_right": _door_val(lock_resources, "doorstatusfrontright", "doorFrontRight"),
            "back_left": _door_val(lock_resources, "doorstatusrearleft", "doorRearLeft"),
            "back_right": _door_val(lock_resources, "doorstatusrearright", "doorRearRight"),
            "trunk": _door_val(lock_resources, "decklidstatus", "trunkStatus"),
            "hood": _door_val(lock_resources, "enginehoodstatus", "hoodStatus"),
        }

        # Location
        lat = _resource_float(loc_resources, "latitude")
        lon = _resource_float(loc_resources, "longitude")

        # Odometer (km -> miles)
        odo_km = _resource_float(odo_resources, "odo", "odometer", "distanceElectrical")
        odometer = round(odo_km * 0.621371, 1) if odo_km is not None else None

        # Fuel level
        fuel_level = _resource_float(fuel_resources, "tanklevelpercent", "fuelLevel")
        low_fuel = fuel_level is not None and fuel_level < 10

        # Timestamps
        last_synced = None
        for container in [ev_data, fuel_data, lock_data, location_data]:
            ts = _extract_timestamp(container)
            if ts:
                last_synced = ts
                break

        return {
            "battery_percent": int(battery_percent) if battery_percent is not None else None,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": int(charge_minutes) if charge_minutes else None,
            "charge_limits": {
                "ac": int(max_soc) if max_soc else None,
                "dc": int(max_soc) if max_soc else None,
            },
            "ev_range_miles": ev_range,
            "fuel_range_miles": fuel_range,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": False,
            "climate_on": False,
            "climate_temp": None,
            "defrost_on": False,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": False,
            "low_fuel_light": low_fuel,
            "last_synced": last_synced,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _extract_resources(container: dict) -> dict:
    """Extract resource values from a Mercedes container response.

    Mercedes returns data as arrays of resources with name/value pairs.
    """
    resources = {}
    items = container.get("resources", container.get("data", []))
    if isinstance(items, list):
        for item in items:
            name = item.get("name", item.get("resource", "")).lower()
            value = item.get("value", item.get("status"))
            if name:
                resources[name] = value
    elif isinstance(items, dict):
        for key, val in items.items():
            if isinstance(val, dict):
                resources[key.lower()] = val.get("value", val)
            else:
                resources[key.lower()] = val
    # Also check for flat dict format
    for key, val in container.items():
        if key not in ("resources", "data", "timestamp") and isinstance(val, dict):
            name = val.get("name", key).lower()
            resources[name] = val.get("value", val.get("status"))
    return resources


def _resource_float(resources: dict, *keys: str) -> float | None:
    """Try multiple keys to find a float value."""
    for key in keys:
        val = resources.get(key.lower())
        if val is not None:
            try:
                return float(val)
            except (ValueError, TypeError):
                continue
    return None


def _resource_str(resources: dict, *keys: str) -> str | None:
    """Try multiple keys to find a string value."""
    for key in keys:
        val = resources.get(key.lower())
        if val is not None:
            return str(val)
    return None


def _door_val(resources: dict, *keys: str) -> int:
    """Get door open/close status: 0=closed, 1=open."""
    val = _resource_str(resources, *keys)
    if val is None:
        return 0
    return 1 if val.upper() in ("OPEN", "TRUE", "1") else 0


def _extract_timestamp(container: dict) -> str | None:
    """Extract timestamp from a container."""
    ts = container.get("timestamp")
    if ts:
        return str(ts)
    items = container.get("resources", container.get("data", []))
    if isinstance(items, list) and items:
        return items[0].get("timestamp")
    return None
