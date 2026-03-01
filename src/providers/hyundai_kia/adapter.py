"""Hyundai / Kia / Genesis provider — wraps hyundai_kia_connect_api into VehicleProvider.

Uses the ``hyundai-kia-connect-api`` pip package which is a synchronous library.
All blocking calls are offloaded via ``asyncio.to_thread``.

Supports all three brands via the ``brand`` parameter:
  1 = Kia
  2 = Hyundai
  3 = Genesis
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4

# Brand constants matching hyundai_kia_connect_api
BRAND_KIA = 1
BRAND_HYUNDAI = 2
BRAND_GENESIS = 3

_BRAND_NAMES = {
    BRAND_KIA: "kia",
    BRAND_HYUNDAI: "hyundai",
    BRAND_GENESIS: "genesis",
}


class HyundaiKiaProvider(VehicleProvider):
    """VehicleProvider implementation for Hyundai / Kia / Genesis.

    Uses the hyundai_kia_connect_api.VehicleManager for all operations.
    """

    def __init__(
        self,
        username: str,
        password: str,
        brand: int = BRAND_KIA,
        region: int = 2,
        pin: str = "",
    ):
        self._username = username
        self._password = password
        self._brand = brand
        self._region = region
        self._pin = pin
        self._vm = None  # VehicleManager instance
        self._authenticated = False
        self._login_error: str | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._brand_name = _BRAND_NAMES.get(brand, "hyundai_kia")

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return self._brand_name

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # hyundai_kia_connect_api does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Hyundai/Kia/Genesis Connect."""
        try:
            from hyundai_kia_connect_api import VehicleManager

            self._vm = VehicleManager(
                region=self._region,
                brand=self._brand,
                username=self._username,
                password=self._password,
                pin=self._pin,
            )
            await asyncio.to_thread(self._vm.check_and_refresh_token)
            await asyncio.to_thread(
                self._vm.update_all_vehicles_with_cached_state
            )
            self._authenticated = True
            self._login_error = None
            logger.info(
                "%s authentication successful", self._brand_name.title()
            )
            return True
        except ImportError:
            self._login_error = (
                "hyundai-kia-connect-api package is not installed"
            )
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as exc:
            self._authenticated = False
            self._login_error = str(exc)
            logger.error(
                "%s authentication failed: %s", self._brand_name.title(), exc
            )
            raise AuthError(
                f"{self._brand_name.title()} authentication failed: {exc}"
            ) from exc

    def submit_otp(self, code: str) -> None:
        """Not applicable — no OTP flow."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the session token and update vehicle data."""
        if self._vm is None:
            return False
        try:
            await asyncio.to_thread(self._vm.check_and_refresh_token)
            await asyncio.to_thread(
                self._vm.update_all_vehicles_with_cached_state
            )
            self._authenticated = True
            logger.info(
                "%s session refreshed successfully", self._brand_name.title()
            )
            return True
        except Exception as exc:
            self._authenticated = False
            logger.error(
                "%s session refresh failed: %s", self._brand_name.title(), exc
            )
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._vm = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        """Return all vehicles from the Hyundai/Kia/Genesis account."""
        if self._vm is None:
            raise AuthError(
                f"Not authenticated with {self._brand_name.title()}"
            )

        await asyncio.to_thread(self._vm.check_and_refresh_token)
        vehicles: list[VehicleInfo] = []
        for vid, vehicle in self._vm.vehicles.items():
            name = getattr(vehicle, "name", None) or getattr(vehicle, "nickname", None) or ""
            model = getattr(vehicle, "model", None) or ""
            year = getattr(vehicle, "model_year", None) or getattr(vehicle, "year", None) or ""
            vehicles.append(
                VehicleInfo(
                    id=str(vid),
                    name=name if name else f"{self._brand_name.title()} {model}",
                    model=str(model),
                    year=str(year),
                    provider_type=self._brand_name,
                )
            )
        logger.info(
            "Discovered %d %s vehicle(s)",
            len(vehicles),
            self._brand_name.title(),
        )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get normalized vehicle status."""
        vehicle = self._get_vehicle(vehicle_id)
        return self._parse_status(vehicle)

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        """Force a fresh data pull from the vehicle."""
        if self._vm is None:
            raise AuthError(
                f"Not authenticated with {self._brand_name.title()}"
            )
        try:
            await asyncio.to_thread(
                self._vm.force_refresh_vehicle_state, vehicle_id
            )
            logger.info("Refreshed vehicle data for %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to refresh vehicle data: {exc}"
            ) from exc

    async def lock(self, vehicle_id: str) -> None:
        """Lock the vehicle."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(self._vm.lock, vehicle_id)
            logger.info("Locked vehicle %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to lock vehicle: {exc}"
            ) from exc

    async def unlock(self, vehicle_id: str) -> None:
        """Unlock the vehicle."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(self._vm.unlock, vehicle_id)
            logger.info("Unlocked vehicle %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to unlock vehicle: {exc}"
            ) from exc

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
        """Start climate control on the vehicle."""
        self._ensure_vm()
        try:
            # Convert Fahrenheit to Celsius for the API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            kwargs: dict = {
                "vehicle_id": vehicle_id,
                "set_temp": temp_celsius,
                "defrost": defrost,
                "climate": True,
                "heating": heating,
            }
            if duration is not None:
                kwargs["duration"] = duration
            await asyncio.to_thread(
                lambda: self._vm.start_climate(**kwargs)
            )
            logger.info(
                "Started climate for %s (temp=%d F / %.1f C, defrost=%s)",
                vehicle_id,
                temp,
                temp_celsius,
                defrost,
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start climate: {exc}"
            ) from exc

    async def stop_climate(self, vehicle_id: str) -> None:
        """Stop climate control on the vehicle."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(self._vm.stop_climate, vehicle_id)
            logger.info("Stopped climate for %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop climate: {exc}"
            ) from exc

    async def start_charge(self, vehicle_id: str) -> None:
        """Start charging the vehicle."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(self._vm.start_charge, vehicle_id)
            logger.info("Started charging for %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start charging: {exc}"
            ) from exc

    async def stop_charge(self, vehicle_id: str) -> None:
        """Stop charging the vehicle."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(self._vm.stop_charge, vehicle_id)
            logger.info("Stopped charging for %s", vehicle_id)
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop charging: {exc}"
            ) from exc

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        """Set AC and DC charge limits."""
        self._ensure_vm()
        try:
            await asyncio.to_thread(
                self._vm.set_charge_limits, vehicle_id, ac, dc
            )
            logger.info(
                "Set charge limits for %s (ac=%d, dc=%d)",
                vehicle_id,
                ac,
                dc,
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
        self._ensure_vm()
        try:
            await asyncio.to_thread(
                self._vm.check_and_refresh_token
            )
            return True
        except Exception:
            return False

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        """Start the background session keepalive loop."""
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info(
                "Running scheduled session refresh (%s)...",
                self._brand_name,
            )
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
        self._vm = None
        self._authenticated = False

    # ── Internal Helpers ───────────────────────────────────────────

    def _ensure_vm(self) -> None:
        """Ensure VehicleManager is initialized."""
        if self._vm is None:
            raise AuthError(
                f"Not authenticated with {self._brand_name.title()}"
            )

    def _get_vehicle(self, vehicle_id: str):
        """Look up a vehicle by ID from the VehicleManager cache."""
        self._ensure_vm()
        vehicle = self._vm.vehicles.get(vehicle_id)
        if vehicle is None:
            raise VehicleApiError(
                f"Vehicle '{vehicle_id}' not found in "
                f"{self._brand_name.title()} account"
            )
        return vehicle

    @staticmethod
    def _parse_status(vehicle) -> dict:
        """Parse hyundai_kia_connect_api vehicle into the normalized status dict."""

        def _safe(attr: str, default=None):
            val = getattr(vehicle, attr, None)
            return val if val is not None else default

        # -- Battery / Charging --
        battery_pct = _safe("ev_battery_percentage")
        is_charging = _safe("ev_battery_is_charging")
        is_plugged = _safe("ev_battery_is_plugged_in")

        charge_minutes = _safe("ev_estimated_current_charge_duration")
        if charge_minutes is not None:
            try:
                charge_minutes = int(charge_minutes)
            except (ValueError, TypeError):
                charge_minutes = None

        # Range values — library provides in km or miles depending on region
        ev_range = _safe("ev_driving_range")
        fuel_range = _safe("fuel_driving_range")
        total_range = _safe("total_driving_range")

        # Convert km to miles if needed (library values may already be in miles)
        ev_range_miles = _to_float(ev_range)
        fuel_range_miles = _to_float(fuel_range)
        total_range_miles = _to_float(total_range)

        # -- Charge limits --
        ac_limit = _safe("ev_charge_limits_ac")
        dc_limit = _safe("ev_charge_limits_dc")

        # -- Doors --
        doors_locked = _safe("is_locked")
        front_left = _safe("front_left_door_is_open")
        front_right = _safe("front_right_door_is_open")
        back_left = _safe("back_left_door_is_open")
        back_right = _safe("back_right_door_is_open")
        trunk = _safe("trunk_is_open")
        hood = _safe("hood_is_open")

        doors = {
            "front_left": _bool_to_int(front_left),
            "front_right": _bool_to_int(front_right),
            "back_left": _bool_to_int(back_left),
            "back_right": _bool_to_int(back_right),
            "trunk": _bool_to_int(trunk),
            "hood": _bool_to_int(hood),
        }

        # -- Climate --
        climate_on = _safe("air_control_is_on")
        climate_temp = _safe("air_temperature")
        defrost_on = _safe("defrost_is_on")

        # -- Location --
        lat = _safe("location_latitude") or _safe("latitude")
        lon = _safe("location_longitude") or _safe("longitude")

        # -- Engine --
        engine_on = _safe("engine_is_running")

        # -- Odometer --
        odometer = _safe("odometer")
        if odometer is not None:
            try:
                odometer = float(odometer)
            except (ValueError, TypeError):
                odometer = None

        # -- 12V Battery --
        battery_12v = _safe("car_battery_percentage")

        # -- Tire / Fuel Warnings --
        tire_warn = _safe("tire_pressure_all_warning") or _safe(
            "tire_pressure_rear_left_warning"
        )
        low_fuel = _safe("low_fuel_light")

        # -- Sync time --
        last_synced = _safe("last_updated_at")
        if last_synced is not None:
            if isinstance(last_synced, datetime):
                last_synced = last_synced.strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                last_synced = str(last_synced)
        else:
            last_synced = datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )

        # Convert climate temp if present (API returns Celsius string)
        climate_temp_str = None
        if climate_temp is not None:
            try:
                temp_c = float(climate_temp)
                climate_temp_str = str(round(temp_c * 9 / 5 + 32))
            except (ValueError, TypeError):
                climate_temp_str = str(climate_temp)

        return {
            "battery_percent": battery_pct,
            "is_charging": is_charging,
            "is_plugged_in": _bool_to_int(is_plugged),
            "battery_preconditioning": _safe("ev_battery_preconditioning"),
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range_miles,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp_str,
            "defrost_on": defrost_on,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": battery_12v,
            "tire_pressure_warning": tire_warn,
            "low_fuel_light": low_fuel,
            "last_synced": last_synced,
        }


# ── Module-Level Helpers ───────────────────────────────────────────


def _to_float(val, default=None) -> float | None:
    """Safely convert a value to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _bool_to_int(val) -> int | None:
    """Convert a boolean to 0/1 integer, matching the Kia adapter's door format."""
    if val is None:
        return None
    return 1 if val else 0
