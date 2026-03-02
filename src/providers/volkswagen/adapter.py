"""Volkswagen provider — wraps weconnect into VehicleProvider.

Uses the ``weconnect`` pip package which is a synchronous library.
All blocking calls are offloaded via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.logging import get_logger
from uniclaw.provider import VehicleInfo, VehicleProvider

logger = get_logger(__name__)

REFRESH_INTERVAL_HOURS = 4


class VolkswagenProvider(VehicleProvider):
    """VehicleProvider implementation for Volkswagen via WeConnect."""

    def __init__(self, username: str, password: str):
        self._username = username
        self._password = password
        self._wc = None  # weconnect.WeConnect instance
        self._authenticated = False
        self._login_error: str | None = None
        self._keepalive_task: asyncio.Task | None = None

    # ── Properties ─────────────────────────────────────────────────

    @property
    def provider_type(self) -> str:
        return "volkswagen"

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    @property
    def otp_pending(self) -> bool:
        return False  # WeConnect does not use OTP

    @property
    def otp_destination(self) -> str | None:
        return None

    @property
    def login_error(self) -> str | None:
        return self._login_error

    # ── Auth ───────────────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Volkswagen WeConnect."""
        try:
            from weconnect.weconnect import WeConnect

            self._wc = await asyncio.to_thread(
                WeConnect,
                username=self._username,
                password=self._password,
                updateAfterLogin=False,
            )
            await asyncio.to_thread(self._wc.login)
            await asyncio.to_thread(self._wc.update)
            self._authenticated = True
            self._login_error = None
            logger.info("Volkswagen WeConnect authentication successful")
            return True
        except ImportError:
            self._login_error = "weconnect package is not installed"
            logger.error(self._login_error)
            raise VehicleApiError(self._login_error)
        except Exception as exc:
            self._authenticated = False
            self._login_error = str(exc)
            logger.error("Volkswagen authentication failed: %s", exc)
            raise AuthError(f"Volkswagen authentication failed: {exc}") from exc

    def submit_otp(self, code: str) -> None:
        """Not applicable for Volkswagen — no OTP flow."""
        pass

    async def refresh_session(self) -> bool:
        """Refresh the session by re-logging in and updating data."""
        if self._wc is None:
            return False
        try:
            await asyncio.to_thread(self._wc.login)
            await asyncio.to_thread(self._wc.update)
            self._authenticated = True
            logger.info("Volkswagen session refreshed successfully")
            return True
        except Exception as exc:
            self._authenticated = False
            logger.error("Volkswagen session refresh failed: %s", exc)
            return False

    def invalidate(self) -> None:
        """Force re-authentication on next request."""
        self._authenticated = False
        self._wc = None

    def get_auth_status(self) -> dict:
        return {
            "authenticated": self._authenticated,
            "otp_pending": False,
            "otp_destination": None,
            "login_error": self._login_error,
        }

    # ── Vehicle Discovery ──────────────────────────────────────────

    async def get_vehicles(self) -> list[VehicleInfo]:
        """Return all vehicles from the WeConnect account."""
        if self._wc is None:
            raise AuthError("Not authenticated with Volkswagen")

        await asyncio.to_thread(self._wc.update)
        vehicles: list[VehicleInfo] = []
        for vin, vehicle in self._wc.vehicles.items():
            nickname = getattr(vehicle, "nickname", None) or ""
            model = getattr(vehicle, "model", None) or ""
            year = getattr(vehicle, "modelYear", None) or ""
            vehicles.append(
                VehicleInfo(
                    id=vin,
                    name=nickname if nickname else f"VW {model}",
                    model=str(model),
                    year=str(year),
                    provider_type="volkswagen",
                )
            )
        logger.info("Discovered %d Volkswagen vehicle(s)", len(vehicles))
        return vehicles

    # ── Vehicle Commands ───────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get normalized vehicle status for a Volkswagen vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        await asyncio.to_thread(self._wc.update)
        return self._parse_status(vehicle)

    async def refresh_vehicle_data(self, vehicle_id: str) -> None:
        """Force a data refresh from the vehicle."""
        if self._wc is None:
            raise AuthError("Not authenticated with Volkswagen")
        await asyncio.to_thread(self._wc.update)
        logger.info("Refreshed vehicle data for %s", vehicle_id)

    async def lock(self, vehicle_id: str) -> None:
        """Lock the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(controls.lockVehicle)
            logger.info("Locked vehicle %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Lock not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(f"Failed to lock vehicle: {exc}") from exc

    async def unlock(self, vehicle_id: str) -> None:
        """Unlock the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(controls.unlockVehicle)
            logger.info("Unlocked vehicle %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Unlock not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(f"Failed to unlock vehicle: {exc}") from exc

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
        """Start climate control on the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            # Convert Fahrenheit to Celsius for the VW API
            temp_celsius = round((temp - 32) * 5 / 9, 1)
            await asyncio.to_thread(
                controls.setClimatisation,
                targetTemperature=temp_celsius,
            )
            logger.info(
                "Started climate for %s (temp=%d F / %.1f C)",
                vehicle_id,
                temp,
                temp_celsius,
            )
        except AttributeError:
            raise VehicleApiError(
                f"Climate control not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start climate: {exc}"
            ) from exc

    async def stop_climate(self, vehicle_id: str) -> None:
        """Stop climate control on the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(controls.stopClimatisation)
            logger.info("Stopped climate for %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Climate control not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop climate: {exc}"
            ) from exc

    async def start_charge(self, vehicle_id: str) -> None:
        """Start charging the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(controls.startCharging)
            logger.info("Started charging for %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Charging not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to start charging: {exc}"
            ) from exc

    async def stop_charge(self, vehicle_id: str) -> None:
        """Stop charging the vehicle."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(controls.stopCharging)
            logger.info("Stopped charging for %s", vehicle_id)
        except AttributeError:
            raise VehicleApiError(
                f"Charging not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to stop charging: {exc}"
            ) from exc

    async def set_charge_limits(
        self, vehicle_id: str, ac: int, dc: int
    ) -> None:
        """Set charge limits. WeConnect may only support a single target SOC."""
        vehicle = self._get_vehicle(vehicle_id)
        try:
            controls = vehicle.controls
            await asyncio.to_thread(
                controls.setChargingSettings,
                targetSOC_pct=ac,
            )
            logger.info(
                "Set charge limits for %s (ac=%d, dc=%d)", vehicle_id, ac, dc
            )
        except AttributeError:
            raise VehicleApiError(
                f"Charge limit setting not supported for vehicle {vehicle_id}"
            )
        except Exception as exc:
            raise VehicleApiError(
                f"Failed to set charge limits: {exc}"
            ) from exc

    async def check_action_status(self, vehicle_id: str) -> bool:
        """Check if the last action completed. Returns True if done."""
        # WeConnect does not expose fine-grained action status tracking.
        # We update data and assume the action completed.
        await asyncio.to_thread(self._wc.update)
        return True

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start_keepalive(self) -> None:
        """Start the background session keepalive loop."""
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_HOURS * 3600)
            logger.info("Running scheduled session refresh (volkswagen)...")
            try:
                success = await self.refresh_session()
                if success:
                    logger.info(
                        "Scheduled refresh succeeded — session extended"
                    )
                else:
                    logger.warning(
                        "Scheduled refresh failed — session may expire"
                    )
            except Exception as exc:
                logger.error("Scheduled refresh error: %s", exc)

    async def close(self) -> None:
        """Clean up resources."""
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        if self._wc is not None:
            try:
                await asyncio.to_thread(self._wc.disconnect)
            except Exception:
                pass
            self._wc = None
        self._authenticated = False

    # ── Internal Helpers ───────────────────────────────────────────

    def _get_vehicle(self, vehicle_id: str):
        """Look up a vehicle by VIN from the local cache."""
        if self._wc is None:
            raise AuthError("Not authenticated with Volkswagen")
        vehicle = self._wc.vehicles.get(vehicle_id)
        if vehicle is None:
            raise VehicleApiError(
                f"Vehicle '{vehicle_id}' not found in WeConnect"
            )
        return vehicle

    @staticmethod
    def _parse_status(vehicle) -> dict:
        """Parse WeConnect vehicle domains into the normalized status dict."""

        def _safe_attr(obj, *attrs, default=None):
            """Safely traverse nested attributes."""
            current = obj
            for attr in attrs:
                if current is None:
                    return default
                current = getattr(current, attr, None)
            if current is None:
                return default
            # WeConnect uses .value on enum/measurement attributes
            val = getattr(current, "value", current)
            return val if val is not None else default

        # -- Battery / Charging --
        battery_status = _safe_attr(vehicle, "domains", "charging", "batteryStatus")
        charging_status = _safe_attr(vehicle, "domains", "charging", "chargingStatus")
        charging_settings = _safe_attr(vehicle, "domains", "charging", "chargingSettings")
        plug_status = _safe_attr(vehicle, "domains", "charging", "plugStatus")

        battery_pct = _safe_attr(battery_status, "currentSOC_pct")
        is_charging = _safe_attr(charging_status, "chargingState")
        is_plugged = _safe_attr(plug_status, "plugConnectionState")
        remaining_minutes = _safe_attr(charging_status, "remainingChargingTimeToComplete_min")
        target_soc = _safe_attr(charging_settings, "targetSOC_pct")
        ev_range = _safe_attr(battery_status, "cruisingRangeElectric_km")

        # Convert km to miles if we have a value
        ev_range_miles = round(ev_range * 0.621371, 1) if ev_range is not None else None

        # Normalize charging state to bool
        if isinstance(is_charging, str):
            is_charging = is_charging.lower() in ("charging", "chargingactive")
        elif hasattr(is_charging, "name"):
            is_charging = is_charging.name.lower() in ("charging", "chargingactive")

        # Normalize plug state to bool
        if isinstance(is_plugged, str):
            is_plugged = is_plugged.lower() in ("connected", "plugged")
        elif hasattr(is_plugged, "name"):
            is_plugged = is_plugged.name.lower() in ("connected", "plugged")

        # -- Climatisation --
        climatisation = _safe_attr(vehicle, "domains", "climatisation", "climatisationStatus")
        climate_settings = _safe_attr(vehicle, "domains", "climatisation", "climatisationSettings")

        climate_state = _safe_attr(climatisation, "climatisationState")
        climate_on = False
        if isinstance(climate_state, str):
            climate_on = climate_state.lower() in ("heating", "cooling", "on")
        elif hasattr(climate_state, "name"):
            climate_on = climate_state.name.lower() in ("heating", "cooling", "on")

        target_temp = _safe_attr(climate_settings, "targetTemperature_C")
        # Convert Celsius to Fahrenheit for normalized output
        if target_temp is not None:
            target_temp_f = str(round(target_temp * 9 / 5 + 32))
        else:
            target_temp_f = None

        # -- Parking / Location --
        parking = _safe_attr(vehicle, "domains", "parking", "parkingPosition")
        lat = _safe_attr(parking, "latitude")
        lon = _safe_attr(parking, "longitude")

        # -- Access / Doors --
        access_status = _safe_attr(vehicle, "domains", "access", "accessStatus")
        doors_locked = None
        doors = {
            "front_left": None,
            "front_right": None,
            "back_left": None,
            "back_right": None,
            "trunk": None,
            "hood": None,
        }

        if access_status is not None:
            overall_status = _safe_attr(access_status, "overallStatus")
            if isinstance(overall_status, str):
                doors_locked = overall_status.lower() in ("locked", "safed")
            elif hasattr(overall_status, "name"):
                doors_locked = overall_status.name.lower() in ("locked", "safed")

            door_items = _safe_attr(access_status, "doors")
            if door_items is not None:
                door_map = {
                    "frontLeft": "front_left",
                    "frontRight": "front_right",
                    "rearLeft": "back_left",
                    "rearRight": "back_right",
                    "trunk": "trunk",
                    "hood": "hood",
                }
                for wc_key, norm_key in door_map.items():
                    door_obj = _safe_attr(door_items, wc_key)
                    if door_obj is not None:
                        open_state = _safe_attr(door_obj, "openState")
                        if isinstance(open_state, str):
                            doors[norm_key] = 1 if open_state.lower() == "open" else 0
                        elif hasattr(open_state, "name"):
                            doors[norm_key] = 1 if open_state.name.lower() == "open" else 0

        # -- Odometer --
        measurements = _safe_attr(vehicle, "domains", "measurements", "odometerStatus")
        odometer_km = _safe_attr(measurements, "odometer")
        odometer = round(odometer_km * 0.621371) if odometer_km is not None else None

        return {
            "battery_percent": battery_pct,
            "is_charging": is_charging,
            "is_plugged_in": is_plugged,
            "battery_preconditioning": None,
            "charge_remaining_minutes": remaining_minutes,
            "charge_limits": {"ac": target_soc, "dc": target_soc},
            "ev_range_miles": ev_range_miles,
            "fuel_range_miles": None,
            "total_range_miles": ev_range_miles,
            "doors_locked": doors_locked,
            "doors": doors,
            "engine_on": None,
            "climate_on": climate_on,
            "climate_temp": target_temp_f,
            "defrost_on": None,
            "location": {"lat": lat, "lon": lon},
            "odometer": odometer,
            "battery_12v_percent": None,
            "tire_pressure_warning": None,
            "low_fuel_light": None,
            "last_synced": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
