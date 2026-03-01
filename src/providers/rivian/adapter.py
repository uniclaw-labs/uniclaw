"""Rivian provider — wraps RivianClient into VehicleProvider.

Supports the Rivian OTP flow similar to the Kia provider:
1. authenticate() starts login; if OTP is needed, returns False with otp_pending=True
2. submit_otp() provides the code received by phone/email
3. The auth flow completes in the background
"""

import asyncio

from .client import RivianClient
from uniclaw.errors import AuthError, OtpTimeout, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class RivianProvider(VehicleProvider):
    """VehicleProvider implementation for Rivian (R1T, R1S)."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self._client = RivianClient(
            username=username,
            password=password,
        )
        self._authenticated = False
        self._login_error: str | None = None

        # OTP state
        self._otp_pending = False
        self._otp_destination: str | None = None
        self._otp_event = asyncio.Event()
        self._otp_code: str | None = None
        self._login_lock = asyncio.Lock()
        self._otp_attempts: int = 0
        self._max_otp_attempts: int = 5

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "rivian"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return self._otp_pending

    @property
    def otp_destination(self) -> str | None:
        return self._otp_destination

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Start authentication. Returns True if ready, False if OTP pending."""
        if self._authenticated:
            return True

        async with self._login_lock:
            if self._authenticated:
                return True
            try:
                return await self._do_login()
            except AuthError as e:
                self._login_error = str(e)
                logger.error("Rivian auth failed: %s", e)
                return False

    async def _do_login(self) -> bool:
        """Internal login flow with OTP support."""
        self._login_error = None

        await self._client.login()

        if self._client.otp_needed:
            # OTP is required — wait for external code submission
            self._otp_pending = True
            self._otp_destination = self._client.otp_destination
            self._otp_event.clear()
            self._otp_attempts = 0

            logger.info(
                "Rivian OTP required — waiting for code (5 minute timeout)..."
            )
            try:
                await asyncio.wait_for(self._otp_event.wait(), timeout=300)
            except asyncio.TimeoutError:
                self._otp_pending = False
                raise OtpTimeout("No OTP code provided within 5 minutes")

            code = self._otp_code
            self._otp_code = None
            self._otp_pending = False

            await self._client.verify_otp(code)

        self._authenticated = True
        logger.info("Rivian authentication successful")
        return True

    def submit_otp(self, code: str) -> None:
        """Called when the user provides their OTP code."""
        self._otp_attempts += 1
        if self._otp_attempts > self._max_otp_attempts:
            logger.warning(
                "Rivian OTP attempt limit exceeded (%d/%d)",
                self._otp_attempts,
                self._max_otp_attempts,
            )
            raise AuthError(
                f"Too many OTP attempts ({self._max_otp_attempts} max). "
                "Request a new OTP by re-triggering login."
            )
        self._otp_code = code
        self._otp_event.set()

    async def refresh_session(self) -> bool:
        """Refresh the session. Returns True if no OTP needed."""
        async with self._login_lock:
            result = await self._client.refresh_session()
            if result:
                self._authenticated = True
                logger.info("Rivian session refreshed")
            else:
                self._authenticated = False
                self._login_error = "Refresh failed (may need OTP)"
                logger.warning("Rivian session refresh failed")
            return result

    def invalidate(self) -> None:
        self._authenticated = False
        self._client._access_token = None
        self._client._token_expiry = 0

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": self._otp_pending,
            "otp_destination": self._otp_destination,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        raw = await self._client.get_vehicles()
        vehicles = []
        for v in raw:
            vid = v.get("id") or v.get("vin", "")
            vin = v.get("vin", "")
            name = v.get("name", "")
            model = v.get("model", "")
            year = v.get("modelYear", "")

            vehicles.append(
                VehicleInfo(
                    id=vid,
                    name=name or f"Rivian {model}",
                    model=model,
                    year=str(year),
                    provider_type="rivian",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            state = await self._client.get_vehicle_state(vehicle_id)
            return self._parse_status(state)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to get Rivian vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.wake_vehicle(vehicle_id)
            logger.info("Rivian wake/refresh sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Failed to refresh Rivian vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.lock(vehicle_id)
            logger.info("Rivian lock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.unlock(vehicle_id)
            logger.info("Rivian unlock command sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian unlock failed: {e}") from e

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
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.start_climate(vehicle_id, temp_fahrenheit=temp)
            logger.info(
                "Rivian climate start sent for %s (temp=%d F)", vehicle_id, temp
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.stop_climate(vehicle_id)
            logger.info("Rivian climate stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.start_charge(vehicle_id)
            logger.info("Rivian charge start sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            await self._client.stop_charge(vehicle_id)
            logger.info("Rivian charge stop sent for %s", vehicle_id)
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Rivian stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        if not self._authenticated:
            raise AuthError("Not authenticated with Rivian")

        try:
            # Rivian uses a single charge limit (no AC/DC distinction)
            await self._client.set_charge_limit(vehicle_id, limit=ac)
            logger.info(
                "Rivian charge limit set for %s (ac=%d, dc=%d)", vehicle_id, ac, dc
            )
        except AuthError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Rivian set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Rivian GraphQL commands are fire-and-forget; the mutation
        # succeeds or fails immediately
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (rivian)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("Rivian scheduled refresh succeeded")
                else:
                    logger.warning(
                        "Rivian scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Rivian scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Rivian-Specific Status Parsing ─────────────────────────────

    @staticmethod
    def _parse_status(state: dict) -> dict:
        """Parse Rivian GraphQL vehicleState into a normalized status dict.

        Rivian returns each field as {"value": ..., "updatedAt": ...}.
        """

        def _val(key: str, default=None):
            """Extract the 'value' from a Rivian state field."""
            field = state.get(key)
            if isinstance(field, dict):
                return field.get("value", default)
            return default

        # Battery
        battery_percent = _safe_float(_val("batteryLevel"))
        battery_limit = _safe_int(_val("batteryLimit"))

        # Charging
        charger_state = str(_val("chargerState", "")).upper()
        charger_status = str(_val("chargerStatus", "")).upper()
        is_charging = charger_state in ("CHARGING",) or charger_status in (
            "CHARGING", "READY",
        )
        is_plugged_in = charger_state not in ("DISCONNECTED", "UNPLUGGED", "")

        # Charge time remaining
        charge_minutes = _safe_int(_val("timeToEndOfCharge")) or _safe_int(
            _val("chargingTimeEstimationMinutes")
        )

        # Range (distance to empty in miles for US Rivians)
        distance_to_empty = _safe_float(_val("distanceToEmpty"))
        ev_range_miles = (
            round(distance_to_empty, 1) if distance_to_empty is not None else None
        )

        # Doors (closed fields: True=closed, False=open; we want 1=open)
        doors = {
            "front_left": 1 if _val("doorFrontLeftClosed") is False else 0,
            "front_right": 1 if _val("doorFrontRightClosed") is False else 0,
            "back_left": 1 if _val("doorRearLeftClosed") is False else 0,
            "back_right": 1 if _val("doorRearRightClosed") is False else 0,
            "trunk": 1 if _val("closureTailgateClosed") is False else 0,
            "hood": 1 if _val("closureFrunkClosed") is False else 0,
        }

        # Lock state (all locked?)
        all_locked = all(
            _val(f"door{pos}Locked") is True
            for pos in ("FrontLeft", "FrontRight", "RearLeft", "RearRight")
        )

        # Location
        gnss = state.get("gnssLocation", {})
        location = {"lat": None, "lon": None}
        if isinstance(gnss, dict):
            location["lat"] = gnss.get("latitude")
            location["lon"] = gnss.get("longitude")

        # Odometer
        odometer = _safe_float(_val("odometer")) or _safe_float(
            _val("vehicleMileage")
        )
        if odometer is not None:
            odometer = round(odometer)

        # Climate
        preconditioning = str(_val("cabinPreconditioningStatus", "")).upper()
        climate_on = preconditioning in ("ON", "ACTIVE", "RUNNING")

        cabin_temp = _safe_float(_val("cabinClimateInteriorTemperature"))
        # Convert C to F for display consistency
        climate_temp = round(cabin_temp * 9 / 5 + 32) if cabin_temp is not None else None

        # Defrost
        defrost_status = str(_val("defrostDefogStatus", "")).upper()
        defrost_on = defrost_status in ("ON", "ACTIVE")

        # Power state
        power_state = str(_val("powerState", "")).upper()
        engine_on = power_state in ("READY", "GO", "DRIVE", "ON")

        # Tire pressure
        tire_warning = False
        for pos in (
            "otherTirePressureStatusFrontLeft",
            "otherTirePressureStatusFrontRight",
            "otherTirePressureStatusRearLeft",
            "otherTirePressureStatusRearRight",
        ):
            tp = str(_val(pos, "")).upper()
            if tp in ("LOW", "CRITICAL", "WARNING"):
                tire_warning = True
                break

        # 12V battery
        battery_12v = _val("twelveVoltBatteryHealth")

        # Last synced — use the most recent updatedAt from any field
        last_synced = None
        for field_data in state.values():
            if isinstance(field_data, dict) and "updatedAt" in field_data:
                ts = field_data["updatedAt"]
                if ts and (last_synced is None or ts > last_synced):
                    last_synced = ts
        # Also check gnssLocation timestamp
        gnss_ts = gnss.get("timeStamp") if isinstance(gnss, dict) else None
        if gnss_ts and (last_synced is None or gnss_ts > last_synced):
            last_synced = gnss_ts

        return {
            "battery_percent": (
                round(battery_percent) if battery_percent is not None else None
            ),
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": battery_limit, "dc": battery_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": None,  # Rivian is pure EV
            "total_range_miles": ev_range_miles,
            "doors_locked": all_locked,
            "doors": doors,
            "engine_on": engine_on,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": defrost_on,
            "location": location,
            "odometer": odometer,
            "battery_12v_percent": (
                _safe_int(battery_12v) if battery_12v is not None else None
            ),
            "tire_pressure_warning": tire_warning,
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
