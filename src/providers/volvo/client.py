"""Standalone Volvo Cars API client.

Reimplemented from the ha-volvo-cars Home Assistant integration
(https://github.com/thomasddn/ha-volvo-cars). Communicates with the
Volvo Cars Connected Vehicle API (newer AAOS platform).
"""

import json
import os
import ssl
import time
from typing import Any

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

VOLVO_AUTH_URL = "https://volvoid.eu.volvocars.com/as/token.oauth2"
VOLVO_API_URL = "https://api.volvocars.com"
VOLVO_CONNECTED_API = f"{VOLVO_API_URL}/connected-vehicle/v2"
VOLVO_ENERGY_API = f"{VOLVO_API_URL}/energy/v1"

# Volvo OAuth2 constants
VOLVO_TOKEN_URL = VOLVO_AUTH_URL
VOLVO_SCOPE = "openid email profile care_by_volvo:financial_information:invoice:read care_by_volvo:financial_information:order:read customer:attributes customer:attributes:write order:attributes vehicle:attributes tsp_customer_api:all conve:brake_status conve:climatization_start_stop conve:command_accessibility conve:commands conve:diagnostics_engine_status conve:diagnostics_workshop conve:doors_status conve:engine_status conve:environment conve:fuel_status conve:honk_flash conve:lock conve:lock_status conve:navigation conve:odometer_status conve:trip_statistics conve:tyre_status conve:unlock conve:vehicle_relation conve:warnings conve:windows_status energy:battery_charge_level energy:charging_connection_status energy:charging_system_status energy:electric_range energy:estimated_charging_time energy:recharge_status"

# Public OAuth2 app credentials extracted from the Volvo Cars mobile app.
# Same for all users — not a per-user secret (like FORD_APP_ID, GM_CLIENT_ID, etc.)
VOLVO_OAUTH_BASIC = os.environ.get(
    "VOLVO_OAUTH_BASIC",
    "Basic aDRZZjBiOlU4WWtTYlZsNnh3c2c1WVFxWmZyZ1ZtSWFEcGhPc3kxUENhVXNpY1F0bzNUUjVrd2FKc2U0QVpkZ2ZJZmNMeXc=",
)


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class VolvoClient:
    """Async client for the Volvo Cars Connected Vehicle API."""

    def __init__(
        self,
        username: str,
        password: str,
        vcc_api_key: str,
    ):
        self.username = username
        self.password = password
        self.vcc_api_key = vcc_api_key
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0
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
            "vcc-api-key": self.vcc_api_key,
        }

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == 429:
            raise RateError("Volvo API rate limit exceeded")

        if resp.status == 401:
            raise AuthError("Volvo API authentication failed (401)")

        if resp.status == 403:
            raise AuthError("Volvo API access forbidden (403)")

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
                    f"Volvo API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        if resp.status >= 400:
            error_data = data.get("error", data)
            error_msg = error_data.get("message", str(error_data)) if isinstance(error_data, dict) else str(error_data)
            raise VehicleApiError(
                f"Volvo API error (HTTP {resp.status}): {error_msg}"
            )

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Volvo ID using username/password (ROPC flow)."""
        session = await self._ensure_session()

        payload = {
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
            "scope": VOLVO_SCOPE,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": VOLVO_OAUTH_BASIC,
        }

        logger.debug("POST %s (Volvo OAuth login)", VOLVO_TOKEN_URL)
        try:
            async with session.post(
                VOLVO_TOKEN_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Volvo OAuth login failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Volvo OAuth connection error: {e}") from e

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 1800)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("Volvo OAuth did not return an access token")

        logger.info("Volvo authentication successful")
        return True

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token."""
        if not self._refresh_token:
            logger.info("No Volvo refresh token available")
            return False

        session = await self._ensure_session()

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": VOLVO_OAUTH_BASIC,
        }

        logger.debug("POST %s (Volvo token refresh)", VOLVO_TOKEN_URL)
        try:
            async with session.post(
                VOLVO_TOKEN_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("Volvo token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("Volvo token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 1800)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        logger.info("Volvo token refreshed successfully")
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

    async def _get(self, url: str) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        logger.debug("GET %s", url)
        async with session.get(
            url, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def _post(self, url: str, body: dict | None = None) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        logger.debug("POST %s", url)
        async with session.post(
            url, json=body or {}, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Fetch list of vehicles on the account."""
        data = await self._get(f"{VOLVO_CONNECTED_API}/vehicles")
        vehicle_list = data.get("vehicles", data.get("data", []))
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_details(self, vin: str) -> dict:
        """Get vehicle details."""
        return await self._get(f"{VOLVO_CONNECTED_API}/vehicles/{vin}")

    async def get_door_status(self, vin: str) -> dict:
        """Get door and window status."""
        return await self._get(f"{VOLVO_CONNECTED_API}/vehicles/{vin}/doors")

    async def get_diagnostics(self, vin: str) -> dict:
        """Get vehicle diagnostics."""
        return await self._get(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/diagnostics"
        )

    async def get_odometer(self, vin: str) -> dict:
        """Get odometer data."""
        return await self._get(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/odometer"
        )

    async def get_statistics(self, vin: str) -> dict:
        """Get trip statistics."""
        return await self._get(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/statistics"
        )

    async def get_tyres(self, vin: str) -> dict:
        """Get tyre status."""
        return await self._get(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/tyres"
        )

    async def get_warnings(self, vin: str) -> dict:
        """Get vehicle warnings."""
        return await self._get(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/warnings"
        )

    async def get_recharge_status(self, vin: str) -> dict:
        """Get recharge/battery status (energy API)."""
        return await self._get(
            f"{VOLVO_ENERGY_API}/vehicles/{vin}/recharge-status"
        )

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get combined vehicle status from multiple endpoints."""
        result: dict[str, Any] = {}

        for name, getter in [
            ("doors", self.get_door_status),
            ("diagnostics", self.get_diagnostics),
            ("odometer", self.get_odometer),
            ("warnings", self.get_warnings),
            ("recharge", self.get_recharge_status),
        ]:
            try:
                data = await getter(vin)
                result[name] = data
            except VehicleApiError as e:
                logger.debug("Volvo %s endpoint unavailable for %s: %s", name, vin, e)
                result[name] = {}

        return result

    async def request_refresh(self, vin: str) -> None:
        """Request the vehicle to push fresh data."""
        # Volvo doesn't have a dedicated refresh endpoint; re-fetching is sufficient
        await self.get_vehicle_status(vin)

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle doors."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/lock",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo lock command sent for %s", vin)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle doors."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/unlock",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo unlock command sent for %s", vin)
        return data

    # ── Climate ─────────────────────────────────────────────────────

    async def start_climatization(self, vin: str) -> dict:
        """Start climate pre-conditioning."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/climatization-start",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo climatization start sent for %s", vin)
        return data

    async def stop_climatization(self, vin: str) -> dict:
        """Stop climate pre-conditioning."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/climatization-stop",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo climatization stop sent for %s", vin)
        return data

    # ── Engine ──────────────────────────────────────────────────────

    async def start_engine(self, vin: str, duration_minutes: int = 15) -> dict:
        """Remote start engine."""
        body = {"runtimeMinutes": duration_minutes}
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/engine-start",
            body=body,
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo engine start sent for %s", vin)
        return data

    async def stop_engine(self, vin: str) -> dict:
        """Remote stop engine."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/engine-stop",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo engine stop sent for %s", vin)
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charging(self, vin: str) -> dict:
        """Start charging."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/charging-start",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo charge start sent for %s", vin)
        return data

    async def stop_charging(self, vin: str) -> dict:
        """Stop charging."""
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/charging-stop",
        )
        self.last_command_id = data.get("data", {}).get("invokeStatus", data.get("invokeStatus"))
        logger.info("Volvo charge stop sent for %s", vin)
        return data

    async def set_charge_limit(self, vin: str, limit_percent: int) -> dict:
        """Set the charge limit percentage."""
        body = {"chargeLimit": limit_percent}
        data = await self._post(
            f"{VOLVO_CONNECTED_API}/vehicles/{vin}/commands/charge-limit",
            body=body,
        )
        logger.info("Volvo charge limit set to %d%% for %s", limit_percent, vin)
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command completed. Returns True if done."""
        if not self.last_command_id:
            return True
        # Volvo commands return invoke status directly
        status = str(self.last_command_id).upper()
        return status in ("COMPLETED", "DELIVERED", "RUNNING", "FAILED")
