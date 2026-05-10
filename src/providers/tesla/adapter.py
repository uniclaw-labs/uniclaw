"""Tesla Fleet API provider — wraps tesla_fleet_api into VehicleProvider."""

from datetime import UTC, timedelta

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

# Pre-import exception classes so they are resolved once at module load time.
# Lazy per-call imports are fragile under pytest-xdist: a parallel worker that
# has sys.modules["tesla_fleet_api"] replaced by a MagicMock (e.g. because a
# previous test patched it and the fixture cleanup ran in a different order)
# would cause "ModuleNotFoundError: 'tesla_fleet_api' is not a package" deep
# inside method bodies.  Binding the classes here, before any test can touch
# sys.modules, avoids that entirely.
try:
    from tesla_fleet_api.exceptions import OAuthExpired as _OAuthExpired
    from tesla_fleet_api.exceptions import PreconditionFailed as _PreconditionFailed
except ImportError:  # tesla_fleet_api not installed (e.g. CI without extra deps)

    class _OAuthExpired(Exception):  # type: ignore[no-redef]
        pass

    class _PreconditionFailed(Exception):  # type: ignore[no-redef]
        pass


def _update_env_token(env_path: str, key: str, value: str) -> None:
    """Overwrite a KEY=value line in the .env file (plain-text, no encryption)."""
    import os
    import re

    if not os.path.exists(env_path):
        return
    with open(env_path) as fh:
        lines = fh.readlines()
    new_line = f"{key}={value}\n"
    replaced = False
    out = []
    for line in lines:
        if re.match(rf"^{re.escape(key)}=", line):
            out.append(new_line)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(new_line)
    with open(env_path, "w") as fh:
        fh.writelines(out)


def _sum_energy_history(resp: object) -> dict:
    """Aggregate a Tesla calendar_history response into a single-period summary.

    Tesla returns Wh values per ``time_series`` entry; we sum them and convert
    to kWh for the frontend.  Returns all-None if the response is an error or
    missing.

    Field mapping (all in Wh → kWh after division by 1000):
      generated_kwh         ← solar_energy_exported
      home_used_kwh         ← sum of consumer_energy_imported_from_*
      battery_charged_kwh   ← battery_energy_imported_from_solar + _from_grid + _from_generator
      battery_discharged_kwh← battery_energy_exported
      grid_imported_kwh     ← grid_energy_imported
      grid_exported_kwh     ← grid_energy_exported_from_solar + _from_battery + _from_generator
    """
    _null = {
        "generated_kwh": None,
        "home_used_kwh": None,
        "battery_charged_kwh": None,
        "battery_discharged_kwh": None,
        "grid_imported_kwh": None,
        "grid_exported_kwh": None,
    }
    if not isinstance(resp, dict):
        return _null

    series = resp.get("response", {}).get("time_series") or []
    if not series:
        return _null

    def _s(field: str) -> float:
        return sum(float(row.get(field) or 0) for row in series)

    solar_wh = _s("solar_energy_exported")
    home_wh = (
        _s("consumer_energy_imported_from_solar")
        + _s("consumer_energy_imported_from_grid")
        + _s("consumer_energy_imported_from_battery")
        + _s("consumer_energy_imported_from_generator")
    )
    bat_charged_wh = (
        _s("battery_energy_imported_from_solar")
        + _s("battery_energy_imported_from_grid")
        + _s("battery_energy_imported_from_generator")
    )
    bat_discharged_wh = _s("battery_energy_exported")
    grid_in_wh = _s("grid_energy_imported")
    grid_out_wh = (
        _s("grid_energy_exported_from_solar")
        + _s("grid_energy_exported_from_battery")
        + _s("grid_energy_exported_from_generator")
    )

    def _kwh(wh: float) -> float:
        return round(wh / 1000, 3)

    return {
        "generated_kwh": _kwh(solar_wh),
        "home_used_kwh": _kwh(home_wh),
        "battery_charged_kwh": _kwh(bat_charged_wh),
        "battery_discharged_kwh": _kwh(bat_discharged_wh),
        "grid_imported_kwh": _kwh(grid_in_wh),
        "grid_exported_kwh": _kwh(grid_out_wh),
    }


class TeslaProvider(VehicleProvider):
    """VehicleProvider implementation for Tesla Fleet API."""

    def __init__(
        self,
        access_token: str = "",
        refresh_token: str = "",
        client_id: str = "",
        client_secret: str = "",
        fleet_region: str = "NA",
        fleet_domain: str = "",
        token_cache_path: str = "",
    ):
        self._token_cache_path = token_cache_path
        # Load fresher tokens from cache file if present (survives `:ro` .env mount)
        cached = self._load_token_cache()
        self._access_token = cached.get("access_token") or access_token
        self._refresh_token = cached.get("refresh_token") or refresh_token
        self._client_id = client_id
        self._client_secret = client_secret
        self._fleet_region = fleet_region
        self._fleet_domain = fleet_domain
        self._api = None
        self._authenticated = False
        self._login_error: str | None = None

    def _load_token_cache(self) -> dict:
        """Load tokens from the JSON cache file; return {} on any error."""
        if not self._token_cache_path:
            return {}
        try:
            import json
            from pathlib import Path

            p = Path(self._token_cache_path)
            if p.exists():
                data = json.loads(p.read_text())
                logger.info("Tesla: loaded cached tokens from %s", self._token_cache_path)
                return data
        except Exception as e:
            logger.warning("Tesla: could not load token cache: %s", e)
        return {}

    def _save_token_cache(self) -> None:
        """Persist current access/refresh tokens to the JSON cache file."""
        if not self._token_cache_path:
            return
        try:
            import json
            from pathlib import Path

            p = Path(self._token_cache_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(
                    {
                        "access_token": self._access_token,
                        "refresh_token": self._refresh_token,
                    }
                )
            )
            logger.info("Tesla: token cache saved to %s", self._token_cache_path)
        except Exception as e:
            logger.warning("Tesla: could not save token cache: %s", e)

    # Prefix used to tag energy-site IDs so commands can route correctly.
    _ENERGY_PREFIX = "energy_"

    def _ensure_api(self):
        """Lazily initialize the Tesla Fleet API client."""
        if self._api is None:
            if not self._access_token:
                raise AuthError(
                    "No Tesla access token available. "
                    "Set TESLA_ACCESS_TOKEN in your .env or run the Fleet API registration flow."
                )
            from tesla_fleet_api import TeslaFleetApi

            # session=None causes the library to create its own aiohttp.ClientSession.
            # region must be lowercase ('na', 'eu', 'cn').
            self._api = TeslaFleetApi(
                None,
                access_token=self._access_token,
                region=self._fleet_region.lower(),
            )
        return self._api

    async def _try_refresh_token(self) -> bool:
        """Attempt to refresh the access token using the stored refresh token.

        Returns True if a new token was obtained and the API client updated.
        The caller is responsible for retrying the original request.
        """
        if not self._refresh_token:
            logger.warning("Tesla token expired and no refresh_token is available")
            return False
        if not (self._client_id and self._client_secret):
            logger.warning("Tesla token expired but OAuth app config is absent — cannot refresh")
            return False
        try:
            from .fleet_auth import FleetAPIAuthenticator

            auth = FleetAPIAuthenticator(self._client_id, self._client_secret, self._fleet_region)
            token_data = await auth.refresh_access_token(self._refresh_token)
            self._access_token = token_data["access_token"]
            # Tesla rotates the refresh token on each use — persist the new one.
            self._refresh_token = token_data.get("refresh_token", self._refresh_token)
            self._api = None  # Force re-initialisation with the new token
            logger.info("Tesla access token refreshed successfully")
            # Persist new tokens to the writable cache file so they survive restarts.
            # The .env is mounted :ro in Docker so we cannot write there directly.
            self._save_token_cache()
            return True
        except Exception as e:
            logger.error("Tesla token refresh failed: %s", e)
            return False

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

    async def _do_authenticate(self) -> bool:
        # If we have only client credentials (no stored user token), register the app
        # domain and prompt the user to sign in via the desktop OAuth2 flow.
        # A partner token cannot call products() and must NOT be used as a working token.
        if not self._access_token and self._client_id and self._client_secret:
            try:
                from .fleet_auth import FleetAPIAuthenticator

                auth = FleetAPIAuthenticator(
                    self._client_id, self._client_secret, self._fleet_region
                )
                await auth.register_app(domain=self._fleet_domain or "localhost")
                logger.info("Tesla Fleet API: app registered — awaiting user OAuth2 authorization")
            except Exception as e:
                logger.warning("Tesla Fleet API app registration failed (non-fatal): %s", e)
            self._authenticated = False
            self._login_error = (
                "User authorization required — click 'Connect' to sign in with your Tesla account"
            )
            return False

        try:
            api = self._ensure_api()
            # Verify the token works by fetching the products list (includes cars +
            # energy sites such as Powerwalls).
            await api.products()
            self._authenticated = True
            self._login_error = None
            logger.info("Tesla authentication successful")
            return True
        except _OAuthExpired as e:
            # Expired at auth time — try to refresh immediately
            if await self._try_refresh_token():
                try:
                    api = self._ensure_api()
                    await api.products()
                    self._authenticated = True
                    self._login_error = None
                    logger.info("Tesla authentication successful after token rotation")
                    return True
                except Exception as retry_err:
                    self._authenticated = False
                    self._login_error = str(retry_err)
                    raise AuthError(
                        f"Tesla authentication failed after token rotation: {retry_err}"
                    ) from retry_err
            self._authenticated = False
            self._login_error = str(e)
            raise AuthError(f"Tesla authentication failed: {e}") from e
        except _PreconditionFailed:
            # PreconditionFailed means products() refused the request — typically the
            # Fleet API app isn't fully registered (run register_app.py), or the
            # token lacks the required scopes.  The tokens themselves are valid;
            # do NOT raise so the OAuth callback can still return them to the caller.
            self._authenticated = False
            self._login_error = (
                "Fleet API precondition not met — run register_app.py to register your app domain"
            )
            logger.warning(
                "Tesla Fleet: PreconditionFailed from products() — "
                "app may not be registered. Tokens are saved; run register_app.py."
            )
            return False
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
            await api.products()
            self._authenticated = True
            logger.info("Tesla session refreshed")
            return True
        except _OAuthExpired:
            if await self._try_refresh_token():
                try:
                    api = self._ensure_api()
                    await api.products()
                    self._authenticated = True
                    logger.info("Tesla session refreshed after token rotation")
                    return True
                except Exception as retry_err:
                    self._authenticated = False
                    self._login_error = str(retry_err)
                    logger.error("Tesla session refresh failed after token rotation: %s", retry_err)
                    return False
            self._authenticated = False
            self._login_error = "OAuthExpired — token refresh unavailable"
            logger.error(
                "Tesla session refresh failed: OAuthExpired and refresh token not available"
            )
            return False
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
        """Return all Tesla products: cars AND energy sites (Powerwalls, Solar, etc.).

        Uses GET /api/1/products which is the only endpoint that returns both
        vehicle and energy-site records in a single call.  Energy sites are
        tagged with the ``energy_`` prefix so command routing can distinguish
        them from cars.
        """
        try:
            api = self._ensure_api()
            resp = await api.products()
            products = resp.get("response", [])
        except Exception as e:
            raise VehicleApiError(f"Tesla failed to fetch products: {e}") from e

        vehicles: list[VehicleInfo] = []
        for item in products:
            energy_site_id = item.get("energy_site_id")
            if energy_site_id is not None:
                # Energy product: Powerwall, Solar, Megapack, etc.
                resource_type = item.get("resource_type", "energy")
                vehicles.append(
                    VehicleInfo(
                        id=f"{self._ENERGY_PREFIX}{energy_site_id}",
                        name=item.get("site_name", f"Tesla {resource_type.title()}"),
                        model=resource_type,
                        year="",
                        provider_type="tesla",
                    )
                )
            else:
                # Conventional vehicle (car/truck)
                vehicles.append(
                    VehicleInfo(
                        id=str(item.get("id", "")),
                        name=item.get("display_name", ""),
                        model=item.get("vehicle_type", item.get("vin", "")[:4]),
                        year=str(item.get("year", "")),
                        provider_type="tesla",
                    )
                )
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        try:
            return await self._get_vehicle_status_inner(vehicle_id)
        except _OAuthExpired:
            if await self._try_refresh_token():
                return await self._get_vehicle_status_inner(vehicle_id)
            raise VehicleApiError("Tesla token expired and could not be refreshed")
        except Exception as e:
            raise VehicleApiError(f"Tesla failed to get vehicle status: {e}") from e

    async def _get_vehicle_status_inner(self, vehicle_id: str) -> dict:
        api = self._ensure_api()
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            site_id = int(vehicle_id[len(self._ENERGY_PREFIX) :])
            site = api.energySites.create(site_id)

            import asyncio as _asyncio

            # Fetch live_status and site_info first to get the installation timezone.
            # Using the site's own timezone for date calculations avoids off-by-one day
            # errors when the container runs in UTC but the Powerwall is in a different tz.
            live_resp_pre, info_resp_pre = await _asyncio.gather(
                site.live_status(),
                site.site_info(),
                return_exceptions=True,
            )

            # Resolve the site timezone — fall back to UTC if unavailable.
            _site_tz_name = "UTC"
            if isinstance(info_resp_pre, dict):
                _site_tz_name = (
                    info_resp_pre.get("response", {}).get("installation_time_zone") or "UTC"
                )

            import zoneinfo as _zi
            from datetime import datetime

            try:
                _local_tz = _zi.ZoneInfo(_site_tz_name)
            except Exception:
                _local_tz = UTC

            today = datetime.now(_local_tz).date()
            # Tesla calendar_history requires full ISO 8601 datetimes; pass the site tz
            # so Tesla aligns aggregation buckets to the correct calendar day.
            end_dt = f"{today.isoformat()}T23:59:59.999Z"
            day_start = f"{today.isoformat()}T00:00:00.000Z"
            week_start = f"{(today - timedelta(days=today.weekday())).isoformat()}T00:00:00.000Z"
            month_start = f"{today.replace(day=1).isoformat()}T00:00:00.000Z"

            results = await _asyncio.gather(
                site.energy_history(
                    period="day", start_date=day_start, end_date=end_dt, time_zone=_site_tz_name
                ),
                site.energy_history(
                    period="week", start_date=week_start, end_date=end_dt, time_zone=_site_tz_name
                ),
                site.energy_history(
                    period="month", start_date=month_start, end_date=end_dt, time_zone=_site_tz_name
                ),
                return_exceptions=True,
            )
            live_resp, info_resp = live_resp_pre, info_resp_pre
            hist_day, hist_week, hist_month = results

            live = live_resp.get("response", {}) if isinstance(live_resp, dict) else {}
            info = info_resp.get("response", {}) if isinstance(info_resp, dict) else {}

            # If live_status or site_info failed with OAuthExpired, re-raise so the
            # outer get_vehicle_status() can refresh the token and retry.
            for _res in (live_resp, info_resp):
                if isinstance(_res, _OAuthExpired):
                    raise _res

            # Log any energy_history failures so they're visible in the backend logs
            for label, res in (("day", hist_day), ("week", hist_week), ("month", hist_month)):
                if isinstance(res, Exception):
                    logger.warning(
                        "Tesla energy_history(%s) failed: %s: %s", label, type(res).__name__, res
                    )

            status = self._parse_energy_status(live, info)
            status["energy"] = {
                "periods": {
                    "today": _sum_energy_history(hist_day),
                    "week": _sum_energy_history(hist_week),
                    "month": _sum_energy_history(hist_month),
                }
            }
            return status
        else:
            resp = await api.vehicles.createFleet(vehicle_id).vehicle_data()
            data = resp.get("response", {})
            return self._parse_status(data)

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        try:
            if vehicle_id.startswith(self._ENERGY_PREFIX):
                return  # Energy sites are always online; no wake-up needed
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).wake_up()
            logger.info("Tesla wake-up command sent for %s", vehicle_id)
        except Exception as e:
            raise VehicleApiError(f"Tesla failed to refresh vehicle data: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Lock is not supported for Tesla energy sites")
        try:
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).door_lock()
            logger.info("Tesla lock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Unlock is not supported for Tesla energy sites")
        try:
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).door_unlock()
            logger.info("Tesla unlock command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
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
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Climate control is not supported for Tesla energy sites")
        try:
            api = self._ensure_api()
            fleet = api.vehicles.createFleet(vehicle_id)
            # Convert Fahrenheit to Celsius for Tesla API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await fleet.set_temps(
                driver_temp=temp_celsius,
                passenger_temp=temp_celsius,
            )
            await fleet.auto_conditioning_start()

            if defrost:
                await fleet.set_preconditioning_max(on=True)

            # Seat heaters: Tesla uses seat indices 0-5
            seat_settings = [
                (0, driver_seat),
                (1, passenger_seat),
                (2, left_rear_seat),
                (4, right_rear_seat),
            ]
            for seat_idx, heat_level in seat_settings:
                if heat_level > 0:
                    await fleet.remote_seat_heater_request(
                        heater=seat_idx,
                        level=min(heat_level, 3),
                    )

            if steering_wheel_heat > 0:
                await fleet.remote_steering_wheel_heater_request(on=True)

            logger.info("Tesla climate start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Climate control is not supported for Tesla energy sites")
        try:
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).auto_conditioning_stop()
            logger.info("Tesla climate stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Use start_charge on your car, not on the Powerwall")
        try:
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).charge_start()
            logger.info("Tesla charge start command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Use stop_charge on your car, not on the Powerwall")
        try:
            api = self._ensure_api()
            await api.vehicles.createFleet(vehicle_id).charge_stop()
            logger.info("Tesla charge stop command sent for %s", vehicle_id)
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla stop charge failed: {e}") from e

    async def set_charge_limits(self, vehicle_id: str, ac: int, dc: int) -> None:
        if vehicle_id.startswith(self._ENERGY_PREFIX):
            raise VehicleApiError("Use set_charge_limits on your car, not on the Powerwall")
        try:
            api = self._ensure_api()
            # Tesla has a single charge limit (percent)
            await api.vehicles.createFleet(vehicle_id).set_charge_limit(percent=ac)
            logger.info(
                "Tesla charge limit set for %s: ac=%d, dc=%d",
                vehicle_id,
                ac,
                dc,
            )
        except VehicleApiError:
            raise
        except Exception as e:
            raise VehicleApiError(f"Tesla set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        # Tesla commands are fire-and-forget via Fleet API
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def close(self) -> None:
        await super().close()
        if self._api is not None and hasattr(self._api, "close"):
            await self._api.close()
        logger.info("Tesla provider closed")

    # ── Tesla-Specific Status Parsing ──────────────────────────────

    @staticmethod
    def _parse_energy_status(live: dict, info: dict) -> dict:
        """Parse Powerwall live_status + site_info into a normalized status dict."""
        # ── Real-time power flow (watts) ───────────────────────────
        solar_w = live.get("solar_power", 0) or 0
        battery_w = live.get("battery_power", 0) or 0  # negative = charging
        load_w = live.get("load_power", 0) or 0
        grid_w = live.get("grid_power", 0) or 0  # negative = exporting
        generator_w = live.get("generator_power", 0) or 0
        pct_charged = live.get("percentage_charged")
        grid_status = live.get("grid_status", "")
        island_status = live.get("island_status", "")
        storm_mode = live.get("storm_mode_active", False)

        is_charging = battery_w < 0
        is_on_grid = island_status == "on_grid"
        is_exporting = grid_w < 0
        battery_flow = "charging" if is_charging else ("discharging" if battery_w > 0 else "idle")
        grid_flow = "exporting" if is_exporting else ("importing" if grid_w > 0 else "idle")

        # Self-powered estimate: fraction of home load met without grid import
        self_powered_pct: float | None = None
        if load_w > 0:
            grid_import = max(grid_w, 0)
            self_powered_pct = round(max(0.0, 1 - grid_import / load_w) * 100, 1)

        # ── Static site config ─────────────────────────────────────
        components = info.get("components", {})
        gateways = components.get("gateways", [])
        total_capacity_wh = sum(g.get("nameplate_energy_watts", 0) for g in gateways) or None

        backup_reserve_pct = info.get("backup_reserve_percent")
        operation_mode = info.get("default_real_mode", "")
        site_name = info.get("site_name", "")
        has_solar = components.get("solar", False)
        part_names = [g.get("part_name", "") for g in gateways]
        firmware_versions = [g.get("firmware_version", "") for g in gateways]

        return {
            # ── Cross-provider normalized fields ───────────────────
            "battery_percent": round(pct_charged, 1) if pct_charged is not None else None,
            "is_charging": is_charging,
            "is_plugged_in": True,
            "charge_remaining_minutes": None,
            "doors_locked": None,
            "climate_on": False,
            "climate_temp": None,
            "defrost_on": False,
            "location": None,
            "odometer": None,
            "ev_range": None,
            "ac_charge_limit": backup_reserve_pct,
            # ── Real-time power flow (VehicleStatus.power shape) ──
            "power": {
                "home_load_kw": round(load_w / 1000, 3),
                "solar_kw": round(solar_w / 1000, 3),
                "battery_kw": round(abs(battery_w) / 1000, 3),
                "grid_kw": round(abs(grid_w) / 1000, 3),
                "battery_flow": battery_flow,
                "grid_flow": grid_flow,
            },
            # ── Impact / sustainability (VehicleStatus.impact shape) ─
            "impact": {
                "self_powered_percent_estimate": self_powered_pct,
                "operation_mode": operation_mode,
                "storm_mode_active": storm_mode,
                "is_on_grid": is_on_grid,
                "grid_status": grid_status,
                "island_status": island_status,
            },
            # ── Static site config ─────────────────────────────────
            "site": {
                "name": site_name,
                "backup_reserve_pct": backup_reserve_pct,
                "total_capacity_kwh": round(total_capacity_wh / 1000, 1)
                if total_capacity_wh
                else None,
                "has_solar": has_solar,
                "hardware": part_names,
                "firmware": firmware_versions,
                "generator_kw": round(generator_w / 1000, 3),
            },
        }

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
        vehicle_state.get("tpms_pressure_fl")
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
            from datetime import datetime

            try:
                # Tesla timestamps are Unix milliseconds
                last_synced = datetime.fromtimestamp(timestamp / 1000, tz=UTC).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            except (TypeError, ValueError, OSError):
                last_synced = str(timestamp)

        return {
            "battery_percent": battery_percent,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged_in,
            "battery_preconditioning": charge_state.get("preconditioning_enabled", False),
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
