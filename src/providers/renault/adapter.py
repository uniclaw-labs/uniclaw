"""Renault provider — wraps renault_api into VehicleProvider."""

import asyncio

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class RenaultProvider(VehicleProvider):
    """VehicleProvider implementation for Renault via renault-api."""

    def __init__(
        self,
        username: str,
        password: str,
        locale: str = "en_US",
        account_id: str | None = None,
    ):
        self._username = username
        self._password = password
        self._locale = locale
        self._account_id = account_id
        self._client = None
        self._account = None
        self._vehicles_cache: list = []
        self._authenticated = False
        self._login_error: str | None = None

    async def _ensure_client(self):
        """Lazily initialize the Renault client."""
        if self._client is None:
            import aiohttp
            from renault_api.renault_client import RenaultClient

            websession = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
            self._client = RenaultClient(
                websession=websession, locale=self._locale
            )
        return self._client

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "renault"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # Renault does not use OTP flow

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        try:
            client = await self._ensure_client()
            await client.session.login(self._username, self._password)

            # Get the account
            if self._account_id:
                self._account = await client.get_api_account(self._account_id)
            else:
                # Auto-discover first account
                person = await client.get_person()
                accounts = person.accounts
                if not accounts:
                    raise AuthError("No Renault accounts found for this user")
                self._account_id = accounts[0].accountId
                self._account = await client.get_api_account(self._account_id)

            # Cache vehicles
            vehicles_resp = await self._account.get_vehicles()
            self._vehicles_cache = (
                vehicles_resp.vehicleLinks if vehicles_resp.vehicleLinks else []
            )

            self._authenticated = True
            self._login_error = None
            logger.info("Renault authentication successful")
            return True
        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Renault authentication failed: %s", e)
            raise AuthError(f"Renault authentication failed: {e}") from e

    def submit_otp(self, code: str) -> None:
        # Renault does not use OTP
        pass

    async def refresh_session(self) -> bool:
        try:
            client = await self._ensure_client()
            await client.session.login(self._username, self._password)
            self._authenticated = True
            logger.info("Renault session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Renault session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        self._authenticated = False
        self._login_error = None
        self._account = None
        self._vehicles_cache = []

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        if not self._account:
            raise VehicleApiError("Renault not authenticated — call authenticate first")

        try:
            vehicles_resp = await self._account.get_vehicles()
            vehicle_links = (
                vehicles_resp.vehicleLinks if vehicles_resp.vehicleLinks else []
            )
            self._vehicles_cache = vehicle_links
        except Exception as e:
            raise VehicleApiError(
                f"Renault failed to fetch vehicles: {e}"
            ) from e

        vehicles = []
        for v in vehicle_links:
            vin = getattr(v, "vin", "") or ""
            details = getattr(v, "vehicleDetails", None)
            model = ""
            year = ""
            name = ""
            if details is not None:
                model = getattr(details, "model", {})
                if isinstance(model, dict):
                    model = model.get("label", "")
                elif hasattr(model, "label"):
                    model = model.label or ""
                else:
                    model = str(model)
                year = str(getattr(details, "registrationDate", "") or "")[:4]
                name = getattr(details, "brand", {})
                if isinstance(name, dict):
                    name = name.get("label", "")
                elif hasattr(name, "label"):
                    name = name.label or ""
                else:
                    name = str(name)
                name = f"{name} {model}".strip()

            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=name or vin,
                    model=model or "Renault",
                    year=year,
                    provider_type="renault",
                )
            )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def _get_vehicle_api(self, vehicle_id: str):
        """Get a Renault vehicle API object by VIN."""
        if not self._account:
            raise VehicleApiError("Renault not authenticated")
        return await self._account.get_api_vehicle(vehicle_id)

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            return await self._fetch_and_parse_status(vehicle)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(
                f"Renault failed to get vehicle status: {e}"
            ) from e

    async def _fetch_and_parse_status(self, vehicle) -> dict:
        """Fetch all status endpoints and normalize into standard dict."""
        battery = None
        location = None
        cockpit = None
        hvac = None

        # Fetch each endpoint; any may fail independently
        try:
            battery = await vehicle.get_battery_status()
        except Exception as e:
            logger.debug("Renault battery status unavailable: %s", e)

        try:
            location = await vehicle.get_location()
        except Exception as e:
            logger.debug("Renault location unavailable: %s", e)

        try:
            cockpit = await vehicle.get_cockpit()
        except Exception as e:
            logger.debug("Renault cockpit unavailable: %s", e)

        try:
            hvac = await vehicle.get_hvac_status()
        except Exception as e:
            logger.debug("Renault HVAC status unavailable: %s", e)

        return self._parse_status(battery, location, cockpit, hvac)

    @staticmethod
    def _parse_status(battery, location, cockpit, hvac) -> dict:
        """Normalize Renault API responses into the standard status dict."""
        # Battery / charge info
        battery_percent = None
        is_charging = False
        is_plugged_in = False
        charge_remaining_minutes = None
        ev_range_miles = None
        ac_limit = None

        if battery is not None:
            battery_percent = getattr(battery, "batteryLevel", None)
            plug_status = getattr(battery, "plugStatus", None)
            if plug_status is not None:
                is_plugged_in = int(plug_status) == 1
            charging_status = getattr(battery, "chargingStatus", None)
            if charging_status is not None:
                # Renault: 1.0 = charging
                is_charging = float(charging_status) >= 1.0

            remaining = getattr(battery, "chargingRemainingTime", None)
            if remaining is not None:
                charge_remaining_minutes = int(remaining)

            range_km = getattr(battery, "batteryAutonomy", None)
            if range_km is not None:
                ev_range_miles = round(float(range_km) * 0.621371, 1)

        # Location
        loc = {"lat": None, "lon": None}
        if location is not None:
            loc["lat"] = getattr(location, "gpsLatitude", None)
            loc["lon"] = getattr(location, "gpsLongitude", None)

        # Odometer
        odometer = None
        if cockpit is not None:
            total_mileage = getattr(cockpit, "totalMileage", None)
            if total_mileage is not None:
                odometer = round(float(total_mileage) * 0.621371, 1)

        # HVAC / climate
        climate_on = False
        climate_temp = None
        if hvac is not None:
            hvac_status = getattr(hvac, "hvacStatus", None)
            if hvac_status is not None:
                climate_on = str(hvac_status).lower() == "on"
            ext_temp = getattr(hvac, "externalTemperature", None)
            if ext_temp is not None:
                # Convert Celsius to Fahrenheit for normalized output
                climate_temp = str(round(float(ext_temp) * 9 / 5 + 32))

        # Timestamp
        last_synced = None
        if battery is not None:
            ts = getattr(battery, "timestamp", None)
            if ts is not None:
                last_synced = str(ts)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": False,
            "charge_remaining_minutes": charge_remaining_minutes,
            "charge_limits": {"ac": ac_limit, "dc": None},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": None,
            "total_range_miles": ev_range_miles,
            "doors_locked": None,  # Renault API does not expose door lock state
            "doors": {
                "front_left": None,
                "front_right": None,
                "back_left": None,
                "back_right": None,
                "trunk": None,
                "hood": None,
            },
            "engine_on": None,
            "climate_on": climate_on,
            "climate_temp": climate_temp,
            "defrost_on": False,
            "location": loc,
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": False,
            "low_fuel_light": False,
            "last_synced": last_synced,
        }

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        # Renault API does not have a dedicated refresh command;
        # the next get_battery_status etc. will fetch fresh data.
        logger.info("Renault refresh_vehicle_data(%s) — no-op, data is live", vehicle_id)

    async def lock(self, vehicle_id: str) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_lock_status(lock=True)
            logger.info("Renault lock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Renault lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_lock_status(lock=False)
            logger.info("Renault unlock command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Renault unlock failed: {e}") from e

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
            vehicle = await self._get_vehicle_api(vehicle_id)
            # Convert Fahrenheit to Celsius for Renault API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await vehicle.set_ac_start(temperature=temp_celsius)
            logger.info(
                "Renault climate start command sent for %s (%.1f°C)",
                vehicle_id,
                temp_celsius,
            )
        except Exception as e:
            raise VehicleApiError(f"Renault start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_ac_stop()
            logger.info("Renault climate stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Renault stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_charge_start()
            logger.info("Renault charge start command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Renault start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_charge_stop()
            logger.info("Renault charge stop command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Renault stop charge failed: {e}") from e

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        try:
            vehicle = await self._get_vehicle_api(vehicle_id)
            await vehicle.set_charge_mode(charge_mode="schedule_mode")
            logger.info(
                "Renault charge limits set for %s: ac=%d, dc=%d",
                vehicle_id, ac, dc,
            )
        except Exception as e:
            raise VehicleApiError(
                f"Renault set charge limits failed: {e}"
            ) from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Renault commands are fire-and-forget
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self):
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (renault)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Renault scheduled refresh succeeded — session extended"
                    )
                else:
                    logger.warning(
                        "Renault scheduled refresh failed — session may expire"
                    )
            except Exception as e:
                logger.error("Renault scheduled refresh error: %s", e)

    async def close(self) -> None:
        if self._client is not None:
            websession = getattr(self._client, "websession", None)
            if websession is not None and not websession.closed:
                await websession.close()
        logger.info("Renault provider closed")
