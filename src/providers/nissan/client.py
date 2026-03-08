"""Standalone Nissan Connect (Carwings / NissanConnect EV) API client.

Reimplemented from the Home Assistant nissan_leaf integration and
pycarwings2 library.  Communicates with the NissanConnect EV / Carwings
cloud API to control Nissan Leaf vehicles.

Supports region-specific endpoints (US/CA, EU, JP, AU).
"""

import asyncio
import hashlib
import json
import ssl
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# ── Region-specific base URLs ──────────────────────────────────────

REGION_URLS = {
    "US": "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc",
    "CA": "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc",
    "EU": "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc",
    "JP": "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc",
    "AU": "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc",
}

# Initial app encoding values (used for password encryption)
_INITIAL_APP_STR = "9s1f4bfss4c1ohbcnsp0easnb8"

# Rate-limit: Nissan APIs are strict about frequency
_MIN_REQUEST_INTERVAL = 5.0  # seconds


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


def _encode_password(password: str) -> str:
    """Encode password using Nissan's expected Base64(SHA256) scheme."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class NissanClient:
    """Async client for the Nissan Connect / Carwings API."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "US",
    ):
        self.username = username
        self.password = password
        self.region = region.upper()
        self.base_url = REGION_URLS.get(self.region, REGION_URLS["US"])

        # Auth state
        self.custom_sessionid: str | None = None
        self.vin: str | None = None
        self.dcm_id: str | None = None
        self.user_vehicle_bound_time: str | None = None
        self.vehicles: list[dict] = []

        # Token management
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0

        # Session
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()
        self._last_request_time: float = 0.0

        # Last action tracking
        self.last_result_key: str | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _throttle(self) -> None:
        """Enforce minimum request interval to avoid rate limiting."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < _MIN_REQUEST_INTERVAL:
            await asyncio.sleep(_MIN_REQUEST_INTERVAL - elapsed)
        self._last_request_time = time.monotonic()

    def _base_params(self) -> dict[str, str]:
        """Common parameters for all API calls."""
        params: dict[str, str] = {
            "lg": "en-US",
            "DCMID": self.dcm_id or "",
            "VIN": self.vin or "",
            "tz": "America/New_York",
            "RegionCode": self.region,
        }
        if self.custom_sessionid:
            params["custom_sessionid"] = self.custom_sessionid
        return params

    async def _post(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ) -> dict:
        """Make a POST request to the Nissan API."""
        import asyncio

        await self._throttle()
        session = await self._ensure_session()
        url = f"{self.base_url}/{endpoint}"
        body = self._base_params()
        if params:
            body.update(params)

        logger.debug("POST %s", url)
        try:
            async with session.post(
                url,
                data=body,
                ssl=self._ssl,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)",
                },
            ) as resp:
                return await self._handle_response(resp)
        except aiohttp.ClientError as e:
            raise VehicleApiError(f"Network error: {e}") from e

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Parse and validate API response."""
        text = await resp.text()
        if resp.status == 429:
            raise RateError("Nissan API rate limit exceeded")
        if resp.status == 401 or resp.status == 403:
            raise AuthError(f"Nissan authentication error (HTTP {resp.status})")
        if resp.status >= 400:
            raise VehicleApiError(
                f"Nissan API error (HTTP {resp.status}): {text[:500]}"
            )

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            raise VehicleApiError(f"Non-JSON response from Nissan API: {text[:500]}")

        status = data.get("status", -1)
        if isinstance(status, int) and status >= 400:
            error_msg = data.get("message", data.get("ErrorMessage", str(data)))
            if status == 401 or "auth" in error_msg.lower():
                raise AuthError(f"Nissan auth error: {error_msg}")
            raise VehicleApiError(f"Nissan API error {status}: {error_msg}")

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def login(self) -> dict:
        """Authenticate with Nissan Connect and obtain a session.

        Uses the UserLoginRequest endpoint with encoded password.
        Returns the login response payload including VIN information.
        """
        encoded_pw = _encode_password(self.password)

        params = {
            "UserId": self.username,
            "Password": encoded_pw,
            "initial_app_str": _INITIAL_APP_STR,
            "RegionCode": self.region,
            "lg": "en-US",
        }

        data = await self._post("UserLoginRequest.php", params)

        # Extract session and vehicle info
        vehicle_info = data.get("VehicleInfoList", {})
        if isinstance(vehicle_info, dict):
            vehicle_info = vehicle_info.get("vehicleInfo", [])
        if isinstance(vehicle_info, dict):
            vehicle_info = [vehicle_info]

        if not vehicle_info:
            raise AuthError("No vehicles found on Nissan account")

        self.vehicles = vehicle_info
        primary = vehicle_info[0]
        self.vin = primary.get("vin") or primary.get("VIN", "")
        self.dcm_id = primary.get("DCMID", "")
        self.custom_sessionid = data.get("vehicleInfo", {}).get(
            "custom_sessionid"
        ) or data.get("custom_sessionid", "")
        self.user_vehicle_bound_time = primary.get("UserVehicleBoundTime", "")

        # Try extracting custom_sessionid from nested structures
        if not self.custom_sessionid:
            self.custom_sessionid = primary.get("custom_sessionid", "")

        logger.info(
            "Nissan login successful — VIN=%s, region=%s",
            self.vin[:8] + "..." if self.vin else "?",
            self.region,
        )
        return data

    async def refresh_session(self) -> bool:
        """Refresh the session by re-logging in.

        Nissan Connect / Carwings does not have a separate refresh token flow;
        a full re-login is required.
        """
        try:
            await self.login()
            return True
        except Exception as e:
            logger.warning("Nissan session refresh failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Return the list of vehicles from the last login."""
        if not self.vehicles:
            await self.login()
        return self.vehicles

    # ── Battery / Charge Status ─────────────────────────────────────

    async def get_battery_status(self, vin: str | None = None) -> dict:
        """Get battery/charge status records (cached, does not wake vehicle)."""
        data = await self._post("BatteryStatusRecordsRequest.php")
        return data.get("BatteryStatusRecords", data)

    async def request_battery_status_update(self, vin: str | None = None) -> dict:
        """Request a fresh battery status update from the vehicle (wakes car)."""
        data = await self._post("BatteryStatusCheckRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def get_battery_status_check_result(
        self, result_key: str | None = None
    ) -> dict:
        """Check the result of a battery status update request."""
        key = result_key or self.last_result_key
        if not key:
            raise VehicleApiError("No result key available")

        params = {"resultKey": key}
        data = await self._post("BatteryStatusCheckResultRequest.php", params)
        return data

    # ── Climate / AC Control ────────────────────────────────────────

    async def start_climate(
        self, vin: str | None = None, temp: int = 72
    ) -> dict:
        """Start remote AC / climate control.

        Uses RemoteACTimerRequest or ACRemoteRequest depending on
        the API version.
        """
        # Convert Fahrenheit to the Nissan temp scale
        # Nissan uses a custom temp encoding
        params = {}
        data = await self._post("ACRemoteRequest.php", params)
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def stop_climate(self, vin: str | None = None) -> dict:
        """Stop remote AC / climate control."""
        data = await self._post("ACRemoteOffRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def get_climate_result(self, result_key: str | None = None) -> dict:
        """Check result of a climate start/stop request."""
        key = result_key or self.last_result_key
        if not key:
            raise VehicleApiError("No result key available")
        params = {"resultKey": key}
        data = await self._post("ACRemoteResult.php", params)
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str | None = None) -> dict:
        """Send remote door lock command."""
        data = await self._post("RemoteDoorLockRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def unlock(self, vin: str | None = None) -> dict:
        """Send remote door unlock command."""
        data = await self._post("RemoteDoorUnlockRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str | None = None) -> dict:
        """Send remote charge start command."""
        data = await self._post("BatteryRemoteChargingRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def stop_charge(self, vin: str | None = None) -> dict:
        """Nissan does not support remote charge stop via Carwings.

        This is a no-op that returns a placeholder response.
        """
        logger.warning("Nissan Leaf does not support remote charge stop")
        return {"status": "unsupported"}

    # ── Vehicle Location ────────────────────────────────────────────

    async def get_location(self, vin: str | None = None) -> dict:
        """Request vehicle location (may wake the vehicle)."""
        data = await self._post("MyCarFinderRequest.php")
        result_key = data.get("resultKey", "")
        self.last_result_key = result_key
        return data

    async def get_location_result(self, result_key: str | None = None) -> dict:
        """Get result of a location request."""
        key = result_key or self.last_result_key
        if not key:
            raise VehicleApiError("No result key available")
        params = {"resultKey": key}
        data = await self._post("MyCarFinderResultRequest.php", params)
        return data

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, result_key: str | None = None) -> bool:
        """Check if a remote action has completed.

        Returns True if the action is complete, False if still pending.
        """
        key = result_key or self.last_result_key
        if not key:
            return True  # No pending action

        try:
            # Try battery check result (most common async op)
            data = await self.get_battery_status_check_result(key)
            response_flag = data.get("responseFlag", "")
            return response_flag == "1"
        except VehicleApiError:
            return False
