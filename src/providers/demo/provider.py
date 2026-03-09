"""Demo vehicle provider — fake vehicles for testing and development."""

from uniclaw.logging import get_logger
from datetime import datetime, timezone

from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

_DEMO_VEHICLES = [
    VehicleInfo(
        id="demo-ev-001",
        name="Demo EV",
        model="Model X",
        year="2025",
        provider_type="demo",
    ),
    VehicleInfo(
        id="demo-sedan-002",
        name="Demo Sedan",
        model="Accord",
        year="2024",
        provider_type="demo",
    ),
]

_DEMO_STATUS = {
    "demo-ev-001": {
        "battery_percent": 75,
        "is_charging": False,
        "is_plugged_in": 0,
        "battery_preconditioning": False,
        "charge_remaining_minutes": None,
        "charge_limits": {"ac": 80, "dc": 90},
        "ev_range_miles": 210.0,
        "fuel_range_miles": None,
        "total_range_miles": 210.0,
        "doors_locked": True,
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
        "climate_temp": "72",
        "defrost_on": False,
        "location": {"lat": 37.4988, "lon": -122.2536},
        "odometer": 8500,
        "battery_12v_percent": 95,
        "tire_pressure_warning": False,
        "low_fuel_light": False,
    },
    "demo-sedan-002": {
        "battery_percent": None,
        "is_charging": None,
        "is_plugged_in": None,
        "battery_preconditioning": None,
        "charge_remaining_minutes": None,
        "charge_limits": {"ac": None, "dc": None},
        "ev_range_miles": None,
        "fuel_range_miles": 320.0,
        "total_range_miles": 320.0,
        "doors_locked": False,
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
        "climate_temp": "68",
        "defrost_on": False,
        "location": {"lat": 34.0522, "lon": -118.2437},
        "odometer": 22100,
        "battery_12v_percent": 88,
        "tire_pressure_warning": False,
        "low_fuel_light": False,
    },
}


class DemoProvider(VehicleProvider):
    """Fake provider for testing and development. Always authenticated."""

    def __init__(self):
        self._vehicles = list(_DEMO_VEHICLES)

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "demo"

    @property
    def authenticated(self) -> bool:
        return True

    @property
    def otp_pending(self) -> bool:
        return False

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return None

    # ── Auth (no-ops) ──────────────────────────────────────────────

    async def _do_authenticate(self) -> bool:
        return True

    def submit_otp(self, code: str) -> None:
        pass

    async def refresh_session(self) -> bool:
        return True

    def invalidate(self) -> None:
        pass

    def get_auth_status(self) -> dict:
        return {
            "authenticated": True,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": None,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        return list(self._vehicles)

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        status = _DEMO_STATUS.get(vehicle_id, _DEMO_STATUS["demo-ev-001"]).copy()
        status["last_synced"] = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        return status

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        logger.info("[demo] refresh_vehicle_data(%s)", vehicle_id)

    async def lock(self, vehicle_id: str) -> None:
        logger.info("[demo] lock(%s)", vehicle_id)

    async def unlock(self, vehicle_id: str) -> None:
        logger.info("[demo] unlock(%s)", vehicle_id)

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
        logger.info("[demo] start_climate(%s, temp=%d)", vehicle_id, temp)

    async def stop_climate(self, vehicle_id: str) -> None:
        logger.info("[demo] stop_climate(%s)", vehicle_id)

    async def start_charge(self, vehicle_id: str) -> None:
        logger.info("[demo] start_charge(%s)", vehicle_id)

    async def stop_charge(self, vehicle_id: str) -> None:
        logger.info("[demo] stop_charge(%s)", vehicle_id)

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        logger.info("[demo] set_charge_limits(%s, ac=%d, dc=%d)", vehicle_id, ac, dc)

    async def check_action_status(self, vehicle_id: str) -> bool:
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        pass  # Demo provider doesn't need keepalive

    async def close(self) -> None:
        await super().close()
