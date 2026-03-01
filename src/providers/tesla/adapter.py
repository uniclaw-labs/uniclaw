"""Tesla Fleet API provider — wraps tesla_fleet_api into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class TeslaProvider(VehicleProvider):
    """VehicleProvider implementation for Tesla Fleet API."""

    def __init__(
        self,
        access_token: str,
    ):
        self._access_token = access_token
        self._api = None
        self._authenticated = False
        self._login_error: str | None = None

    def _ensure_api(self):
        """Lazily initialize the Tesla Fleet API client."""
        if self._api is None:
            from tesla_fleet_api import TeslaFleetApi

            self._api = TeslaFleetApi(access_token=self._access_token)
        return self._api

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "tesla"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Tesla uses OAuth2 — no OTP flow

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
            # Verify the token by listing vehicles
            await api.vehicle.list()
            self._authenticated = True
            self._login_error = None
            logger.info("Tesla authentication successful")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Tesla authentication failed: %s", e)
            raise AuthError(f"Tesla authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Tesla uses OAuth2 — no OTP flow
        pass

    async def refresh_session(self) -> bool:
        try:
            api = self._ensure_api()
            await api.vehicle.list()
            self._authenticated = True
            logger.info("Tesla session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Tesla session refresh failed: %s", e)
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
            resp = await api.vehicle.list()
            vehicles_data = resp.get("response", [])
        except Exception as e:
            raise VehicleApiError(f"Tesla failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in vehicles_data:
            vehicles.append(
                VehicleInfo(
                    id=str(v.get("id", "")),
                    name=v.get("display_name", ""),
                    model=v.get("vehicle_type", v.get("vin", "")[:4]),
                    year=str(v.get("year", "")),
                    provider_type="tesla",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            api = self._ensure_api()
            resp = await api.vehicle.vehicle_data(
                vehicle_id=vehicle_id,
            )
            data = resp.get("response", {})
            return self._parse_status(data)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Tesla failed to get vehicle status: {e}"
            ) from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.wake_up(vehicle_id=vehicle_id)
            logger.info("Tesla wake-up command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(
                f"Tesla failed to refresh vehicle data: {e}"
            ) from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.door_lock(vehicle_id=vehicle_id)
            logger.info("Tesla lock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.door_unlock(vehicle_id=vehicle_id)
            logger.info("Tesla unlock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla unlock failed: {e}") from e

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
            api = self._ensure_api()
            # Convert Fahrenheit to Celsius for Tesla API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await api.vehicle.set_temps(
                vehicle_id=vehicle_id,
                driver_temp=temp_celsius,
                passenger_temp=temp_celsius,
            )
            await api.vehicle.auto_conditioning_start(vehicle_id=vehicle_id)

            if defrost:
                await api.vehicle.set_preconditioning_max(
                    vehicle_id=vehicle_id, on=True
                )

            # Seat heaters: Tesla uses seat indices 0-5
            seat_settings = [
                (0, driver_seat),
                (1, passenger_seat),
                (2, left_rear_seat),
                (4, right_rear_seat),
            ]
            for seat_idx, heat_level in seat_settings:
                if heat_level > 0:
                    await api.vehicle.remote_seat_heater_request(
                        vehicle_id=vehicle_id,
                        heater=seat_idx,
                        level=min(heat_level, 3),
                    )

            if steering_wheel_heat > 0:
                await api.vehicle.remote_steering_wheel_heater_request(
                    vehicle_id=vehicle_id, on=True
                )

            logger.info("Tesla climate start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.auto_conditioning_stop(vehicle_id=vehicle_id)
            logger.info("Tesla climate stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.charge_start(vehicle_id=vehicle_id)
            logger.info("Tesla charge start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            api = self._ensure_api()
            await api.vehicle.charge_stop(vehicle_id=vehicle_id)
            logger.info("Tesla charge stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            api = self._ensure_api()
            # Tesla has a single charge limit (percent)
            await api.vehicle.set_charge_limit(
                vehicle_id=vehicle_id, percent=ac
            )
            logger.info(
                "Tesla charge limit set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except Exception as e:
            raise VehicleApiError(
                f"Tesla set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Tesla commands are fire-and-forget via Fleet API
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self):
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (tesla)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Tesla scheduled refresh succeeded — session extended"
                    )
                else:
                    logger.warning(
                        "Tesla scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Tesla scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._api is not None:
            await self._api.close()
        logger.info("Tesla provider closed")

    # ── Tesla-Specific Status Parsing ──────────────────────────────

    @staticmethod
    def _parse_status(data: dict) -> dict:
        """Parse Tesla vehicle_data response into a normalized status dict."""
        charge_state = data.get("charge_state", {})
        climate_state = data.get("climate_state", {})
        vehicle_state = data.get("vehicle_state", {})
        drive_state = data.get("drive_state", {})

        # Battery / charge
        battery_percent = charge_state.get("battery_level")
        charging_state = charge_state.get("charging_state", "")
        is_charging = charging_state.lower() == "charging"
        is_plugged_in = charging_state.lower() not in ("disconnected", "")

        charge_remaining_minutes = charge_state.get("minutes_to_full_charge")
        if charge_remaining_minutes == 0 and not is_charging:
            charge_remaining_minutes = None

        ev_range_miles = charge_state.get("battery_range")
        ac_limit = charge_state.get("charge_limit_soc")

        # Door status (bitmask-style in Tesla)
        df = vehicle_state.get("df", 0)  # driver front
        pf = vehicle_state.get("pf", 0)  # passenger front
        dr = vehicle_state.get("dr", 0)  # driver rear
        pr = vehicle_state.get("pr", 0)  # passenger rear
        ft = vehicle_state.get("ft", 0)  # front trunk
        rt = vehicle_state.get("rt", 0)  # rear trunk

        doors_locked = vehicle_state.get("locked", False)

        # Climate
        climate_on = climate_state.get("is_climate_on", False)
        climate_temp_c = climate_state.get("driver_temp_setting")
        climate_temp = None
        if climate_temp_c is not None:
            # Convert Celsius to Fahrenheit for normalized output
            climate_temp = str(round(climate_temp_c * 9 / 5 + 32))

        defrost_on = climate_state.get("defrost_mode", 0) != 0

        # Location
        lat = drive_state.get("latitude")
        lon = drive_state.get("longitude")

        # Odometer
        odometer = vehicle_state.get("odometer")

        # Tire pressure (Tesla reports individual pressures; flag if any is low)
        tpms = vehicle_state.get("tpms_pressure_fl")
        tire_warning = False
        for key in (
            "tpms_soft_warning_fl",
            "tpms_soft_warning_fr",
            "tpms_soft_warning_rl",
            "tpms_soft_warning_rr",
        ):
            if vehicle_state.get(key, False):
                tire_warning = True
                break

        # Timestamp
        timestamp = drive_state.get("timestamp")
        last_synced = None
        if timestamp is not None:
            from datetime import datetime, timezone

            try:
                # Tesla timestamps are Unix milliseconds
                last_synced = datetime.fromtimestamp(
                    timestamp / 1000, tz=timezone.utc
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (TypeError, ValueError, OSError):
                last_synced = str(timestamp)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": charge_state.get(
                "preconditioning_enabled", False
            ),
            "charge_remaining_minutes": charge_remaining_minutes,
            "charge_limits": {"ac": ac_limit, "dc": ac_limit},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": None,
            "total_range_miles": ev_range_miles,
            "doors_locked": doors_locked,
            "doors": {
                "front_left": df,
                "front_right": pf,
                "back_left": dr,
                "back_right": pr,
                "trunk": rt,
                "hood": ft,
            },
            "engine_on": drive_state.get("shift_state") is not None,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": defrost_on,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": charge_state.get("battery_heater_on"),
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": False,
            "last_synced": last_synced,
        }
