"""Tesla personal account provider using TeslaPy (OAuth2 reverse-engineered API).

Supports personal Tesla accounts via reverse-engineered API.
Also supports Powerwall, Solar, and other Tesla energy products.

NOTE: TeslaPy uses OAuth2 with browser-based auth. For headless environments,
we use cached tokens (saved after first manual auth) or email/password fallback.
"""

from pathlib import Path
from typing import Any

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

_POWERWALL_ID_PREFIX = "tesla_pw_"


class TeslaPyProvider(VehicleProvider):
    """VehicleProvider implementation for Tesla personal accounts using TeslaPy."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password  # Store for fallback auth
        self._api = None
        self._authenticated = False
        self._login_error: str | None = None

    def _ensure_api(self) -> Any:
        """Lazily initialize the TeslaPy client."""
        if self._api is None:
            try:
                from teslapy import Tesla
            except ImportError:
                raise AuthError("TeslaPy not installed. Install with: pip install TeslaPy")

            try:
                cache_dir = Path.home() / ".teslapy"
                cache_dir.mkdir(parents=True, exist_ok=True)
                cache_file = cache_dir / f"{self.username}.json"
                self._api = Tesla(self.username, cache_file=str(cache_file))
                logger.info("TeslaPy client initialized")
            except Exception as e:
                raise AuthError(f"Failed to initialize TeslaPy: {e}") from e

        return self._api

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "tesla_personal"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # TeslaPy handles OAuth2 internally

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def _do_authenticate(self) -> bool:
        """Authenticate using TeslaPy OAuth2 flow.

        For headless environments (Docker), attempts to use cached token.
        If no cache exists, falls back to email/password authentication.
        """
        try:
            api = self._ensure_api()

            # Try OAuth2 first - check if we already have a cached token
            cache_file = Path.home() / ".teslapy" / f"{self.username}.json"
            if cache_file.exists():
                logger.info("Using cached Tesla token")
                self._authenticated = self._verify_authentication(api)
                if self._authenticated:
                    return True

            # OAuth2 is required for TeslaPy
            logger.info("Starting Tesla OAuth2 authentication")
            try:
                # TeslaPy requires OAuth2 with browser interaction
                api.fetch_token()
                logger.info("OAuth2 authentication successful")
            except (EOFError, RuntimeError) as e:
                # EOF happens in headless environments (Docker)
                # User must authenticate through desktop app which has browser access
                self._login_error = str(e)
                logger.info(
                    "OAuth2 requires browser interaction. "
                    "Please authenticate through the desktop app. Error: %s",
                    e,
                )
                raise AuthError(
                    "Tesla OAuth2 requires browser-based authentication. "
                    "Please authenticate through the desktop app's provider setup."
                ) from e

            # Verify authentication by fetching vehicle list
            if self._verify_authentication(api):  # type: ignore
                self._authenticated = True
                self._login_error = None
                logger.info("Tesla authentication successful")
                return True
            else:
                msg = "Authentication succeeded but no vehicles found"
                self._login_error = msg
                raise AuthError(msg)

        except AuthError:
            raise
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("Tesla authentication failed: %s", e)
            raise AuthError(f"Tesla authentication failed: {e}") from e

    def _verify_authentication(self, api: Any) -> bool:
        """Verify authentication by probing account resources.

        Tesla personal accounts may have:
        - vehicles only
        - energy products only (Powerwall/Solar)
        - both
        """
        try:
            api.vehicle_list()
            return True
        except Exception as e:
            logger.warning("Vehicle probe failed during Tesla auth verification: %s", e)

        for probe in ("battery_list", "solar_list"):
            try:
                fn = getattr(api, probe, None)
                if callable(fn):
                    fn()
                    return True
            except Exception as e:
                logger.warning("%s probe failed during Tesla auth verification: %s", probe, e)

        return False

    @staticmethod
    def _safe_get(item: Any, key: str, default: Any = None) -> Any:
        """Read a key from dict-like TeslaPy objects safely."""
        if item is None:
            return default
        getter = getattr(item, "get", None)
        if callable(getter):
            try:
                return getter(key, default)
            except TypeError:
                try:
                    return getter(key)
                except Exception:
                    return default
            except Exception:
                return default
        return getattr(item, key, default)

    def _is_powerwall_id(self, resource_id: str) -> bool:
        return resource_id.startswith(_POWERWALL_ID_PREFIX)

    def _get_resource_id(self, item: Any, prefix: str = "") -> str:
        rid = (
            self._safe_get(item, "id")
            or self._safe_get(item, "energy_site_id")
            or self._safe_get(item, "site_id")
            or self._safe_get(item, "vin")
            or ""
        )
        rid = str(rid)
        return f"{prefix}{rid}" if prefix and rid else rid

    def _find_vehicle(self, vehicle_id: str) -> Any | None:
        api = self._ensure_api()
        for vehicle in api.vehicle_list():
            candidate_id = str(self._safe_get(vehicle, "id") or "")
            candidate_vin = str(self._safe_get(vehicle, "vin") or "")
            if vehicle_id in (candidate_id, candidate_vin):
                return vehicle
        return None

    def _find_powerwall(self, powerwall_id: str) -> Any | None:
        api = self._ensure_api()
        batteries = []
        battery_list = getattr(api, "battery_list", None)
        if callable(battery_list):
            batteries = battery_list() or []

        for battery in batteries:
            candidate_id = self._get_resource_id(battery, prefix=_POWERWALL_ID_PREFIX)
            if candidate_id == powerwall_id:
                return battery
        return None

    def _get_powerwall_status_payload(self, battery: Any) -> dict[str, Any]:
        status_payload: dict[str, Any] = {}
        for method_name in ("get_site_data", "get_site_info"):
            method = getattr(battery, method_name, None)
            if callable(method):
                try:
                    result = method()
                    if isinstance(result, dict):
                        status_payload = result
                        break
                except Exception:
                    continue

        if status_payload:
            return status_payload

        for method_name in ("battery_data", "get_battery_data"):
            method = getattr(battery, method_name, None)
            if callable(method):
                try:
                    result = method()
                    if isinstance(result, dict):
                        status_payload = result
                        break
                except Exception:
                    continue

        if not status_payload:
            api_method = getattr(battery, "api", None)
            if callable(api_method):
                for endpoint in ("STATUS", "site_status", "status"):
                    try:
                        result = api_method(endpoint)
                        if isinstance(result, dict):
                            status_payload = result
                            break
                    except Exception:
                        continue

        return status_payload

    def _get_vehicle_section(
        self,
        vehicle: Any,
        section: str,
        vehicle_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data_request = getattr(vehicle, "data_request", None)
        if callable(data_request):
            try:
                result = data_request(section)
                if isinstance(result, dict):
                    return result
            except Exception:
                pass

        if isinstance(vehicle_data, dict):
            response_payload = vehicle_data.get("response")
            if isinstance(response_payload, dict):
                response_section = response_payload.get(section)
                if isinstance(response_section, dict):
                    return response_section

            direct_section = vehicle_data.get(section)
            if isinstance(direct_section, dict):
                return direct_section

        cached_section = self._safe_get(vehicle, section)
        if isinstance(cached_section, dict):
            return cached_section

        return {}

    @staticmethod
    def _to_float(value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _normalize_power_value_kw(self, value: float | None) -> float | None:
        if value is None:
            return None
        # Tesla energy endpoints can report instantaneous power in watts.
        # Home Powerwall values over ~50 are very likely W, not kW.
        if abs(value) > 50.0:
            return value / 1000.0
        return value

    def _normalize_energy_value_kwh(self, value: float | None) -> float | None:
        if value is None:
            return None
        # Tesla energy endpoints can report period totals in Wh.
        # Values above 1000 are treated as Wh and converted to kWh.
        if abs(value) > 1000.0:
            return value / 1000.0
        return value

    def _first_numeric(self, payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
        for key in keys:
            if key in payload:
                value = self._to_float(payload.get(key))
                if value is not None:
                    return value
        return None

    def _extract_energy_period_metric(
        self,
        payload: dict[str, Any],
        period_aliases: tuple[str, ...],
        metric_aliases: tuple[str, ...],
    ) -> float | None:
        for period in period_aliases:
            for metric in metric_aliases:
                direct = self._to_float(payload.get(f"{metric}_{period}"))
                if direct is not None:
                    return self._normalize_energy_value_kwh(direct)
                reverse = self._to_float(payload.get(f"{period}_{metric}"))
                if reverse is not None:
                    return self._normalize_energy_value_kwh(reverse)

            nested = payload.get(period)
            if isinstance(nested, dict):
                nested_value = self._first_numeric(nested, metric_aliases)
                if nested_value is not None:
                    return self._normalize_energy_value_kwh(nested_value)

        for container_key in ("energy", "energy_summary", "periods"):
            container = payload.get(container_key)
            if not isinstance(container, dict):
                continue
            for period in period_aliases:
                period_data = container.get(period)
                if not isinstance(period_data, dict):
                    continue
                nested_value = self._first_numeric(period_data, metric_aliases)
                if nested_value is not None:
                    return self._normalize_energy_value_kwh(nested_value)

        return None

    def _sum_series_metric(
        self, series: list[dict[str, Any]], aliases: tuple[str, ...]
    ) -> float | None:
        total = 0.0
        found = False
        for row in series:
            if not isinstance(row, dict):
                continue
            value = self._first_numeric(row, aliases)
            if value is None:
                continue
            total += value
            found = True
        return total if found else None

    def _summarize_period_history(self, history: Any) -> dict[str, float | None] | None:
        if not isinstance(history, dict):
            return None

        totals = {
            "generated_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "solar_generated_kwh",
                        "generated_kwh",
                        "solar_generation_kwh",
                        "solar_energy_kwh",
                    ),
                )
            ),
            "home_used_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "home_consumed_kwh",
                        "consumed_kwh",
                        "load_consumed_kwh",
                        "site_consumed_kwh",
                        "usage_kwh",
                    ),
                )
            ),
            "battery_charged_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "battery_charged_kwh",
                        "battery_charge_kwh",
                        "charged_kwh",
                    ),
                )
            ),
            "battery_discharged_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "battery_discharged_kwh",
                        "battery_discharge_kwh",
                        "discharged_kwh",
                    ),
                )
            ),
            "grid_imported_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "grid_imported_kwh",
                        "grid_import_kwh",
                        "imported_kwh",
                        "import_kwh",
                    ),
                )
            ),
            "grid_exported_kwh": self._normalize_energy_value_kwh(
                self._first_numeric(
                    history,
                    (
                        "grid_exported_kwh",
                        "grid_export_kwh",
                        "exported_kwh",
                        "export_kwh",
                    ),
                )
            ),
        }

        if any(v is not None for v in totals.values()):
            return totals

        series = history.get("time_series") or history.get("series") or history.get("data")
        if not isinstance(series, list):
            return None

        return {
            "generated_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "solar_energy_exported",
                        "solar_generated_kwh",
                        "solar_generation_kwh",
                        "generated_kwh",
                    ),
                )
            ),
            "home_used_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "consumer_energy_imported",
                        "home_consumed_kwh",
                        "load_consumed_kwh",
                        "consumed_kwh",
                    ),
                )
            ),
            "battery_charged_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "battery_energy_imported",
                        "battery_charged_kwh",
                        "battery_charge_kwh",
                    ),
                )
            ),
            "battery_discharged_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "battery_energy_exported",
                        "battery_discharged_kwh",
                        "battery_discharge_kwh",
                    ),
                )
            ),
            "grid_imported_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "grid_energy_imported",
                        "grid_imported_kwh",
                        "grid_import_kwh",
                    ),
                )
            ),
            "grid_exported_kwh": self._normalize_energy_value_kwh(
                self._sum_series_metric(
                    series,
                    (
                        "grid_energy_exported",
                        "grid_exported_kwh",
                        "grid_export_kwh",
                    ),
                )
            ),
        }

    def _fetch_powerwall_period_history(
        self, battery: Any, period: str
    ) -> dict[str, float | None] | None:
        for method_name in ("get_calendar_history_data", "get_history_data"):
            method = getattr(battery, method_name, None)
            if not callable(method):
                continue
            try:
                result = method(kind="energy", period=period)
            except TypeError:
                try:
                    result = method(period=period)
                except Exception:
                    continue
            except Exception:
                continue

            summary = self._summarize_period_history(result)
            if summary is not None:
                return summary

        return None

    def _normalize_powerwall_energy(
        self, payload: dict[str, Any], battery: Any | None = None
    ) -> dict[str, Any]:
        periods: dict[str, dict[str, float | None]] = {}
        period_map: dict[str, tuple[str, ...]] = {
            "today": ("today", "day", "daily"),
            "week": ("week", "weekly"),
            "month": ("month", "monthly"),
        }

        period_api_map = {
            "today": "day",
            "week": "week",
            "month": "month",
        }

        for period_key, aliases in period_map.items():
            period_values = {
                "generated_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "solar_generated_kwh",
                        "generated_kwh",
                        "solar_generation_kwh",
                        "solar_energy_kwh",
                        "generation_kwh",
                    ),
                ),
                "home_used_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "home_consumed_kwh",
                        "consumed_kwh",
                        "load_consumed_kwh",
                        "site_consumed_kwh",
                        "usage_kwh",
                    ),
                ),
                "battery_charged_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "battery_charged_kwh",
                        "battery_charge_kwh",
                        "charged_kwh",
                    ),
                ),
                "battery_discharged_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "battery_discharged_kwh",
                        "battery_discharge_kwh",
                        "discharged_kwh",
                    ),
                ),
                "grid_imported_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "grid_imported_kwh",
                        "grid_import_kwh",
                        "imported_kwh",
                        "import_kwh",
                    ),
                ),
                "grid_exported_kwh": self._extract_energy_period_metric(
                    payload,
                    aliases,
                    (
                        "grid_exported_kwh",
                        "grid_export_kwh",
                        "exported_kwh",
                        "export_kwh",
                    ),
                ),
            }

            if battery is not None and any(v is None for v in period_values.values()):
                period_history = self._fetch_powerwall_period_history(
                    battery,
                    period_api_map[period_key],
                )
                if period_history:
                    for key, value in period_values.items():
                        if value is None:
                            period_values[key] = period_history.get(key)

            if period_values["home_used_kwh"] is None:
                generated = period_values["generated_kwh"]
                grid_imported = period_values["grid_imported_kwh"]
                battery_discharged = period_values["battery_discharged_kwh"]
                grid_exported = period_values["grid_exported_kwh"]
                battery_charged = period_values["battery_charged_kwh"]
                if (
                    generated is not None
                    and grid_imported is not None
                    and battery_discharged is not None
                    and grid_exported is not None
                    and battery_charged is not None
                ):
                    estimated_home_used = (
                        generated
                        + grid_imported
                        + battery_discharged
                        - grid_exported
                        - battery_charged
                    )
                    period_values["home_used_kwh"] = max(estimated_home_used, 0.0)

            periods[period_key] = period_values

        return {"periods": periods}

    def _normalize_powerwall_metrics(
        self, payload: dict[str, Any], battery: Any | None = None
    ) -> dict[str, Any]:
        home_load_kw = self._normalize_power_value_kw(
            self._first_numeric(
                payload,
                (
                    "load_power",
                    "site_load_power",
                    "home_load_power",
                ),
            )
        )
        solar_kw = self._normalize_power_value_kw(
            self._first_numeric(
                payload,
                (
                    "solar_power",
                    "site_solar_power",
                    "solar_generation_power",
                ),
            )
        )
        battery_kw = self._normalize_power_value_kw(
            self._first_numeric(
                payload,
                (
                    "battery_power",
                    "site_battery_power",
                ),
            )
        )
        grid_kw = self._normalize_power_value_kw(
            self._first_numeric(
                payload,
                (
                    "grid_power",
                    "site_grid_power",
                    "grid_services_power",
                ),
            )
        )

        battery_flow = "idle"
        if battery_kw is not None:
            if battery_kw > 0.05:
                battery_flow = "discharging"
            elif battery_kw < -0.05:
                battery_flow = "charging"

        grid_flow = "idle"
        if grid_kw is not None:
            if grid_kw > 0.05:
                grid_flow = "importing"
            elif grid_kw < -0.05:
                grid_flow = "exporting"

        operation_mode = payload.get("default_real_mode") or payload.get("operation")
        storm_mode_active = bool(payload.get("storm_mode_active", False))

        self_powered_percent_estimate = None
        if home_load_kw is not None and home_load_kw > 0 and grid_kw is not None:
            estimated = (1.0 - max(grid_kw, 0.0) / home_load_kw) * 100.0
            self_powered_percent_estimate = max(0.0, min(100.0, estimated))

        return {
            "power": {
                "home_load_kw": home_load_kw,
                "solar_kw": solar_kw,
                "battery_kw": battery_kw,
                "grid_kw": grid_kw,
                "battery_flow": battery_flow,
                "grid_flow": grid_flow,
            },
            "impact": {
                "self_powered_percent_estimate": self_powered_percent_estimate,
                "operation_mode": operation_mode,
                "storm_mode_active": storm_mode_active,
            },
            "energy": self._normalize_powerwall_energy(payload, battery=battery),
        }

    def submit_otp(self, code: str) -> None:
        # TeslaPy uses OAuth2 — no OTP flow
        pass

    async def refresh_session(self) -> bool:
        """Refresh authentication session."""
        try:
            api = self._ensure_api()
            # Verify session by fetching vehicles
            api.vehicle_list()
            self._authenticated = True
            logger.info("TeslaPy session refreshed")
            return True
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            logger.error("TeslaPy session refresh failed: %s", e)
            return False

    def invalidate(self) -> None:
        """Invalidate the current session."""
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

    def get_oauth_authorization_url(self) -> str:
        """Generate Tesla OAuth2 authorization URL for desktop/browser flow."""
        api = self._ensure_api()
        auth_url = api.authorization_url()
        if not auth_url:
            raise AuthError("Tesla OAuth authorization URL could not be generated")
        return str(auth_url)

    async def complete_oauth_callback(self, callback_url: str) -> bool:
        """Complete OAuth using redirected callback URL from Tesla auth page."""
        api = self._ensure_api()
        try:
            api.fetch_token(authorization_response=callback_url)
        except Exception as e:
            self._authenticated = False
            self._login_error = str(e)
            raise AuthError(f"Tesla OAuth callback exchange failed: {e}") from e

        self._authenticated = self._verify_authentication(api)
        if not self._authenticated:
            self._login_error = (
                "Tesla OAuth callback completed but account access could not be verified"
            )
            raise AuthError(self._login_error)

        self._login_error = None
        return True

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        """Get list of vehicles associated with the account."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            api = self._ensure_api()
            vehicle_list = []

            vehicles = api.vehicle_list() or []
            for vehicle in vehicles:
                # Each item in vehicle_list is a Vehicle object
                vehicle_id = self._get_resource_id(vehicle)
                name = self._safe_get(vehicle, "display_name", "")
                model = self._safe_get(vehicle, "model", "") or self._safe_get(
                    vehicle, "vehicle_type", ""
                )
                year = self._safe_get(vehicle, "model_year", "")

                if not name:
                    name = f"Tesla {model} ({year})" if model else "Tesla Vehicle"

                vehicle_list.append(
                    VehicleInfo(
                        id=vehicle_id,
                        name=name,
                        model=model,
                        year=str(year) if year else "",
                        provider_type="tesla_personal",
                    )
                )

            # Powerwall / energy sites for Tesla personal accounts
            battery_list = getattr(api, "battery_list", None)
            if callable(battery_list):
                for battery in battery_list() or []:
                    battery_id = self._get_resource_id(battery, prefix=_POWERWALL_ID_PREFIX)
                    if not battery_id:
                        continue
                    site_name = self._safe_get(battery, "site_name", "")
                    if not site_name:
                        site_name = self._safe_get(battery, "display_name", "")
                    if not site_name:
                        site_name = "Tesla Powerwall"
                    year = self._safe_get(battery, "installation_time", "")
                    if isinstance(year, str) and len(year) >= 4:
                        year = year[:4]

                    vehicle_list.append(
                        VehicleInfo(
                            id=battery_id,
                            name=site_name,
                            model="Powerwall",
                            year=str(year) if year else "",
                            provider_type="tesla_personal",
                        )
                    )

            return vehicle_list

        except Exception as e:
            raise VehicleApiError(f"Failed to get Tesla vehicles: {e}") from e

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get the current status of a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            if self._is_powerwall_id(vehicle_id):
                battery = self._find_powerwall(vehicle_id)
                if not battery:
                    raise VehicleApiError(f"Powerwall site {vehicle_id} not found")

                payload = self._get_powerwall_status_payload(battery)
                battery_pct = payload.get("percentage_charged")
                climate_temp = payload.get("outside_temperature")
                lat = payload.get("site_latitude") or payload.get("latitude")
                lon = payload.get("site_longitude") or payload.get("longitude")
                metrics = self._normalize_powerwall_metrics(payload, battery=battery)

                return {
                    "battery_percent": battery_pct,
                    "is_charging": None,
                    "is_plugged_in": True,
                    "battery_preconditioning": False,
                    "charge_remaining_minutes": None,
                    "charge_limits": {"ac": None, "dc": None},
                    "ev_range_miles": None,
                    "fuel_range_miles": None,
                    "total_range_miles": None,
                    "doors_locked": None,
                    "doors": {
                        "front_left": None,
                        "front_right": None,
                        "back_left": None,
                        "back_right": None,
                        "trunk": None,
                        "hood": None,
                    },
                    "engine_on": False,
                    "climate_on": False,
                    "climate_temp": str(climate_temp) if climate_temp is not None else None,
                    "defrost_on": False,
                    "location": {"lat": lat, "lon": lon},
                    "odometer": None,
                    "battery_12v_percent": None,
                    "tire_pressure_warning": None,
                    "low_fuel_light": None,
                    "last_synced": payload.get("timestamp"),
                    "power": metrics["power"],
                    "impact": metrics["impact"],
                    "energy": metrics["energy"],
                    "raw_energy": payload,
                }

            vehicle = self._find_vehicle(vehicle_id)
            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.sync_wake_up()
            vehicle_data: dict[str, Any] = {}
            get_vehicle_data = getattr(vehicle, "get_vehicle_data", None)
            if callable(get_vehicle_data):
                try:
                    payload = get_vehicle_data()
                    if isinstance(payload, dict):
                        vehicle_data = payload
                except Exception:
                    vehicle_data = {}

            charge_state = self._get_vehicle_section(
                vehicle,
                "charge_state",
                vehicle_data=vehicle_data,
            )
            vehicle_state = self._get_vehicle_section(
                vehicle,
                "vehicle_state",
                vehicle_data=vehicle_data,
            )
            drive_state = self._get_vehicle_section(
                vehicle,
                "drive_state",
                vehicle_data=vehicle_data,
            )
            climate_state = self._get_vehicle_section(
                vehicle,
                "climate_state",
                vehicle_data=vehicle_data,
            )

            is_charging = charge_state.get("charging_state") == "Charging"
            is_plugged_in = charge_state.get("conn_charge_cable") not in (
                None,
                "<invalid>",
                "",
                "No cable",
            )
            doors = {
                "front_left": bool(vehicle_state.get("df")),
                "front_right": bool(vehicle_state.get("pf")),
                "back_left": bool(vehicle_state.get("dr")),
                "back_right": bool(vehicle_state.get("pr")),
                "trunk": bool(vehicle_state.get("rt")),
                "hood": bool(vehicle_state.get("ft")),
            }
            climate_on = bool(climate_state.get("is_climate_on"))
            climate_temp = climate_state.get("inside_temp")
            shift_state = drive_state.get("shift_state")

            normalized = {
                "battery_percent": charge_state.get("battery_level"),
                "is_charging": is_charging,
                "is_plugged_in": is_plugged_in,
                "battery_preconditioning": bool(charge_state.get("battery_heater_on")),
                "charge_remaining_minutes": charge_state.get("minutes_to_full_charge"),
                "charge_limits": {
                    "ac": charge_state.get("charge_limit_soc"),
                    "dc": charge_state.get("charge_limit_soc"),
                },
                "ev_range_miles": charge_state.get("battery_range"),
                "fuel_range_miles": None,
                "total_range_miles": charge_state.get("ideal_battery_range"),
                "doors_locked": vehicle_state.get("locked"),
                "doors": doors,
                "engine_on": shift_state in ("D", "R", "N"),
                "climate_on": climate_on,
                "climate_temp": str(climate_temp) if climate_temp is not None else None,
                "defrost_on": bool(climate_state.get("is_front_defroster_on")),
                "location": {
                    "lat": drive_state.get("latitude"),
                    "lon": drive_state.get("longitude"),
                },
                "odometer": vehicle_state.get("odometer"),
                "battery_12v_percent": None,
                "tire_pressure_warning": None,
                "low_fuel_light": False,
                "last_synced": vehicle_state.get("timestamp"),
                # Backward-compat keys used by older tests/integrations
                "charging": is_charging,
                "connected": is_plugged_in,
                "climate": {
                    "temperature": climate_temp,
                    "status": "cooling" if climate_on else "off",
                },
                "engine": {
                    "running": shift_state in ("D", "R", "N"),
                    "status": "ready",
                },
            }

            return normalized

        except Exception as e:
            raise VehicleApiError(f"Failed to get Tesla vehicle status: {e}") from e

    async def lock(self, vehicle_id: str) -> None:
        """Lock a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Lock command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("LOCK")
            logger.info("Tesla lock command sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla lock failed: {e}") from e

    async def unlock(self, vehicle_id: str) -> None:
        """Unlock a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Unlock command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("UNLOCK")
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
        """Start climate control in a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Climate control command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command(
                "CHANGE_CLIMATE_TEMPERATURE_SETTING",
                driver_temp=temp,
                passenger_temp=temp,
            )
            vehicle.command("CLIMATE_ON")
            logger.info("Tesla climate start sent for %s (temp=%d F)", vehicle_id, temp)

        except Exception as e:
            raise VehicleApiError(f"Tesla start climate failed: {e}") from e

    async def stop_climate(self, vehicle_id: str) -> None:
        """Stop climate control in a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Climate control command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("CLIMATE_OFF")
            logger.info("Tesla climate stop sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla stop climate failed: {e}") from e

    async def start_charge(self, vehicle_id: str) -> None:
        """Start charging a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Charge control command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("START_CHARGE")
            logger.info("Tesla start charge sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla start charge failed: {e}") from e

    async def stop_charge(self, vehicle_id: str) -> None:
        """Stop charging a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Charge control command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            vehicle.command("STOP_CHARGE")
            logger.info("Tesla stop charge sent for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Tesla stop charge failed: {e}") from e

    async def set_charge_limits(self, vehicle_id: str, ac: int, dc: int) -> None:
        """Set charge limits for a vehicle."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        if self._is_powerwall_id(vehicle_id):
            raise VehicleApiError("Charge limit command is not supported for Tesla Powerwall")

        try:
            vehicle = self._find_vehicle(vehicle_id)

            if not vehicle:
                raise VehicleApiError(f"Vehicle {vehicle_id} not found")

            # TeslaPy uses charge_limit_soc (State of Charge) as percentage
            vehicle.command("CHANGE_CHARGE_LIMIT", percent=ac)
            logger.info("Tesla set charge limit sent for %s (limit=%d%%)", vehicle_id, ac)

        except Exception as e:
            raise VehicleApiError(f"Tesla set charge limits failed: {e}") from e

    async def check_action_status(self, vehicle_id: str) -> bool:
        """Check if an action is complete."""
        # TeslaPy commands complete immediately
        return True

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        """Refresh vehicle data."""
        if not self._authenticated:
            raise AuthError("Not authenticated with Tesla")

        try:
            if self._is_powerwall_id(vehicle_id):
                battery = self._find_powerwall(vehicle_id)
                if not battery:
                    raise VehicleApiError(f"Powerwall site {vehicle_id} not found")
                self._get_powerwall_status_payload(battery)
                logger.info("Tesla Powerwall data refreshed for %s", vehicle_id)
            else:
                vehicle = self._find_vehicle(vehicle_id)
                if not vehicle:
                    raise VehicleApiError(f"Vehicle {vehicle_id} not found")

                vehicle.sync_wake_up()
                logger.info("Tesla vehicle data refreshed for %s", vehicle_id)

        except Exception as e:
            raise VehicleApiError(f"Failed to refresh Tesla vehicle data: {e}") from e

    async def close(self) -> None:
        """Close the API connection."""
        await super().close()
        if self._api:
            self._api = None
