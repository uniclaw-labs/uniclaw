"""Standalone BYD vehicle API client.

Custom aiohttp-based async client for the BYD connected-vehicle API.
Handles token-based authentication, vehicle status, location, charging
control, and remote commands.

Reference: https://github.com/futuramd/byd_vehicles
"""

import hashlib
import json
import ssl
import time
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# BYD API endpoints
API_BASE = "https://eu-di-app-api.byd.com/api"
AUTH_URL = f"{API_BASE}/auth/login"
REFRESH_URL = f"{API_BASE}/auth/refresh"
USER_AGENT = "BYDAutoLink/1.0 (uniclaw)"

# BYD app identity defaults (overridden via constructor from config)
_DEFAULT_APP_KEY = "byd_eu_app"
_DEFAULT_APP_SECRET = "byd_eu_secret_2023"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


def _sign_request(params: dict, timestamp: str, app_secret: str) -> str:
    """Generate BYD API request signature.

    BYD uses an HMAC-style signature: md5(sorted_params + timestamp + app_secret).
    MD5 is mandated by the BYD API protocol — not a choice.
    """
    sorted_keys = sorted(params.keys())
    sign_str = "&".join(f"{k}={params[k]}" for k in sorted_keys if params[k])
    sign_str += f"&timestamp={timestamp}&key={app_secret}"
    return hashlib.md5(sign_str.encode(), usedforsecurity=False).hexdigest()  # noqa: S324


class BydClient:
    """Async client for the BYD vehicle API."""

    def __init__(
        self,
        username: str,
        password: str,
        app_key: str = _DEFAULT_APP_KEY,
        app_secret: str = _DEFAULT_APP_SECRET,
    ):
        self.username = username
        self.password = password
        self._app_key = app_key
        self._app_secret = app_secret
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()

        # Auth state
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0
        self._user_id: str | None = None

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
            "x-app-key": self._app_key,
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
        auth: bool = True,
    ) -> dict:
        session = await self._ensure_session()
        headers = self._headers(auth=auth)
        logger.debug("%s %s", method, url)

        kwargs: dict[str, Any] = {"headers": headers, "ssl": self._ssl}
        if json_body is not None:
            kwargs["json"] = json_body

        async with session.request(method, url, **kwargs) as resp:
            return await self._handle_response(resp)

    async def _get(self, url: str, **kwargs) -> dict:
        return await self._request("GET", url, **kwargs)

    async def _post(self, url: str, **kwargs) -> dict:
        return await self._request("POST", url, **kwargs)

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        text = await resp.text()

        if resp.status == 401:
            raise AuthError("BYD API authentication failed (HTTP 401)")
        if resp.status == 429:
            raise RateError("BYD API rate limit exceeded (HTTP 429)")
        if resp.status == 204:
            return {}

        if resp.status >= 400:
            logger.error("BYD API error %d: %s", resp.status, text[:500])
            raise VehicleApiError(
                f"BYD API error (HTTP {resp.status}): {text[:200]}"
            )

        if not text or not text.strip():
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            logger.error("Non-JSON response: %s", text[:500])
            raise VehicleApiError(f"Non-JSON response (HTTP {resp.status})")

        # BYD API wraps responses in a status/code + data structure
        code = data.get("code", data.get("status", 0))
        if isinstance(code, int) and code != 0 and code != 200:
            msg = data.get("message", data.get("msg", str(data)))
            if code in (401, 403, 1001, 1003):
                raise AuthError(f"BYD auth error {code}: {msg}")
            raise VehicleApiError(f"BYD API error {code}: {msg}")

        return data.get("data", data)

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Login with username/password to get session tokens.

        BYD uses a password hash + timestamp signature for auth.
        Returns True on success.
        """
        try:
            timestamp = str(int(time.time() * 1000))
            password_hash = hashlib.md5(self.password.encode(), usedforsecurity=False).hexdigest()  # noqa: S324 — BYD protocol requirement
            body = {
                "username": self.username,
                "password": password_hash,
                "appKey": self._app_key,
                "timestamp": timestamp,
                "deviceType": "android",
            }
            body["sign"] = _sign_request(body, timestamp, self._app_secret)

            data = await self._post(AUTH_URL, json_body=body, auth=False)
            self._extract_tokens(data)
            logger.info("BYD authentication successful (user=%s)", self._user_id)
            return True
        except AuthError:
            raise
        except Exception as e:
            raise AuthError(f"BYD authentication failed: {e}") from e

    async def refresh_session(self) -> bool:
        """Refresh the session using the refresh token.

        Returns True on success.
        """
        if not self._refresh_token:
            logger.info("No refresh token available for BYD session refresh")
            return False

        try:
            body = {
                "refresh_token": self._refresh_token,
                "appKey": self._app_key,
            }
            data = await self._post(REFRESH_URL, json_body=body, auth=False)
            self._extract_tokens(data)
            logger.info("BYD session refreshed via refresh token")
            return True
        except Exception as e:
            logger.warning("BYD session refresh failed: %s", e)
            return False

    def _extract_tokens(self, data: dict) -> None:
        """Extract auth tokens from login/refresh response."""
        self._access_token = data.get("access_token") or data.get("token")
        if not self._access_token:
            raise AuthError("No access token in BYD auth response")
        self._refresh_token = data.get("refresh_token", self._refresh_token)
        self._user_id = data.get("user_id") or data.get("userId")
        expires_in = data.get("expires_in", data.get("expiresIn", 7200))
        self._token_expiry = time.time() + int(expires_in) - 60

    async def _ensure_token(self) -> None:
        """Ensure we have a valid access token; refresh if expired."""
        if self._access_token and time.time() < self._token_expiry:
            return
        if self._refresh_token:
            success = await self.refresh_session()
            if success:
                return
        raise AuthError("BYD access token expired and refresh failed")

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/list"
        data = await self._get(url)
        # BYD may return vehicles under various keys
        raw = data if isinstance(data, list) else data.get("vehicles", data.get("vehicleList", []))
        self.vehicles = raw if isinstance(raw, list) else []
        logger.info("BYD: found %d vehicle(s)", len(self.vehicles))
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get the current status of a vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/status"
        return await self._get(url)

    async def get_vehicle_location(self, vehicle_id: str) -> dict:
        """Get the last known location of the vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/location"
        return await self._get(url)

    async def get_vehicle_charging(self, vehicle_id: str) -> dict:
        """Get the charging status of the vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/charging"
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
        self.last_action_id = data.get("commandId") or data.get("requestId")
        return data

    async def unlock(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/unlock"
        data = await self._post(url, json_body={"action": "unlock"})
        self.last_action_id = data.get("commandId") or data.get("requestId")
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
        self.last_action_id = data.get("commandId") or data.get("requestId")
        return data

    async def stop_climate(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/climate"
        data = await self._post(url, json_body={"action": "stop"})
        self.last_action_id = data.get("commandId") or data.get("requestId")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge"
        data = await self._post(url, json_body={"action": "start"})
        self.last_action_id = data.get("commandId") or data.get("requestId")
        return data

    async def stop_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge"
        data = await self._post(url, json_body={"action": "stop"})
        self.last_action_id = data.get("commandId") or data.get("requestId")
        return data

    async def set_charge_limits(
        self, vehicle_id: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/charge/limit"
        body = {
            "acChargeLimit": ac_limit,
            "dcChargeLimit": dc_limit,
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
        url = f"{API_BASE}/vehicle/{vehicle_id}/command/{self.last_action_id}/status"
        try:
            data = await self._get(url)
            status = str(data.get("status", data.get("state", ""))).lower()
            return status in ("complete", "completed", "success", "finished", "")
        except VehicleApiError:
            return True
