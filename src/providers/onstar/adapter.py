"""OnStar provider -- wraps OnStarClient into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .client import OnStarClient

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class OnStarProvider(VehicleProvider):
    """VehicleProvider implementation for Chevrolet/GM (OnStar)."""

    def __init__(
        self,
        username: str,
        password: str,
        pin: str = "",
    ):
        self._client = OnStarClient(
            username=username, password=password, pin=pin
        )
        self._authenticated = False
        self._login_error: str | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "onstar"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # OnStar does not use OTP in this flow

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
            logger.info("OnStar authentication successful")
            return True
        except AuthError as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("OnStar authentication failed: %s", e)
            return False
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("OnStar authentication error: %s", e)
            return False

    def submit_otp(self, code: str) -> None:
        # OnStar does not use OTP in this flow
        pass

    async def refresh_session(self) -> bool:
        try:
            refreshed = await self._client.refresh_auth()
            if refreshed:
                self._authenticated = True
                logger.info("OnStar session refreshed")
                return True
            return await self.authenticate()
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("OnStar session refresh failed: %s", e)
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
            raise VehicleApiError(f"OnStar failed to fetch vehicles: {e}") from e

        vehicles = []
        for v in raw:
            vin = v.get("vin", v.get("VIN", ""))
            name = v.get("nickname", v.get("vehicleName", vin))
            make = v.get("make", "GM")
            model = v.get("model", make)
            year = str(v.get("year", v.get("modelYear", "")))
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name,
                    model=model,
                    year=year,
                    provider_type="onstar",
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
            raise VehicleApiError(f"OnStar failed to get status: {e}") from e

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            await self._client.request_diagnostics(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar refresh failed: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        try:
            await self._client.lock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            await self._client.unlock(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar unlock failed: {e}") from e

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
            await self._client.start_climate(
                vin=vehicle_id,
                temp_f=temp,
                defrost=defrost,
                heated_steering=steering_wheel_heat > 0,
                heated_rear_window=heating,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_climate(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.start_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            await self._client.stop_charge(vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        # OnStar does not support granular charge limits via API;
        # use charge mode instead
        try:
            await self._client.set_charge_mode(vehicle_id, "IMMEDIATE")
            logger.info(
                "OnStar charge mode set for %s (ac=%d, dc=%d not directly supported)",
                vehicle_id, ac, dc,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"OnStar set charge limits failed: {e}") from e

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
            logger.info("Running scheduled session refresh (onstar)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info("OnStar scheduled refresh succeeded")
                else:
                    logger.warning("OnStar scheduled refresh failed")
            except Exception as e:
                logger.error("OnStar scheduled refresh error: %s", e)

    async def close(self) -> None:
        await self._client.close()

    # ── Status Parsing ─────────────────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse GM/OnStar vehicle status into a normalized dict."""
        # OnStar diagnostics come as a list of diagnostic items
        diag_list = raw.get("diagnosticResponse", raw.get("diagnostics", []))
        diag = {}
        if isinstance(diag_list, list):
            for item in diag_list:
                name = item.get("diagnosticElement", [{}])
                if isinstance(name, list):
                    for elem in name:
                        key = elem.get("name", "")
                        value = elem.get("value")
                        unit = elem.get("unit")
                        diag[key] = {"value": value, "unit": unit}
                else:
                    key = item.get("name", "")
                    value = item.get("value")
                    diag[key] = {"value": value}

        vehicle_status = raw.get("vehicleStatus", raw)

        # Battery / EV
        ev_battery = _diag_float(diag, "EV BATTERY LEVEL")
        ev_charge_state = _diag_str(diag, "EV CHARGE STATE")
        ev_plug_state = _diag_str(diag, "EV PLUG STATE")
        is_charging = ev_charge_state in ("CHARGING", "CHARGE_IN_PROGRESS") if ev_charge_state else False
        is_plugged_in = ev_plug_state in ("PLUGGED", "CONNECTED") if ev_plug_state else False

        # Range
        ev_range = _diag_float(diag, "EV RANGE")
        fuel_range = _diag_float(diag, "FUEL RANGE")
        if fuel_range is None:
            fuel_info = diag.get("FUEL TANK INFO", {})
            fuel_range = _safe_float(fuel_info.get("value"))

        total_range = None
        if ev_range is not None and fuel_range is not None:
            total_range = ev_range + fuel_range
        elif ev_range is not None:
            total_range = ev_range
        elif fuel_range is not None:
            total_range = fuel_range

        # Charge remaining
        charge_end = _diag_str(diag, "EV ESTIMATED CHARGE END")
        charge_minutes = None  # Would need to parse datetime

        # Doors
        lock_status = vehicle_status.get("lockStatus", "")
        doors_locked = lock_status.upper() == "LOCKED" if lock_status else None

        # Odometer
        odometer = _diag_float(diag, "ODOMETER")

        # Location
        location_data = vehicle_status.get("location", {})
        lat = _safe_float(location_data.get("latitude", location_data.get("lat")))
        lon = _safe_float(location_data.get("longitude", location_data.get("lng", location_data.get("lon"))))

        # Tire pressure
        tire_fl = _diag_float(diag, "TIRE PRESSURE LF")
        tire_fr = _diag_float(diag, "TIRE PRESSURE RF")
        tire_rl = _diag_float(diag, "TIRE PRESSURE LR")
        tire_rr = _diag_float(diag, "TIRE PRESSURE RR")
        tire_warning = False
        for tp in [tire_fl, tire_fr, tire_rl, tire_rr]:
            if tp is not None and tp < 28:
                tire_warning = True
                break

        # Fuel
        fuel_level = _diag_float(diag, "FUEL LEVEL")
        low_fuel = fuel_level is not None and fuel_level < 10

        # Oil life -> 12v proxy (GM doesn't directly expose 12v via diagnostics)
        oil_life = _diag_float(diag, "OIL LIFE")

        # Last synced
        last_synced = vehicle_status.get("lastUpdatedDate", raw.get("lastModifiedDate"))

        return {
            "battery_percent": int(ev_battery) if ev_battery is not None else None,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": None, "dc": None},
            "ev_range_miles": ev_range,
            "fuel_range_miles": fuel_range,
            "total_range_miles": total_range,
            "doors_locked": doors_locked,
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
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": tire_warning,
            "low_fuel_light": low_fuel,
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


def _diag_float(diag: dict, key: str) -> float | None:
    """Get a float value from diagnostics dict."""
    item = diag.get(key, {})
    return _safe_float(item.get("value") if isinstance(item, dict) else item)


def _diag_str(diag: dict, key: str) -> str | None:
    """Get a string value from diagnostics dict."""
    item = diag.get(key, {})
    val = item.get("value") if isinstance(item, dict) else item
    return str(val) if val is not None else None
