"""Nissan Connect provider — wraps NissanClient into VehicleProvider."""

import asyncio

from .client import NissanClient
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class NissanProvider(VehicleProvider):
    """VehicleProvider implementation for Nissan Connect / Carwings."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "US",
    ):
        self._client = NissanClient(
            username=username,
            password=password,
            region=region,
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "nissan"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Nissan Connect does not use OTP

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
            logger.info("Nissan authentication successful")
            return True
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Nissan authentication failed: %s", e)
            raise AuthError(f"Nissan authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Nissan Connect does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            result = await self._client.refresh_session()
            if result:
                self._authenticated = True
                logger.info("Nissan session refreshed")
            else:
                self._authenticated = False
                self._login_error = "Session refresh failed"
            return result
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Nissan session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        self._authenticated = False
        self._client.custom_sessionid = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
            "region": self._client.region,
            "vin": self._client.vin,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        raw = await self._client.get_vehicles()
        vehicles = []
        for v in raw:
            vin = v.get("vin") or v.get("VIN", "")
            nickname = v.get("nickname") or v.get("NickName", "")
            model_name = v.get("modelname") or v.get("ModelName", "Leaf")
            model_year = v.get("modelyear") or v.get("ModelYear", "")
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=nickname or f"Nissan {model_name}",
                    model=model_name,
                    year=str(model_year),
                    provider_type="nissan",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            battery = await self._client.get_battery_status(vehicle_id)
            return self._parse_status(battery)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to get Nissan vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.request_battery_status_update(vehicle_id)
            logger.info("Requested Nissan vehicle data refresh for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to refresh Nissan vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.lock(vehicle_id)
            logger.info("Nissan lock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Nissan lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("Nissan unlock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Nissan unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.start_climate(vehicle_id, temp=temp)
            logger.info(
                "Nissan climate start sent for %s (temp=%d F)", vehicle_id, temp
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Nissan start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("Nissan climate stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Nissan stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            await self._client.start_charge(vehicle_id)
            logger.info("Nissan charge start sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Nissan start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        logger.warning(
            "Nissan Leaf does not support remote charge stop for %s", vehicle_id
        )

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        # Nissan Leaf does not support setting charge limits via Carwings API
        logger.warning(
            "Nissan Leaf does not support setting charge limits via API "
            "(requested ac=%d, dc=%d for %s)",
            ac,
            dc,
            vehicle_id,
        )

    async def check_action_status(self, vehicle_id: str) -> bool:
        if not self._authenticated:
            raise AuthError("Not authenticated with Nissan Connect")

        try:
            return await self._client.check_action_status()
        except Exception as e:
            logger.warning("Nissan action status check failed: %s", e)
            return False

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (nissan)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Nissan scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Nissan scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Nissan scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Nissan-Specific Status Parsing ─────────────────────────────

    @staticmethod
    def _parse_status(battery_data: dict) -> dict:
        """Parse Nissan battery status records into a normalized status dict."""
        # Battery status fields from BatteryStatusRecords
        battery_status = battery_data.get("BatteryStatus", {})
        if isinstance(battery_status, dict):
            soc = battery_status.get("SOC", {})
            battery_percent = soc.get("Value") if isinstance(soc, dict) else None
        else:
            battery_percent = None

        # Charging status
        charging_status = battery_data.get("PluginState", "")
        is_plugged_in = charging_status in ("CONNECTED", "QC_CONNECTED")
        battery_charge_status = battery_data.get("BatteryStatus", {}).get(
            "BatteryChargingStatus", ""
        )
        is_charging = battery_charge_status in ("NORMAL_CHARGING", "RAPIDLY_CHARGING")

        # Charge remaining
        charge_time = battery_data.get("TimeRequiredToFull", {})
        charge_remaining = None
        if isinstance(charge_time, dict):
            hours = _safe_int(charge_time.get("HourRequiredToFull", 0))
            minutes = _safe_int(charge_time.get("MinutesRequiredToFull", 0))
            charge_remaining = hours * 60 + minutes if hours or minutes else None

        # Range
        cruising_range_ac_on = battery_data.get("CruisingRangeAcOn", "")
        cruising_range_ac_off = battery_data.get("CruisingRangeAcOff", "")
        ev_range_meters = _safe_float(cruising_range_ac_off)
        ev_range_miles = (
            round(ev_range_meters / 1609.34, 1) if ev_range_meters else None
        )

        # Location (not available from battery endpoint)
        location = {"lat": None, "lon": None}

        # Last synced
        last_synced = battery_data.get("OperationDateAndTime") or battery_data.get(
            "NotificationDateAndTime"
        )

        return {
            "battery_percent": _safe_int(battery_percent),
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_remaining,
            "charge_limits": {"ac": None, "dc": None},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": None,  # Leaf is pure EV
            "total_range_miles": ev_range_miles,
            "doors_locked": None,  # Not available from battery endpoint
            "doors": {
                "front_left": None,
                "front_right": None,
                "back_left": None,
                "back_right": None,
                "trunk": None,
                "hood": None,
            },
            "engine_on": False,
            "climate_on": None,
            "climate_temp": None,
            "defrost_on": None,
            "location": location,
            "odometer": None,
            "battery_12v_percent": None,
            "tire_pressure_warning": False,
            "low_fuel_light": False,
            "last_synced": last_synced,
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
