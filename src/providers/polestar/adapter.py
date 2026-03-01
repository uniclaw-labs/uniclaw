"""Polestar provider -- wraps PolestarClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import PolestarClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class PolestarProvider(VehicleProvider):
    """VehicleProvider implementation for Polestar."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = PolestarClient(username=username, password=password)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "polestar"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Polestar does not use OTP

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
            logger.info("Polestar authentication successful")
            return True
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Polestar authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Polestar authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # Polestar does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("Polestar session refreshed")
                return True
            return await self.authenticate()
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Polestar session refresh failed: %s", e)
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
            raise VehicleApiError(f"Polestar failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", "")
            content = v.get("content", {})
            model_info = content.get("model", {})
            name = model_info.get("name", v.get("registrationNo", vin))
            model = model_info.get("name", v.get("salesType", "Polestar"))
            year = str(v.get("modelYear", ""))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="polestar",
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
            raise VehicleApiError(f"Polestar failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        # Re-fetching from GraphQL is the refresh mechanism
        try:
            await self._client.get_vehicle_status(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar unlock failed: {e}") from e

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
            await self._client.start_climatization(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_climatization(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charging(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charging(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Polestar stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        # Polestar does not expose granular charge limit control via API
        logger.info(
            "Polestar charge limits not directly supported via API "
            "(vehicle_id=%s, ac=%d, dc=%d)",
            vehicle_id, ac, dc,
        )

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
            logger.info("Running scheduled session refresh (polestar)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Polestar scheduled refresh succeeded")
                else:
                    logger.warning("Polestar scheduled refresh failed")
            except Exception as e:
                logger.error("Polestar scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Polestar GraphQL status into a normalized dict."""
        battery = raw.get("battery", {})
        odometer_data = raw.get("odometer", {})

        # Battery
        battery_percent = _safe_int(battery.get("batteryChargeLevelPercentage"))

        # Charging status
        charging_status = battery.get("chargingStatus", "")
        is_charging = str(charging_status).upper() in (
            "CHARGING", "CHARGING_STARTED", "ACTIVE"
        )

        # Connection status
        connection_status = battery.get("chargerConnectionStatus", "")
        is_plugged_in = str(connection_status).upper() in (
            "CONNECTED", "CHARGER_CONNECTION_STATUS_CONNECTED",
        )

        # Range
        ev_range = _safe_float(battery.get("estimatedDistanceToEmptyMiles"))
        if ev_range is None:
            ev_range_km = _safe_float(battery.get("estimatedDistanceToEmptyKm"))
            if ev_range_km is not None:
                ev_range = round(ev_range_km * 0.621371, 1)

        # Charge time
        charge_minutes = _safe_int(
            battery.get("estimatedChargingTimeToFullMinutes")
        )

        # Odometer (meters -> miles)
        odo_meters = _safe_float(odometer_data.get("odometerMeters"))
        odometer = round(odo_meters * 0.000621371, 1) if odo_meters is not None else None

        # Timestamp
        last_synced = None
        ts = battery.get("eventUpdatedTimestamp", {})
        if isinstance(ts, dict):
            last_synced = ts.get("iso")
        elif ts:
            last_synced = str(ts)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": None, "dc": None},
            "ev_range_miles": ev_range,
            "fuel_range_miles": None,  # Polestar is EV-only
            "total_range_miles": ev_range,
            "doors_locked": None,
            "doors": {
                "front_left": 0,
                "front_right": 0,
                "back_left": 0,
                "back_right": 0,
                "trunk": 0,
                "hood": 0,
            },
            "engine_on": False,
            "climate_on": False,
            "climate_temp": None,
            "defrost_on": False,
            "location": {"lat": None, "lon": None},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": False,
            "low_fuel_light": False,
            "last_synced": last_synced,
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _safe_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None
