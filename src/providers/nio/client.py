"""Standalone NIO Connect API client.

Custom aiohttp-based async client for the NIO connected-vehicle API.
Handles token-based authentication, vehicle status (including battery swap),
charging, climate, lock/unlock, and location.

NIO is a China-based EV manufacturer with battery-swap technology.

Reference: https://github.com/lipeng765/nio_connect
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

# NIO API endpoints
API_BASE = "https://app-api.nio.com/api/1"
AUTH_URL = "https://account.nio.com/oauth2/token"
USER_AGENT = "NIOApp/5.0 (uniclaw)"

# NIO app identity defaults (overridden via constructor from config)
_DEFAULT_CLIENT_ID = "nio_app_default"
_DEFAULT_CLIENT_SECRET = "nio_app_secret_2023"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class NioClient:
    """Async client for the NIO Connect API."""

    def __init__(
        self,
        username: str,
        password: str,
        region: str = "cn",
        client_id: str = _DEFAULT_CLIENT_ID,
        client_secret: str = _DEFAULT_CLIENT_SECRET,
    ):
        self.username = username
        self.password = password
        self.region = region
        self._client_id = client_id
        self._client_secret = client_secret
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()

        # Auth state
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0
        self._user_id: str | None = None
        self._device_id: str = str(uuid.uuid4())

        # Vehicle cache
        self.vehicles: list[dict] = []
        self.last_action_id: str | None = None

    # ── Session Management ──────────────────────────────────────────

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _headers(self, auth: bool = True) -> dict[str, str]:
        headers = {
            "content-type": "application/json",
            "accept": "application/json",
            "user-agent": USER_AGENT,
            "x-device-id": self._device_id,
            "x-app-version": "5.0.0",
            "x-platform": "android",
            "x-region": self.region,
        }
        if auth and self._access_token:
            headers["authorization"] = f"Bearer {self._access_token}"
        return headers

    # ── HTTP Helpers ────────────────────────────────────────────────

    async def _request(
        self,
        method: str,
        url: str,
        json_body: dict | None = None,
        data: str | None = None,
        auth: bool = True,
    ) -> dict:
        session = await self._ensure_session()
        headers = self._headers(auth=auth)
        logger.debug("%s %s", method, url)

        kwargs: dict[str, Any] = {"headers": headers, "ssl": self._ssl}
        if json_body is not None:
            kwargs["json"] = json_body
        if data is not None:
            kwargs["data"] = data
            headers["content-type"] = "application/x-www-form-urlencoded"

        async with session.request(method, url, **kwargs) as resp:
            return await self._handle_response(resp)

    async def _get(self, url: str, **kwargs) -> dict:
        return await self._request("GET", url, **kwargs)

    async def _post(self, url: str, **kwargs) -> dict:
        return await self._request("POST", url, **kwargs)

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        text = await resp.text()

        if resp.status == 401:
            raise AuthError("NIO API authentication failed (HTTP 401)")
        if resp.status == 429:
            raise RateError("NIO API rate limit exceeded (HTTP 429)")
        if resp.status == 204:
            return {}

        if resp.status >= 400:
            logger.error("NIO API error %d: %s", resp.status, text[:500])
            raise VehicleApiError(
                f"NIO API error (HTTP {resp.status}): {text[:200]}"
            )

        if not text or not text.strip():
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            logger.error("Non-JSON response: %s", text[:500])
            raise VehicleApiError(f"Non-JSON response (HTTP {resp.status})")

        # NIO API wraps responses in result_code + data
        result_code = data.get("result_code", data.get("code", 0))
        if isinstance(result_code, str):
            result_code = 0 if result_code.lower() in ("success", "ok", "0") else -1
        if isinstance(result_code, int) and result_code not in (0, 200):
            msg = data.get("result_msg", data.get("message", str(data)))
            if result_code in (401, 403, 10001, 10003):
                raise AuthError(f"NIO auth error {result_code}: {msg}")
            raise VehicleApiError(f"NIO API error {result_code}: {msg}")

        return data.get("data", data)

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Login with username/password using OAuth2 password grant.

        NIO uses a standard OAuth2 token endpoint with grant_type=password.
        Returns True on success.
        """
        try:
            form_data = (
                f"grant_type=password"
                f"&username={self.username}"
                f"&password={self.password}"
                f"&client_id={self._client_id}"
                f"&client_secret={self._client_secret}"
                f"&device_id={self._device_id}"
            )
            data = await self._post(AUTH_URL, data=form_data, auth=False)
            self._extract_tokens(data)
            logger.info("NIO authentication successful (user=%s)", self._user_id)
            return True
        except AuthError:
            raise
        except Exception as e:
            raise AuthError(f"NIO authentication failed: {e}") from e

    async def refresh_session(self) -> bool:
        """Refresh the session using the refresh token.

        Returns True on success.
        """
        if not self._refresh_token:
            logger.info("No refresh token available for NIO session refresh")
            return False

        try:
            form_data = (
                f"grant_type=refresh_token"
                f"&refresh_token={self._refresh_token}"
                f"&client_id={self._client_id}"
                f"&client_secret={self._client_secret}"
            )
            data = await self._post(AUTH_URL, data=form_data, auth=False)
            self._extract_tokens(data)
            logger.info("NIO session refreshed via refresh token")
            return True
        except Exception as e:
            logger.warning("NIO session refresh failed: %s", e)
            return False

    def _extract_tokens(self, data: dict) -> None:
        """Extract auth tokens from login/refresh response."""
        self._access_token = data.get("access_token") or data.get("token")
        if not self._access_token:
            raise AuthError("No access token in NIO auth response")
        self._refresh_token = data.get("refresh_token", self._refresh_token)
        self._user_id = data.get("user_id") or data.get("uid")
        expires_in = data.get("expires_in", 7200)
        self._token_expiry = time.time() + int(expires_in) - 60

    async def _ensure_token(self) -> None:
        """Ensure we have a valid access token; refresh if expired."""
        if self._access_token and time.time() < self._token_expiry:
            return
        if self._refresh_token:
            success = await self.refresh_session()
            if success:
                return
        raise AuthError("NIO access token expired and refresh failed")

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/list"
        data = await self._get(url)
        raw = data if isinstance(data, list) else data.get("vehicles", data.get("vehicleList", []))
        self.vehicles = raw if isinstance(raw, list) else []
        logger.info("NIO: found %d vehicle(s)", len(self.vehicles))
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get the current status of a vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/status"
        return await self._get(url)

    async def get_battery_info(self, vehicle_id: str) -> dict:
        """Get battery and charging information.

        NIO has unique battery-swap capability, so this also includes
        swap-related data.
        """
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/battery"
        return await self._get(url)

    async def get_vehicle_location(self, vehicle_id: str) -> dict:
        """Get the last known location of the vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/location"
        return await self._get(url)

    async def refresh_vehicle_data(self, vehicle_id: str) -> dict:
        """Request fresh data from the vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/refresh"
        return await self._post(url, json_body={})

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/lock"
        data = await self._post(url, json_body={"action": "lock"})
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    async def unlock(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/unlock"
        data = await self._post(url, json_body={"action": "unlock"})
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self,
        vehicle_id: str,
        temp_f: int = 72,
        defrost: bool = False,
    ) -> dict:
        await self._ensure_token()
        # Convert Fahrenheit to Celsius for the API
        temp_c = round((temp_f - 32) * 5 / 9, 1)
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/climate"
        body: dict[str, Any] = {
            "action": "start",
            "temperature": temp_c,
        }
        if defrost:
            body["defrost"] = True
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    async def stop_climate(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/climate"
        data = await self._post(url, json_body={"action": "stop"})
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge"
        data = await self._post(url, json_body={"action": "start"})
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    async def stop_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge"
        data = await self._post(url, json_body={"action": "stop"})
        self.last_action_id = data.get("commandId") or data.get("request_id")
        return data

    async def set_charge_limits(
        self, vehicle_id: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge/limit"
        body = {
            "targetSoc": ac_limit,
            "dcTargetSoc": dc_limit,
        }
        return await self._post(url, json_body=body)

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, vehicle_id: str) -> bool:
        """Check if the last remote command has completed.

        Returns True if finished (or no pending action).
        """
        if not self.last_action_id:
            return True
        await self._ensure_token()
        url = (
            f"{API_BASE}/vehicle/{vehicle_id}"
            f"/command/{self.last_action_id}/status"
        )
        try:
            data = await self._get(url)
            status = str(data.get("status", data.get("state", ""))).lower()
            return status in ("complete", "completed", "success", "finished", "")
        except VehicleApiError:
            return True
