"""Standalone FordPass API client.

Reimplemented from the fordpass-ha Home Assistant integration
(https://github.com/itchannel/fordpass-ha). Communicates with the Ford
cloud API to control Ford vehicles.
"""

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

BASE_URL = "https://usapi.cv.ford.com"
SSO_URL = "https://sso.ci.ford.com"
FORD_APP_ID = "71A3AD0A-CF46-4CCF-B473-FC7FE5BC4592"
FORD_CLIENT_ID = "9fb503e0-715b-47e8-adfd-ad4b7770f73b"
FORD_USER_AGENT = "FordPass/26 CFNetwork/1408.0.4 Darwin/22.5.0"
TOKEN_URL = f"{SSO_URL}/v1.0/endpoint/default/token"
AUTONOMIC_URL = "https://accounts.autonomic.ai/v1/auth/oidc-token"
AUTONOMIC_ACCOUNT_URL = "https://api.autonomic.ai"

# Ford API status codes
_RATE_LIMIT_STATUS = 429


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class FordPassClient:
    """Async client for the FordPass API."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._autonomic_token: str | None = None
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
            "Application-Id": FORD_APP_ID,
            "auth-token": self._autonomic_token or "",
            "User-Agent": FORD_USER_AGENT,
        }

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == _RATE_LIMIT_STATUS:
            raise RateError("Ford API rate limit exceeded")

        if resp.status == 401:
            raise AuthError("Ford API authentication failed (401)")

        if resp.status == 403:
            raise AuthError("Ford API access forbidden (403)")

        text = await resp.text()

        if resp.status == 200 and not text:
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            if resp.status >= 400:
                raise VehicleApiError(
                    f"Ford API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        if resp.status >= 400:
            error_msg = data.get("message", data.get("error", str(data)))
            raise VehicleApiError(f"Ford API error (HTTP {resp.status}): {error_msg}")

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Ford SSO and obtain Autonomic token.

        Ford uses a multi-step auth flow:
        1. Get OAuth2 token from Ford SSO with username/password
        2. Exchange Ford token for Autonomic token (vehicle API access)
        """
        session = await self._ensure_session()

        # Step 1: Ford SSO OAuth2 token
        sso_payload = {
            "client_id": FORD_CLIENT_ID,
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
        }
        sso_headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": FORD_USER_AGENT,
        }

        logger.debug("POST %s (Ford SSO login)", TOKEN_URL)
        try:
            async with session.post(
                TOKEN_URL,
                data=sso_payload,
                headers=sso_headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Ford SSO login failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Ford SSO connection error: {e}") from e

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("Ford SSO did not return an access token")

        # Step 2: Exchange for Autonomic token
        await self._get_autonomic_token()

        logger.info("Ford authentication successful")
        return True

    async def _get_autonomic_token(self) -> None:
        """Exchange Ford SSO token for Autonomic API token."""
        session = await self._ensure_session()

        payload = {
            "subject_token": self._access_token,
            "subject_issuer": "fordpass",
            "client_id": "fordpass-prod",
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
        }

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Autonomic token exchange)", AUTONOMIC_URL)
        try:
            async with session.post(
                AUTONOMIC_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Autonomic token exchange failed (HTTP {resp.status}): {text[:500]}"
                    )
                data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Autonomic connection error: {e}") from e

        self._autonomic_token = data.get("access_token")
        if not self._autonomic_token:
            raise AuthError("Autonomic did not return an access token")

        logger.info("Autonomic token obtained")

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token using the refresh token."""
        if not self._refresh_token:
            logger.info("No refresh token available, full re-auth needed")
            return False

        session = await self._ensure_session()

        payload = {
            "client_id": FORD_CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": FORD_USER_AGENT,
        }

        logger.debug("POST %s (Ford token refresh)", TOKEN_URL)
        try:
            async with session.post(
                TOKEN_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("Ford token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("Ford token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        await self._get_autonomic_token()
        logger.info("Ford token refreshed successfully")
        return True

    @property
    def is_token_valid(self) -> bool:
        return self._autonomic_token is not None and time.time() < self._token_expiry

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

    async def _put(self, url: str, body: dict | None = None) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        logger.debug("PUT %s", url)
        async with session.put(
            url, json=body or {}, headers=self._auth_headers(), ssl=self._ssl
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

    async def _delete(self, url: str) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        logger.debug("DELETE %s", url)
        async with session.delete(
            url, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Fetch list of vehicles on the account."""
        data = await self._get(f"{BASE_URL}/api/users/vehicles")
        # Ford returns vehicles under different keys depending on API version
        vehicle_list = data.get("vehicles", data.get("userVehicles", {}).get("vehicleDetails", []))
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get cached vehicle status."""
        data = await self._get(
            f"{BASE_URL}/api/vehicles/v5/{vin}/status"
        )
        return data

    async def request_refresh(self, vin: str) -> None:
        """Request the vehicle to push fresh status data."""
        await self._put(
            f"{BASE_URL}/api/vehicles/v5/{vin}/status",
        )

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle doors."""
        data = await self._put(
            f"{BASE_URL}/api/vehicles/v2/{vin}/doors/lock",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford lock command sent for %s (cmd=%s)", vin, self.last_command_id)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle doors."""
        data = await self._delete(
            f"{BASE_URL}/api/vehicles/v2/{vin}/doors/lock",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford unlock command sent for %s (cmd=%s)", vin, self.last_command_id)
        return data

    # ── Engine Start / Stop ─────────────────────────────────────────

    async def start_engine(self, vin: str) -> dict:
        """Remote start the engine."""
        data = await self._put(
            f"{BASE_URL}/api/vehicles/v2/{vin}/engine/start",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford engine start command sent for %s", vin)
        return data

    async def stop_engine(self, vin: str) -> dict:
        """Remote stop the engine."""
        data = await self._delete(
            f"{BASE_URL}/api/vehicles/v2/{vin}/engine/start",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford engine stop command sent for %s", vin)
        return data

    # ── Climate (via remote start) ──────────────────────────────────

    async def start_climate(
        self,
        vin: str,
        temp_f: int = 72,
        defrost: bool = False,
        heated_steering: bool = False,
    ) -> dict:
        """Start climate control via remote start with climate settings."""
        # Ford uses remote start to control climate; pass climate body
        body: dict[str, Any] = {
            "remoteStartType": 0,
            "climateSettings": {
                "setTemperature": temp_f,
                "defrostMode": defrost,
                "heatedSteeringWheel": heated_steering,
            },
        }
        data = await self._put(
            f"{BASE_URL}/api/vehicles/v2/{vin}/engine/start",
            body=body,
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford climate start command sent for %s (temp=%dF)", vin, temp_f)
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop climate control by stopping engine."""
        return await self.stop_engine(vin)

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start charging (EV/PHEV)."""
        data = await self._put(
            f"{BASE_URL}/api/vehicles/v2/{vin}/charge",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford charge start command sent for %s", vin)
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop charging (EV/PHEV)."""
        data = await self._delete(
            f"{BASE_URL}/api/vehicles/v2/{vin}/charge",
        )
        self.last_command_id = data.get("commandId")
        logger.info("Ford charge stop command sent for %s", vin)
        return data

    async def set_charge_limits(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        """Set charge target levels."""
        body = {
            "chargeTargets": {
                "acChargeTarget": ac_limit,
                "dcChargeTarget": dc_limit,
            }
        }
        data = await self._put(
            f"{BASE_URL}/api/vehicles/v2/{vin}/charge/targets",
            body=body,
        )
        logger.info("Ford charge limits set for %s: ac=%d, dc=%d", vin, ac_limit, dc_limit)
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command has completed. Returns True if done."""
        if not self.last_command_id:
            return True
        try:
            data = await self._get(
                f"{BASE_URL}/api/vehicles/v2/{vin}/commands/{self.last_command_id}"
            )
            status = data.get("status", "").upper()
            return status in ("COMPLETED", "SUCCESS", "FAILED")
        except VehicleApiError:
            return True
