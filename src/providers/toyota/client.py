"""Standalone Toyota Connected Services API client.

Reimplemented from the HA core toyota integration. Communicates with the
Toyota Connected Services API to monitor and control Toyota vehicles.
"""

import json
import ssl
import time
import uuid
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# Toyota uses region-specific base URLs
TOYOTA_REGIONS = {
    "NA": {
        "auth_url": "https://api.toyota.com/v1/auth/token",
        "api_url": "https://api.toyota.com",
        "client_id": "toyota-oneapp-prod",
    },
    "EU": {
        "auth_url": "https://ssoms.toyota-europe.com/authenticate",
        "api_url": "https://myt-agg.toyota-europe.com/cma/api",
        "client_id": "toyota-europe-prod",
    },
    "JP": {
        "auth_url": "https://api.toyota.jp/v1/auth/token",
        "api_url": "https://api.toyota.jp",
        "client_id": "toyota-jp-prod",
    },
}

TOYOTA_USER_AGENT = "Toyota/3.47.0 (iPhone; iOS 16.5; Scale/3.00)"
TOYOTA_APP_VERSION = "3.47.0"
TOYOTA_X_BRAND = "T"  # T=Toyota, L=Lexus


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class ToyotaClient:
    """Async client for the Toyota Connected Services API."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "NA",
    ):
        self.username = username
        self.password = password
        self.region = region.upper()

        region_config = TOYOTA_REGIONS.get(self.region, TOYOTA_REGIONS["NA"])
        self._auth_url = region_config["auth_url"]
        self._api_url = region_config["api_url"]
        self._client_id = region_config["client_id"]

        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0
        self._user_id: str | None = None
        self._device_id: str = str(uuid.uuid4())
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()
        self.vehicles: list[dict] = []
        self.last_command_id: str | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _auth_headers(self) -> dict[str, str]:
        """Headers for authenticated API requests."""
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._access_token}",
            "User-Agent": TOYOTA_USER_AGENT,
            "X-Brand": TOYOTA_X_BRAND,
            "X-App-Version": TOYOTA_APP_VERSION,
            "X-Device-Id": self._device_id,
        }

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == 429:
            raise RateError("Toyota API rate limit exceeded")

        if resp.status == 401:
            raise AuthError("Toyota API authentication failed (401)")

        if resp.status == 403:
            raise AuthError("Toyota API access forbidden (403)")

        if resp.status == 204:
            return {}

        text = await resp.text()

        if resp.status == 200 and not text:
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            if resp.status >= 400:
                raise VehicleApiError(
                    f"Toyota API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        if resp.status >= 400:
            error_msg = data.get("message", data.get("error", str(data)))
            raise VehicleApiError(
                f"Toyota API error (HTTP {resp.status}): {error_msg}"
            )

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Toyota Connected Services using username/password."""
        session = await self._ensure_session()

        payload = {
            "username": self.username,
            "password": self.password,
            "client_id": self._client_id,
            "grant_type": "password",
            "device_id": self._device_id,
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": TOYOTA_USER_AGENT,
            "X-Brand": TOYOTA_X_BRAND,
            "X-App-Version": TOYOTA_APP_VERSION,
        }

        logger.debug("POST %s (Toyota login)", self._auth_url)
        try:
            async with session.post(
                self._auth_url,
                json=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Toyota login failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Toyota login connection error: {e}") from e

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        self._user_id = token_data.get("user_id", token_data.get("userId"))
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("Toyota did not return an access token")

        logger.info("Toyota authentication successful (user_id=%s)", self._user_id)
        return True

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token."""
        if not self._refresh_token:
            logger.info("No Toyota refresh token available")
            return False

        session = await self._ensure_session()

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": self._client_id,
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": TOYOTA_USER_AGENT,
            "X-Brand": TOYOTA_X_BRAND,
        }

        logger.debug("POST %s (Toyota token refresh)", self._auth_url)
        try:
            async with session.post(
                self._auth_url,
                json=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("Toyota token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("Toyota token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        logger.info("Toyota token refreshed successfully")
        return True

    @property
    def is_token_valid(self) -> bool:
        return self._access_token is not None and time.time() < self._token_expiry

    async def _ensure_auth(self) -> None:
        """Ensure we have a valid token, refreshing if needed."""
        if not self.is_token_valid:
            if not await self.refresh_auth():
                await self.authenticate()

    # ── API Requests ────────────────────────────────────────────────

    async def _get(self, endpoint: str) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        url = f"{self._api_url}/{endpoint}"
        logger.debug("GET %s", url)
        async with session.get(
            url, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def _post(self, endpoint: str, body: dict | None = None) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        url = f"{self._api_url}/{endpoint}"
        logger.debug("POST %s", url)
        async with session.post(
            url, json=body or {}, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def _put(self, endpoint: str, body: dict | None = None) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        url = f"{self._api_url}/{endpoint}"
        logger.debug("PUT %s", url)
        async with session.put(
            url, json=body or {}, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Fetch list of vehicles on the account."""
        user_id = self._user_id or "me"
        data = await self._get(f"api/users/{user_id}/vehicles")
        vehicle_list = data.get("vehicles", data.get("payload", []))
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get vehicle status."""
        data = await self._get(f"api/vehicles/{vin}/status")
        return data

    async def get_vehicle_location(self, vin: str) -> dict:
        """Get vehicle location."""
        try:
            return await self._get(f"api/vehicles/{vin}/location")
        except VehicleApiError as e:
            logger.debug("Toyota location unavailable for %s: %s", vin, e)
            return {}

    async def get_vehicle_health(self, vin: str) -> dict:
        """Get vehicle health status."""
        try:
            return await self._get(f"api/vehicles/{vin}/health")
        except VehicleApiError as e:
            logger.debug("Toyota health unavailable for %s: %s", vin, e)
            return {}

    async def get_full_status(self, vin: str) -> dict:
        """Get combined vehicle status from multiple endpoints."""
        result: dict[str, Any] = {}

        try:
            result["status"] = await self.get_vehicle_status(vin)
        except VehicleApiError as e:
            logger.debug("Toyota status unavailable for %s: %s", vin, e)
            result["status"] = {}

        try:
            result["location"] = await self.get_vehicle_location(vin)
        except VehicleApiError as e:
            logger.debug("Toyota location unavailable for %s: %s", vin, e)
            result["location"] = {}

        try:
            result["health"] = await self.get_vehicle_health(vin)
        except VehicleApiError as e:
            logger.debug("Toyota health unavailable for %s: %s", vin, e)
            result["health"] = {}

        return result

    async def request_refresh(self, vin: str) -> None:
        """Request the vehicle to push fresh data."""
        await self._post(f"api/vehicles/{vin}/refresh")

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle doors."""
        data = await self._post(f"api/vehicles/{vin}/door/lock")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota lock command sent for %s", vin)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle doors."""
        data = await self._post(f"api/vehicles/{vin}/door/unlock")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota unlock command sent for %s", vin)
        return data

    # ── Engine / Climate ────────────────────────────────────────────

    async def start_engine(self, vin: str) -> dict:
        """Remote start the engine."""
        data = await self._post(f"api/vehicles/{vin}/engine/start")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota engine start sent for %s", vin)
        return data

    async def stop_engine(self, vin: str) -> dict:
        """Remote stop the engine."""
        data = await self._post(f"api/vehicles/{vin}/engine/stop")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota engine stop sent for %s", vin)
        return data

    async def start_climate(
        self,
        vin: str,
        temp_f: int = 72,
        defrost: bool = False,
        heated_steering: bool = False,
        duration_minutes: int = 10,
    ) -> dict:
        """Start climate control via remote engine start with settings."""
        body: dict[str, Any] = {
            "remoteClimate": {
                "temperature": temp_f,
                "temperatureUnit": "F",
                "defrost": defrost,
                "heatedSteeringWheel": heated_steering,
                "duration": duration_minutes,
            }
        }
        data = await self._post(
            f"api/vehicles/{vin}/climate/start",
            body=body,
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota climate start sent for %s (temp=%dF)", vin, temp_f)
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop climate control."""
        data = await self._post(f"api/vehicles/{vin}/climate/stop")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota climate stop sent for %s", vin)
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start charging (EV/PHEV)."""
        data = await self._post(f"api/vehicles/{vin}/charge/start")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota charge start sent for %s", vin)
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop charging (EV/PHEV)."""
        data = await self._post(f"api/vehicles/{vin}/charge/stop")
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Toyota charge stop sent for %s", vin)
        return data

    async def set_charge_schedule(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        """Set charge schedule and limits."""
        body = {
            "chargeSettings": {
                "acTargetPercent": ac_limit,
                "dcTargetPercent": dc_limit,
            }
        }
        data = await self._put(
            f"api/vehicles/{vin}/charge/settings",
            body=body,
        )
        logger.info("Toyota charge limits set for %s: ac=%d, dc=%d", vin, ac_limit, dc_limit)
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command completed. Returns True if done."""
        if not self.last_command_id:
            return True
        try:
            data = await self._get(
                f"api/vehicles/{vin}/commands/{self.last_command_id}"
            )
            status = data.get("status", "").upper()
            return status in ("COMPLETED", "SUCCESS", "FAILED")
        except VehicleApiError:
            return True
