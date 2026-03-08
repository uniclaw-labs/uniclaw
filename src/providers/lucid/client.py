"""Standalone Lucid Motors API client.

Custom aiohttp-based async client for the Lucid Motors connected-vehicle API.
Handles authentication (username/password with session tokens), vehicle
discovery, status retrieval, and remote commands.

Reference: https://github.com/borski/ha-lucidmotors
"""

import json
import ssl
import time
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

API_BASE = "https://api.lucidmotors.com/v1"
AUTH_URL = f"{API_BASE}/auth/login"
REFRESH_URL = f"{API_BASE}/auth/refresh"
USER_AGENT = "LucidMotors/1.0 (uniclaw)"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class LucidClient:
    """Async client for the Lucid Motors API."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password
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
            raise AuthError("Lucid API authentication failed (HTTP 401)")
        if resp.status == 429:
            raise RateError("Lucid API rate limit exceeded (HTTP 429)")
        if resp.status == 204:
            return {}

        if resp.status >= 400:
            logger.error("Lucid API error %d: %s", resp.status, text[:500])
            raise VehicleApiError(
                f"Lucid API error (HTTP {resp.status}): {text[:200]}"
            )

        if not text or not text.strip():
            return {}

        try:
            return json.loads(text)
        except (json.JSONDecodeError, ValueError):
            logger.error("Non-JSON response: %s", text[:500])
            raise VehicleApiError(f"Non-JSON response (HTTP {resp.status})")

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Login with username/password to get session tokens.

        Returns True on success.
        """
        try:
            body = {
                "username": self.username,
                "password": self.password,
            }
            data = await self._post(AUTH_URL, json_body=body, auth=False)
            self._extract_tokens(data)
            logger.info("Lucid authentication successful (user=%s)", self._user_id)
            return True
        except AuthError:
            raise
        except Exception as e:
            raise AuthError(f"Lucid authentication failed: {e}") from e

    async def refresh_session(self) -> bool:
        """Refresh the session using the refresh token.

        Returns True on success.
        """
        if not self._refresh_token:
            logger.info("No refresh token available for Lucid session refresh")
            return False

        try:
            body = {"refresh_token": self._refresh_token}
            data = await self._post(REFRESH_URL, json_body=body, auth=False)
            self._extract_tokens(data)
            logger.info("Lucid session refreshed via refresh token")
            return True
        except Exception as e:
            logger.warning("Lucid session refresh failed: %s", e)
            return False

    def _extract_tokens(self, data: dict) -> None:
        """Extract auth tokens from login/refresh response."""
        # The Lucid API may return tokens at different nesting levels
        session = data.get("session", data)
        self._access_token = session.get("access_token") or session.get("token")
        if not self._access_token:
            raise AuthError("No access token in Lucid auth response")
        self._refresh_token = session.get("refresh_token", self._refresh_token)
        self._user_id = session.get("user_id") or data.get("uid")
        expires_in = session.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

    async def _ensure_token(self) -> None:
        """Ensure we have a valid access token; refresh if expired."""
        if self._access_token and time.time() < self._token_expiry:
            return
        if self._refresh_token:
            success = await self.refresh_session()
            if success:
                return
        raise AuthError("Lucid access token expired and refresh failed")

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicles"
        data = await self._get(url)
        self.vehicles = data.get("vehicles", data.get("data", []))
        if isinstance(self.vehicles, dict):
            self.vehicles = [self.vehicles]
        logger.info("Lucid: found %d vehicle(s)", len(self.vehicles))
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vehicle_id: str) -> dict:
        """Get the current status of a vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/status"
        return await self._get(url)

    async def get_vehicle_state(self, vehicle_id: str) -> dict:
        """Get detailed vehicle state including battery, range, location."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/state"
        return await self._get(url)

    async def refresh_vehicle_data(self, vehicle_id: str) -> dict:
        """Request fresh data from the vehicle (wakes it up)."""
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/wake"
        return await self._post(url, json_body={})

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/lock"
        data = await self._post(url, json_body={})
        self.last_action_id = data.get("request_id") or data.get("commandId")
        return data

    async def unlock(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/unlock"
        data = await self._post(url, json_body={})
        self.last_action_id = data.get("request_id") or data.get("commandId")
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
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/climate/start"
        body: dict[str, Any] = {
            "target_temperature_celsius": temp_c,
        }
        if defrost:
            body["defrost"] = True
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("request_id") or data.get("commandId")
        return data

    async def stop_climate(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/climate/stop"
        data = await self._post(url, json_body={})
        self.last_action_id = data.get("request_id") or data.get("commandId")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/charge/start"
        data = await self._post(url, json_body={})
        self.last_action_id = data.get("request_id") or data.get("commandId")
        return data

    async def stop_charge(self, vehicle_id: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/charge/stop"
        data = await self._post(url, json_body={})
        self.last_action_id = data.get("request_id") or data.get("commandId")
        return data

    async def set_charge_limits(
        self, vehicle_id: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/charge/limit"
        body = {
            "charge_limit_percent": ac_limit,
            "dc_charge_limit_percent": dc_limit,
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
        url = f"{API_BASE}/vehicles/{vehicle_id}/commands/{self.last_action_id}/status"
        try:
            data = await self._get(url)
            status = data.get("status", "").lower()
            return status in ("complete", "completed", "success", "finished", "")
        except VehicleApiError:
            return True
