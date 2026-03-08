"""Standalone Honda Connect / HondaLink API client.

Reimplemented from the ha-hondaconnect Home Assistant integration
(https://github.com/nzapponi/ha-hondaconnect).  Communicates with
the Honda Connect cloud API to control Honda vehicles.

Supports North America (HondaLink) and Europe (MyHonda) regions
via region-specific base URLs and OAuth2 auth flows.
"""

import asyncio
import json
import ssl
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# ── Region-specific configuration ──────────────────────────────────

REGION_CONFIG = {
    "NA": {
        "base_url": "https://api.hondalink.com",
        "auth_url": "https://login.hondalink.com/oauth2/token",
        "client_id": "HondaLink",
        "user_agent": "HondaLink/5.0 (iPhone; iOS 16.0)",
    },
    "EU": {
        "base_url": "https://api.honda-europe.com/api/v1",
        "auth_url": "https://idm.honda-europe.com/oauth2/token",
        "client_id": "MyHonda",
        "user_agent": "MyHonda/3.0 (iPhone; iOS 16.0)",
    },
}

_MIN_REQUEST_INTERVAL = 3.0  # seconds


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class HondaClient:
    """Async client for the Honda Connect / HondaLink API."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "NA",
    ):
        self.username = username
        self.password = password
        self.region = region.upper()

        config = REGION_CONFIG.get(self.region, REGION_CONFIG["NA"])
        self.base_url = config["base_url"]
        self.auth_url = config["auth_url"]
        self.client_id = config["client_id"]
        self.user_agent = config["user_agent"]

        # Auth state
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0

        # Vehicle cache
        self.vehicles: list[dict] = []

        # Session
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()
        self._last_request_time: float = 0.0

        # Action tracking
        self.last_request_id: str | None = None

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

    def _auth_headers(self) -> dict[str, str]:
        """Build headers with OAuth2 bearer token."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
            "X-App-Version": "5.0.0",
        }
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        return headers

    async def _ensure_token(self) -> None:
        """Ensure we have a valid access token, refreshing if needed."""
        if self._access_token and time.time() < self._token_expiry - 60:
            return

        if self._refresh_token:
            try:
                await self._refresh_access_token()
                return
            except AuthError:
                logger.info("Token refresh failed, re-authenticating")

        await self.login()

    async def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        params: dict | None = None,
    ) -> dict:
        """Make an authenticated request to the Honda API."""
        await self._ensure_token()
        await self._throttle()
        session = await self._ensure_session()
        url = f"{self.base_url}{path}"
        headers = self._auth_headers()

        logger.debug("%s %s", method, url)
        try:
            async with session.request(
                method,
                url,
                json=body,
                params=params,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                return await self._handle_response(resp)
        except aiohttp.ClientError as e:
            raise VehicleApiError(f"Honda network error: {e}") from e

    async def _get(self, path: str, params: dict | None = None) -> dict:
        return await self._request("GET", path, params=params)

    async def _post(self, path: str, body: dict | None = None) -> dict:
        return await self._request("POST", path, body=body)

    async def _put(self, path: str, body: dict | None = None) -> dict:
        return await self._request("PUT", path, body=body)

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Parse and validate API response."""
        text = await resp.text()

        if resp.status == 429:
            raise RateError("Honda API rate limit exceeded")
        if resp.status == 401:
            self._access_token = None
            self._token_expiry = 0
            raise AuthError("Honda authentication expired")
        if resp.status == 403:
            raise AuthError(f"Honda access denied (HTTP 403)")
        if resp.status >= 400:
            raise VehicleApiError(
                f"Honda API error (HTTP {resp.status}): {text[:500]}"
            )

        if not text or text.strip() == "":
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            raise VehicleApiError(f"Non-JSON response from Honda API: {text[:500]}")

        # Check for API-level errors
        if isinstance(data, dict):
            error = data.get("error") or data.get("errorCode")
            if error:
                error_msg = data.get("error_description", data.get("message", str(error)))
                raise VehicleApiError(f"Honda API error: {error_msg}")

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def login(self) -> dict:
        """Authenticate with Honda Connect via OAuth2 password grant.

        Returns the token response containing access_token and refresh_token.
        """
        session = await self._ensure_session()

        auth_body = {
            "grant_type": "password",
            "client_id": self.client_id,
            "username": self.username,
            "password": self.password,
        }

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }

        logger.debug("POST %s (OAuth2 login)", self.auth_url)
        try:
            async with session.post(
                self.auth_url,
                data=urlencode(auth_body),
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status == 401 or resp.status == 400:
                    raise AuthError(f"Honda login failed (HTTP {resp.status}): {text[:300]}")
                if resp.status >= 400:
                    raise VehicleApiError(
                        f"Honda auth error (HTTP {resp.status}): {text[:500]}"
                    )

                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    raise AuthError(f"Non-JSON auth response: {text[:300]}")
        except aiohttp.ClientError as e:
            raise AuthError(f"Honda auth network error: {e}") from e

        self._access_token = data.get("access_token")
        self._refresh_token = data.get("refresh_token")
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in Honda auth response")

        logger.info(
            "Honda login successful (token expires in %ds)", expires_in
        )
        return data

    async def _refresh_access_token(self) -> None:
        """Refresh the OAuth2 access token using the refresh token."""
        if not self._refresh_token:
            raise AuthError("No refresh token available")

        session = await self._ensure_session()

        refresh_body = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "refresh_token": self._refresh_token,
        }

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }

        logger.debug("POST %s (token refresh)", self.auth_url)
        try:
            async with session.post(
                self.auth_url,
                data=urlencode(refresh_body),
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise AuthError(
                        f"Honda token refresh failed (HTTP {resp.status}): {text[:300]}"
                    )

                data = json.loads(text)
        except aiohttp.ClientError as e:
            raise AuthError(f"Honda token refresh network error: {e}") from e

        self._access_token = data.get("access_token")
        new_refresh = data.get("refresh_token")
        if new_refresh:
            self._refresh_token = new_refresh
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in Honda refresh response")

        logger.info("Honda token refreshed (expires in %ds)", expires_in)

    async def refresh_session(self) -> bool:
        """Refresh the session. Returns True on success."""
        try:
            if self._refresh_token:
                await self._refresh_access_token()
            else:
                await self.login()
            return True
        except Exception as e:
            logger.warning("Honda session refresh failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        if self.region == "EU":
            data = await self._get("/vehicles")
            self.vehicles = data.get("vehicles", data if isinstance(data, list) else [])
        else:
            # North America endpoint
            data = await self._get("/v2/vehicles")
            self.vehicles = data.get("vehicles", data if isinstance(data, list) else [])

        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get cached vehicle status (does not wake the car)."""
        if self.region == "EU":
            data = await self._get(f"/vehicles/{vin}/status")
        else:
            data = await self._get(f"/v2/vehicles/{vin}/status")
        return data

    async def request_vehicle_data_sync(self, vin: str) -> dict:
        """Force the vehicle to upload fresh data (may wake the car)."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/refresh")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/refresh")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Send remote door lock command."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/lock")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/door/lock")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    async def unlock(self, vin: str) -> dict:
        """Send remote door unlock command."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/unlock")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/door/unlock")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self,
        vin: str,
        temp: int = 72,
        defrost: bool = False,
    ) -> dict:
        """Start remote engine/climate.

        Note: Honda remote start typically starts the engine along with climate.
        """
        # Convert Fahrenheit to Celsius for the API
        temp_celsius = round((temp - 32) * 5 / 9, 1)

        body: dict[str, Any] = {
            "targetTemperature": temp_celsius,
        }
        if defrost:
            body["defrost"] = True

        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/climate/start", body)
        else:
            data = await self._post(f"/v2/vehicles/{vin}/remoteStart", body)
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop remote engine/climate."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/climate/stop")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/remoteStop")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Send remote charge start command (EV/PHEV models)."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/charge/start")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/charge/start")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Send remote charge stop command (EV/PHEV models)."""
        if self.region == "EU":
            data = await self._post(f"/vehicles/{vin}/charge/stop")
        else:
            data = await self._post(f"/v2/vehicles/{vin}/charge/stop")
        self.last_request_id = data.get("requestId") or data.get("commandToken")
        return data

    async def set_charge_limits(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        """Set charge limit (target SOC)."""
        body = {
            "targetSoc": ac_limit,
        }
        if self.region == "EU":
            data = await self._put(f"/vehicles/{vin}/charge/settings", body)
        else:
            data = await self._put(f"/v2/vehicles/{vin}/charge/settings", body)
        return data

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, vin: str) -> bool:
        """Check if the last remote command has completed.

        Returns True if completed, False if still pending.
        """
        if not self.last_request_id:
            return True

        try:
            if self.region == "EU":
                data = await self._get(
                    f"/vehicles/{vin}/commands/{self.last_request_id}"
                )
            else:
                data = await self._get(
                    f"/v2/vehicles/{vin}/commands/{self.last_request_id}/status"
                )

            status = data.get("status", "").upper()
            return status in ("COMPLETED", "SUCCESS", "FINISHED")
        except VehicleApiError:
            return False
