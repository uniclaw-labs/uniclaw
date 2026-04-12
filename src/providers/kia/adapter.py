"""Kia Connect provider — wraps AuthManager + KiaClient into VehicleProvider."""

from collections.abc import Callable
from typing import TypeVar

from uniclaw.errors import AuthError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

from .auth import AuthManager
from .client import SeatSetting

logger = get_logger(__name__)

T = TypeVar("T")

class KiaProvider(VehicleProvider):
    """VehicleProvider implementation for Kia Connect USA."""

    def __init__(
        self,
        username: str,
        password: str,
        token_path: str = "./vehicle_session.json",
        otp_notify: str = "EMAIL",
        vehicle_id_filter: str = "",
        encryption_key: bytes | None = None,
    ):
        self._auth = AuthManager(
            username=username,
            password=password,
            vehicle_id=vehicle_id_filter,
            token_path=token_path,
            default_notify=otp_notify,
            encryption_key=encryption_key,
        )
        self._vehicle_id_filter = vehicle_id_filter

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "kia"

    @property
    def authenticated(self) -> bool:
        return self._auth.authenticated

    @property
    def otp_pending(self) -> bool:
        return self._auth.otp_pending

    @property
    def otp_destination(self) -> str | None:
        return self._auth.otp_destination

    @property
    def login_error(self) -> str | None:
        return self._auth.login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def _do_authenticate(self) -> bool:
        return await self._auth.ensure_authenticated()

    def submit_otp(self, code: str) -> None:
        self._auth.submit_otp(code)

    async def refresh_session(self) -> bool:
        return await self._auth.refresh_session()

    def invalidate(self) -> None:
        self._auth.invalidate()

    def get_auth_status(self) -> dict:
        return self._auth.get_status()

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        raw = await self._auth.client.get_vehicles()
        vehicles = []
        for v in raw:
            vid = v.get("vehicleIdentifier", "")
            if self._vehicle_id_filter and vid != self._vehicle_id_filter:
                continue
            vehicles.append(
                VehicleInfo(
                    id=vid,
                    name=v.get("nickName", ""),
                    model=v.get("modelName", ""),
                    year=v.get("modelYear", ""),
                    provider_type="kia",
                )
            )
        return vehicles

    # ── Session Retry ───────────────────────────────────────────────

    async def _with_retry(self, fn: Callable[..., T], *args, **kwargs) -> T:
        """Call fn; on AuthError, refresh the session and retry once."""
        try:
            return await fn(*args, **kwargs)
        except AuthError:
            logger.info("Session expired, attempting refresh...")
            refreshed = await self._auth.refresh_session()
            if not refreshed:
                raise
            return await fn(*args, **kwargs)

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        raw = await self._with_retry(
            self._auth.client.get_cached_vehicle_status, vehicle_id,
        )
        return self._parse_status(raw)

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.request_vehicle_data_sync, vehicle_id)

    async def lock(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.lock, vehicle_id)

    async def unlock(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.unlock, vehicle_id)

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
        await self._with_retry(
            self._auth.client.start_climate,
            vehicle_id=vehicle_id,
            set_temp=temp,
            defrost=defrost,
            climate=True,
            heating=heating,
            steering_wheel_heat=steering_wheel_heat,
            duration=duration,
            driver_seat=SeatSetting(driver_seat),
            passenger_seat=SeatSetting(passenger_seat),
            left_rear_seat=SeatSetting(left_rear_seat),
            right_rear_seat=SeatSetting(right_rear_seat),
        )

    async def stop_climate(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.stop_climate, vehicle_id)

    async def start_charge(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.start_charge, vehicle_id)

    async def stop_charge(self, vehicle_id: str) -> None:
        await self._with_retry(self._auth.client.stop_charge, vehicle_id)

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        await self._with_retry(
            self._auth.client.set_charge_limits,
            vehicle_id=vehicle_id, ac_limit=ac, dc_limit=dc,
        )

    async def check_action_status(self, vehicle_id: str) -> bool:
        return await self._with_retry(self._auth.client.check_last_action_finished, vehicle_id)

    # ── Lifecycle ──────────────────────────────────────────────────

    async def close(self) -> None:
        await super().close()
        await self._auth.client.close()

    # ── Kia-Specific Status Parsing ────────────────────────────────

    @staticmethod
    def _parse_status(raw: dict) -> dict:
        """Parse Kia's nested vehicle status into a flat, normalized dict."""
        vs = _deep_get(raw, "lastVehicleInfo.vehicleStatusRpt.vehicleStatus", {})
        ev = vs.get("evStatus", {})
        loc = _deep_get(raw, "lastVehicleInfo.location.coord", {})
        climate = vs.get("climate", {})
        doors = vs.get("doorStatus", {})
        drv = _safe_list_get(ev.get("drvDistance", []), 0, {})
        range_info = drv.get("rangeByFuel", {})

        # Charge time remaining
        charge_times = ev.get("remainChargeTime", [])
        charge_minutes = None
        if charge_times:
            charge_minutes = _deep_get(charge_times[0], "timeInterval.value")

        # Charge limits
        target_soc = ev.get("targetSOC", [])
        ac_limit = dc_limit = None
        for soc in target_soc:
            if soc.get("plugType") == 0:
                dc_limit = soc.get("targetSOClevel")
            elif soc.get("plugType") == 1:
                ac_limit = soc.get("targetSOClevel")

        return {
            "battery_percent": ev.get("batteryStatus"),
            "is_charging": ev.get("batteryCharge"),
            "is_plugged_in": ev.get("batteryPlugin"),
            "battery_preconditioning": ev.get("batteryPrecondition"),
            "charge_remaining_minutes": charge_minutes,
            "charge_limits": {"ac": ac_limit, "dc": dc_limit},
            "ev_range_miles": _deep_get(range_info, "evModeRange.value"),
            "fuel_range_miles": _deep_get(range_info, "gasModeRange.value"),
            "total_range_miles": _deep_get(range_info, "totalAvailableRange.value"),
            "doors_locked": vs.get("doorLock"),
            "doors": {
                "front_left": doors.get("frontLeft"),
                "front_right": doors.get("frontRight"),
                "back_left": doors.get("backLeft"),
                "back_right": doors.get("backRight"),
                "trunk": doors.get("trunk"),
                "hood": doors.get("hood"),
            },
            "engine_on": vs.get("engine"),
            "climate_on": climate.get("airCtrl"),
            "climate_temp": _deep_get(climate, "airTemp.value"),
            "defrost_on": climate.get("defrost"),
            "location": {"lat": loc.get("lat"), "lon": loc.get("lon")},
            "odometer": _deep_get(
                raw, "vehicleConfig.vehicleDetail.vehicle.mileage"
            ),
            "battery_12v_percent": _deep_get(vs, "batteryStatus.stateOfCharge"),
            "tire_pressure_warning": _deep_get(vs, "tirePressure.all"),
            "low_fuel_light": vs.get("lowFuelLight"),
            "last_synced": _deep_get(vs, "syncDate.utc"),
        }

# ── Helpers ─────────────────────────────────────────────────────────

def _deep_get(data: dict, path: str, default=None):
    """Safely traverse nested dicts: _deep_get(d, 'a.b.c') == d['a']['b']['c']."""
    keys = path.split(".")
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return default
        if data is None:
            return default
    return data

def _safe_list_get(lst: list, idx: int, default=None):
    try:
        return lst[idx]
    except (IndexError, TypeError):
        return default
