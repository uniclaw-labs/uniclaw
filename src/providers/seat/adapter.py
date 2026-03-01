"""SEAT Connect provider — wraps SeatClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider
from .client import SeatClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class SeatProvider(VehicleProvider):
    """VehicleProvider implementation for SEAT Connect (VW Group)."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = SeatClient(username=username, password=password)
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "seat"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # SEAT Connect uses OAuth2 — no OTP flow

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
                logger.info("SEAT authentication successful")
                return True
            self._login_error = "Authentication returned False"
            return False
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("SEAT authentication failed: %s", e)
            raise AuthError(f"SEAT authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # SEAT Connect uses OAuth2 — no OTP flow
        pass

    async def refresh_session(self) -> bool:
        try:
            success = await self._client.refresh_session()
            if success:
                self._authenticated = True
                logger.info("SEAT session refreshed")
                return True
            self._authenticated = False
            self._login_error = "Session refresh failed"
            logger.warning("SEAT session refresh failed")
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("SEAT session refresh error: %s", e)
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
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            raw = await self._client.get_vehicles()
        except Exception as e:
            raise VehicleApiError(f"SEAT failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("vehicleIdentifier", ""))
            name = v.get("nickname", v.get("name", "SEAT Vehicle"))
            model = v.get("model", v.get("modelName", ""))
            year = str(v.get("modelYear", v.get("year", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="seat",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            status = await self._client.get_vehicle_status(vehicle_id)
            charger = {}
            position = {}
            climater = {}
            try:
                charger = await self._client.get_charger_status(vehicle_id)
            except Exception as e:
                logger.debug("SEAT charger status unavailable: %s", e)
            try:
                position = await self._client.get_vehicle_position(vehicle_id)
            except Exception as e:
                logger.debug("SEAT position unavailable: %s", e)
            try:
                climater = await self._client.get_climater_status(vehicle_id)
            except Exception as e:
                logger.debug("SEAT climater status unavailable: %s", e)
            return self._parse_status(status, charger, position, climater)
        except (AuthError, VehicleApiError):
            raise
        except Exception as e:
            raise VehicleApiError(
                f"SEAT failed to get vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.refresh_vehicle_data(vehicle_id)
            logger.info("SEAT refresh requested for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"SEAT failed to refresh vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.lock(vehicle_id)
            logger.info("SEAT lock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.unlock(vehicle_id)
            logger.info("SEAT unlock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.start_climate(
                vin=vehicle_id,
                temp_f=temp,
                defrost=defrost,
            )
            logger.info("SEAT climate start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("SEAT climate stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.start_charge(vehicle_id)
            logger.info("SEAT charge start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("SEAT charge stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"SEAT stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with SEAT Connect")
        try:
            await self._client.set_charge_limits(
                vin=vehicle_id, ac_limit=ac, dc_limit=dc
            )
            logger.info(
                "SEAT charge limits set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except Exception as e:
            raise VehicleApiError(
                f"SEAT set charge limits failed: {e}"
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
            logger.info("Running scheduled session refresh (seat)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("SEAT scheduled refresh succeeded")
                else:
                    logger.warning(
                        "SEAT scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("SEAT scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()
        logger.info("SEAT provider closed")

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(
        status: dict,
        charger: dict,
        position: dict,
        climater: dict,
    ) -> dict:
        """Parse VW Group / SEAT API responses into normalized status dict."""
        vsr = _deep_get(status, "StoredVehicleDataResponse.vehicleData.data", [])

        # Build a flat lookup from the nested VSR field structure
        fields: dict = {}
        if isinstance(vsr, list):
            for section in vsr:
                section_id = section.get("id", "")
                for field in section.get("field", []):
                    fid = field.get("id", "")
                    key = f"{section_id}.{fid}" if section_id else fid
                    fields[key] = field.get("value")
                    fields[fid] = field.get("value")

        # Charger data (EV battery)
        cs = _deep_get(charger, "charger.status", {})
        battery_status = cs.get("batteryStatusData", {})
        charging_status = cs.get("chargingStatusData", {})
        plug_status = cs.get("plugStatusData", {})

        battery_pct = _deep_get(battery_status, "stateOfCharge.content")
        is_charging = _deep_get(charging_status, "chargingState.content") == "charging"
        is_plugged = _deep_get(plug_status, "plugState.content") == "connected"

        charge_minutes = _deep_get(
            charging_status, "remainingChargingTime.content"
        )

        ev_range_km = _deep_get(
            charging_status, "cruisingRangeStatusData.primaryEngineRange.content"
        )
        ev_range_miles = (
            round(int(ev_range_km) * 0.621371, 1)
            if ev_range_km is not None
            else None
        )

        fuel_range_km = _deep_get(
            charging_status, "cruisingRangeStatusData.secondaryEngineRange.content"
        )
        fuel_range_miles = (
            round(int(fuel_range_km) * 0.621371, 1)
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
        ac_limit = _deep_get(cs, "chargingSettings.targetSOC_pct")
        dc_limit = ac_limit  # VW Group uses a single target

        # Position
        pos = _deep_get(position, "findCarResponse.Position.carCoordinate", {})
        lat = pos.get("latitude")
        lon = pos.get("longitude")
        # VW Group coords are in 1/1_000_000 degrees
        if isinstance(lat, (int, float)) and abs(lat) > 1000:
            lat = lat / 1_000_000
        if isinstance(lon, (int, float)) and abs(lon) > 1000:
            lon = lon / 1_000_000

        # Climate
        climate_data = _deep_get(climater, "climater.status", {})
        climate_state = _deep_get(
            climate_data, "climatisationStatusData.climatisationState.content"
        )
        climate_on = climate_state in ("heating", "cooling", "ventilation", "on")
        climate_temp_dk = _deep_get(
            climate_data, "temperatureStatusData.outdoorTemperature.content"
        )
        climate_temp = None
        if climate_temp_dk is not None:
            try:
                # Convert deciKelvin to Fahrenheit
                temp_c = (float(climate_temp_dk) - 2731) / 10
                climate_temp = str(round(temp_c * 9 / 5 + 32))
            except (TypeError, ValueError):
                pass

        # Doors
        doors_locked_val = fields.get("0x0301040001")
        doors_locked = doors_locked_val == "2"  # 2 = locked in VW Group API

        # Odometer
        odometer_km = fields.get("0x0101010002")
        odometer = None
        if odometer_km is not None:
            try:
                odometer = round(int(odometer_km) * 0.621371)
            except (TypeError, ValueError):
                pass

        return {
            "battery_percent": int(battery_pct) if battery_pct is not None else None,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged,
            "battery_preconditioning": False,
            "charge_remaining_minutes": (
                int(charge_minutes) if charge_minutes is not None else None
            ),
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": fuel_range_miles,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": _door_open(fields.get("0x0301050001")),
                "front_right": _door_open(fields.get("0x0301050005")),
                "back_left": _door_open(fields.get("0x0301050003")),
                "back_right": _door_open(fields.get("0x0301050007")),
                "trunk": _door_open(fields.get("0x030105000B")),
                "hood": _door_open(fields.get("0x0301050009")),
            },
            "engine_on": fields.get("0x0301030001") == "1",
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": _deep_get(
                climate_data,
                "climatisationStatusData.windowHeatingState.content",
            ) == "on",
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": fields.get("0x0301060001") == "1",
            "low_fuel_light": fields.get("0x0301030006") == "1",
            "last_synced": _deep_get(
                status,
                "StoredVehicleDataResponse.vehicleData.requestTimestamp",
            ),
        }


# ── Helpers ─────────────────────────────────────────────────────────


def _deep_get(data, path, default=None):
    """Safely traverse nested dicts: _deep_get(d, 'a.b.c') == d['a']['b']['c']."""
    if data is None:
        return default
    if not isinstance(path, str):
        return default
    keys = path.split(".")
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return default
        if data is None:
            return default
    return data


def _door_open(value) -> int:
    """Convert VW Group door status to 0/1. '3' = open, '2' = closed."""
    if value == "3":
        return 1
    return 0
