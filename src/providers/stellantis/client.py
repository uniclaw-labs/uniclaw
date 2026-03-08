"""Standalone Stellantis Connected Vehicle API client.

Reimplemented from the hass-stellantis Home Assistant integration
(https://github.com/Cyr-ius/hass-stellantis).  Communicates with
the Stellantis Connected Vehicle API (Groupe PSA) to control vehicles
from Citroen, Peugeot, DS, Opel, Vauxhall, Fiat, Jeep, and Alfa Romeo.

Base URL: https://api.groupe-psa.com/connectedcar/v4
"""

import asyncio
import json
import ssl
import time
import uuid
from typing import Any
from urllib.parse import urlencode

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# ── API Configuration ──────────────────────────────────────────────

BASE_URL = "https://api.groupe-psa.com/connectedcar/v4"

AUTH_URL = "https://idpcvs.{brand}.com/am/oauth2/access_token"

# Brand-specific client IDs and realm configuration
BRAND_CONFIG = {
    "citroen": {
        "client_id": "5c033cb1-56b2-4d87-b4f7-9e9ac1ec2da3",
        "realm": "clientsB2CCitroen",
        "auth_domain": "citroen",
        "scheme": "mymacsdk",
        "site_code": "AP_FR_ESP",
    },
    "peugeot": {
        "client_id": "1eebc2d5-5df3-459b-a624-20abfcf82530",
        "realm": "clientsB2CPeugeot",
        "auth_domain": "peugeot",
        "scheme": "mymap",
        "site_code": "AP_FR_ESP",
    },
    "ds": {
        "client_id": "cbf74ee7-a303-4c3d-aba3-29f5994e2dfa",
        "realm": "clientsB2CDS",
        "auth_domain": "dfrancep",
        "scheme": "mymdssdk",
        "site_code": "AP_FR_ESP",
    },
    "opel": {
        "client_id": "07364655-93cb-4c49-90e5-8608a8e5b196",
        "realm": "clientsB2COpel",
        "auth_domain": "opel",
        "scheme": "mymopsdk",
        "site_code": "AP_DE_ESP",
    },
    "vauxhall": {
        "client_id": "07364655-93cb-4c49-90e5-8608a8e5b196",
        "realm": "clientsB2CVauxhall",
        "auth_domain": "vauxhall",
        "scheme": "mymvxsdk",
        "site_code": "AP_GB_ESP",
    },
    "fiat": {
        "client_id": "3b794a1e-60c2-40c6-9a6b-8f7e3f2e7b7d",
        "realm": "clientsB2CFiat",
        "auth_domain": "fiat",
        "scheme": "mymfisdk",
        "site_code": "AP_IT_ESP",
    },
    "jeep": {
        "client_id": "5c033cb1-56b2-4d87-b4f7-9e9ac1ec2da3",
        "realm": "clientsB2CJeep",
        "auth_domain": "jeep",
        "scheme": "mymjpsdk",
        "site_code": "AP_IT_ESP",
    },
    "alfaromeo": {
        "client_id": "5c033cb1-56b2-4d87-b4f7-9e9ac1ec2da3",
        "realm": "clientsB2CAlfaRomeo",
        "auth_domain": "alfaromeo",
        "scheme": "mymarsdk",
        "site_code": "AP_IT_ESP",
    },
}

_MIN_REQUEST_INTERVAL = 3.0  # seconds


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class StellantisClient:
    """Async client for the Stellantis Connected Vehicle API."""

    def __init__(
        self,
        username: str,
        password: str,
        brand: str = "peugeot",
    ):
        self.username = username
        self.password = password
        self.brand = brand.lower()

        if self.brand not in BRAND_CONFIG:
            raise ValueError(
                f"Unsupported Stellantis brand: {brand}. "
                f"Supported: {', '.join(BRAND_CONFIG.keys())}"
            )

        config = BRAND_CONFIG[self.brand]
        self.client_id = config["client_id"]
        self.realm = config["realm"]
        self.auth_domain = config["auth_domain"]
        self.site_code = config["site_code"]
        self.auth_url = AUTH_URL.format(brand=self.auth_domain)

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
        self.last_action_id: str | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _throttle(self) -> None:
        """Enforce minimum request interval."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < _MIN_REQUEST_INTERVAL:
            await asyncio.sleep(_MIN_REQUEST_INTERVAL - elapsed)
        self._last_request_time = time.monotonic()

    def _auth_headers(self) -> dict[str, str]:
        """Build headers with OAuth2 bearer token."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/hal+json",
            "User-Agent": f"Stellantis-UniClaw/1.0 ({self.brand})",
            "x-introspect-realm": self.realm,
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
                logger.info("Stellantis token refresh failed, re-authenticating")

        await self.login()

    async def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        params: dict | None = None,
    ) -> dict:
        """Make an authenticated request to the Stellantis API."""
        await self._ensure_token()
        await self._throttle()
        session = await self._ensure_session()
        url = f"{BASE_URL}{path}"
        headers = self._auth_headers()

        # Add client_id as query parameter (required by Stellantis API)
        if params is None:
            params = {}
        params["client_id"] = self.client_id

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
            raise VehicleApiError(f"Stellantis network error: {e}") from e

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
            raise RateError("Stellantis API rate limit exceeded")
        if resp.status == 401:
            self._access_token = None
            self._token_expiry = 0
            raise AuthError("Stellantis authentication expired")
        if resp.status == 403:
            raise AuthError("Stellantis access denied (HTTP 403)")
        if resp.status == 204:
            return {}  # No content — success for commands
        if resp.status >= 400:
            raise VehicleApiError(
                f"Stellantis API error (HTTP {resp.status}): {text[:500]}"
            )

        if not text or text.strip() == "":
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            raise VehicleApiError(
                f"Non-JSON response from Stellantis API: {text[:500]}"
            )

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def login(self) -> dict:
        """Authenticate with Stellantis Identity via OAuth2 password grant.

        The Stellantis OAuth2 endpoint requires x-www-form-urlencoded body
        with grant_type=password.
        """
        session = await self._ensure_session()

        auth_body = {
            "grant_type": "password",
            "client_id": self.client_id,
            "username": self.username,
            "password": self.password,
            "scope": "openid profile",
        }

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "x-introspect-realm": self.realm,
        }

        logger.debug("POST %s (Stellantis OAuth2 login)", self.auth_url)
        try:
            async with session.post(
                self.auth_url,
                data=urlencode(auth_body),
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status in (400, 401):
                    raise AuthError(
                        f"Stellantis login failed (HTTP {resp.status}): {text[:300]}"
                    )
                if resp.status >= 400:
                    raise VehicleApiError(
                        f"Stellantis auth error (HTTP {resp.status}): {text[:500]}"
                    )

                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    raise AuthError(f"Non-JSON auth response: {text[:300]}")
        except aiohttp.ClientError as e:
            raise AuthError(f"Stellantis auth network error: {e}") from e

        self._access_token = data.get("access_token")
        self._refresh_token = data.get("refresh_token")
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in Stellantis auth response")

        logger.info(
            "Stellantis login successful for %s (token expires in %ds)",
            self.brand,
            expires_in,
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
            "x-introspect-realm": self.realm,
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
                        f"Stellantis token refresh failed (HTTP {resp.status}): {text[:300]}"
                    )
                data = json.loads(text)
        except aiohttp.ClientError as e:
            raise AuthError(f"Stellantis token refresh network error: {e}") from e

        self._access_token = data.get("access_token")
        new_refresh = data.get("refresh_token")
        if new_refresh:
            self._refresh_token = new_refresh
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in Stellantis refresh response")

        logger.info("Stellantis token refreshed (expires in %ds)", expires_in)

    async def refresh_session(self) -> bool:
        """Refresh the session. Returns True on success."""
        try:
            if self._refresh_token:
                await self._refresh_access_token()
            else:
                await self.login()
            return True
        except Exception as e:
            logger.warning("Stellantis session refresh failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account.

        Endpoint: GET /user/vehicles
        """
        data = await self._get("/user/vehicles")

        # Stellantis returns vehicles in _embedded.vehicles (HAL format)
        embedded = data.get("_embedded", {})
        self.vehicles = embedded.get("vehicles", [])
        if not self.vehicles and isinstance(data, list):
            self.vehicles = data

        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get vehicle status.

        Endpoint: GET /user/vehicles/{vin}/status
        """
        data = await self._get(f"/user/vehicles/{vin}/status")
        return data

    async def get_vehicle_navigation(self, vin: str) -> dict:
        """Get vehicle navigation/location.

        Endpoint: GET /user/vehicles/{vin}/navigation
        """
        data = await self._get(f"/user/vehicles/{vin}/navigation")
        return data

    async def request_vehicle_data_sync(self, vin: str) -> dict:
        """Request fresh data from the vehicle (wakes the car).

        Endpoint: POST /user/vehicles/{vin}/status
        """
        data = await self._post(f"/user/vehicles/{vin}/status")
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Send remote door lock command.

        Endpoint: POST /user/vehicles/{vin}/doors/lock
        """
        data = await self._post(f"/user/vehicles/{vin}/doors/lock")
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    async def unlock(self, vin: str) -> dict:
        """Send remote door unlock command.

        Endpoint: POST /user/vehicles/{vin}/doors/unlock
        """
        data = await self._post(f"/user/vehicles/{vin}/doors/unlock")
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self, vin: str, temp: int = 72, defrost: bool = False
    ) -> dict:
        """Start remote HVAC.

        Endpoint: POST /user/vehicles/{vin}/hvac
        """
        # Convert Fahrenheit to Celsius for the API
        temp_celsius = round((temp - 32) * 5 / 9, 1)

        body: dict[str, Any] = {
            "action": "start",
            "targetTemperature": temp_celsius,
        }
        if defrost:
            body["defrost"] = True

        data = await self._post(f"/user/vehicles/{vin}/hvac", body)
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop remote HVAC.

        Endpoint: POST /user/vehicles/{vin}/hvac
        """
        body = {"action": "stop"}
        data = await self._post(f"/user/vehicles/{vin}/hvac", body)
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start remote charging.

        Endpoint: POST /user/vehicles/{vin}/charging
        """
        body = {"action": "start"}
        data = await self._post(f"/user/vehicles/{vin}/charging", body)
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop remote charging.

        Endpoint: POST /user/vehicles/{vin}/charging
        """
        body = {"action": "stop"}
        data = await self._post(f"/user/vehicles/{vin}/charging", body)
        self.last_action_id = data.get("actionId") or data.get("remoteActionId")
        return data

    async def set_charge_limits(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        """Set charge limits.

        Endpoint: PUT /user/vehicles/{vin}/charging/settings
        """
        body = {
            "chargingMode": "IMMEDIATE",
            "targetSoc": ac_limit,
        }
        data = await self._put(f"/user/vehicles/{vin}/charging/settings", body)
        return data

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, vin: str) -> bool:
        """Check if the last remote action has completed.

        Returns True if completed, False if still pending.
        """
        if not self.last_action_id:
            return True

        try:
            data = await self._get(
                f"/user/vehicles/{vin}/actions/{self.last_action_id}"
            )
            status = data.get("status", "").upper()
            return status in ("COMPLETED", "SUCCESS", "DONE")
        except VehicleApiError:
            return False
