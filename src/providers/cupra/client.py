"""Standalone CUPRA / SEAT Connect API client.

Reimplemented from the ha-cupra Home Assistant integration
(https://github.com/daernsinstansen/ha-cupra).  Communicates with
the VW Group / SEAT / CUPRA API variant to control CUPRA and SEAT
vehicles.

Uses the VW Group identity platform and the MAL-3A API endpoint
(similar flow to Volkswagen / Skoda Connect).

Base URL: https://mal-3a.prd.eu.dp.vwg-connect.com
"""

import asyncio
import json
import ssl
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

# ── API Configuration ──────────────────────────────────────────────

BASE_URL = "https://mal-3a.prd.eu.dp.vwg-connect.com/api"

# CUPRA identity / OAuth2 endpoints (VW Group compatible)
AUTH_BASE = "https://identity.vwgroup.io"
TOKEN_URL = f"{AUTH_BASE}/oidc/v1/token"
AUTHORIZE_URL = f"{AUTH_BASE}/oidc/v1/authorize"

# Client configuration for CUPRA (defaults — override via env/config)
_DEFAULT_CLIENT_ID = "3c756d46-f1ba-4d78-9f9a-cff0d5292d51@apps_vw-dilab_com"
REDIRECT_URI = "cupra://identity-kit/login"
SCOPE = "openid profile address email phone"

# Brand-specific API key (unused in current implementation)
_DEFAULT_API_KEY = "afb0f7a6-4f7f-4c9f-a0f9-8d2c0e2e4c1a"

_MIN_REQUEST_INTERVAL = 3.0  # seconds


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class CupraClient:
    """Async client for the CUPRA / SEAT Connect API (VW Group variant)."""

    def __init__(
        self,
        username: str,
        password: str,
        client_id: str = _DEFAULT_CLIENT_ID,
    ):
        self.username = username
        self.password = password
        self._client_id = client_id

        # Auth state
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._id_token: str | None = None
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
            "Accept": "application/json",
            "User-Agent": "CUPRAApp/1.0 (iOS; UniClaw)",
            "X-App-Version": "1.0.0",
            "X-App-Name": "cupra",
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
                logger.info("CUPRA token refresh failed, re-authenticating")

        await self.login()

    async def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        params: dict | None = None,
    ) -> dict:
        """Make an authenticated request to the CUPRA API."""
        await self._ensure_token()
        await self._throttle()
        session = await self._ensure_session()
        url = f"{BASE_URL}{path}"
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
            raise VehicleApiError(f"CUPRA network error: {e}") from e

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
            raise RateError("CUPRA API rate limit exceeded")
        if resp.status == 401:
            self._access_token = None
            self._token_expiry = 0
            raise AuthError("CUPRA authentication expired")
        if resp.status == 403:
            raise AuthError("CUPRA access denied (HTTP 403)")
        if resp.status == 204:
            return {}  # No content — success for commands
        if resp.status >= 400:
            raise VehicleApiError(
                f"CUPRA API error (HTTP {resp.status}): {text[:500]}"
            )

        if not text or text.strip() == "":
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            raise VehicleApiError(
                f"Non-JSON response from CUPRA API: {text[:500]}"
            )

        # Check for API-level errors
        if isinstance(data, dict):
            error = data.get("error") or data.get("errorCode")
            if error:
                error_msg = data.get("error_description", data.get("message", str(error)))
                if "auth" in error_msg.lower() or "token" in error_msg.lower():
                    raise AuthError(f"CUPRA auth error: {error_msg}")
                raise VehicleApiError(f"CUPRA API error: {error_msg}")

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def login(self) -> dict:
        """Authenticate with VW Group Identity for CUPRA.

        This follows the VW Group OAuth2 flow:
        1. Initialize auth session
        2. Submit credentials
        3. Exchange authorization code for tokens
        """
        session = await self._ensure_session()

        # Step 1: Start OAuth2 authorization flow
        # Get the login page / CSRF token
        auth_params = {
            "response_type": "code id_token token",
            "client_id": self._client_id,
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPE,
            "nonce": str(uuid.uuid4()),
            "state": str(uuid.uuid4()),
        }

        logger.debug("GET %s (CUPRA auth init)", AUTHORIZE_URL)
        try:
            async with session.get(
                AUTHORIZE_URL,
                params=auth_params,
                ssl=self._ssl,
                allow_redirects=False,
            ) as resp:
                # VW Group identity might redirect to a login form
                # or return a form with CSRF token
                text = await resp.text()
                str(resp.url)

                # Extract CSRF token and relay state from response
                csrf_token = ""
                relay_state = ""
                hmac_value = ""

                # Parse from form fields or headers
                for line in text.split("\n"):
                    if "csrf" in line.lower() and "value" in line.lower():
                        parts = line.split('value="')
                        if len(parts) > 1:
                            csrf_token = parts[1].split('"')[0]
                    if "relayState" in line and "value" in line:
                        parts = line.split('value="')
                        if len(parts) > 1:
                            relay_state = parts[1].split('"')[0]
                    if "hmac" in line and "value" in line:
                        parts = line.split('value="')
                        if len(parts) > 1:
                            hmac_value = parts[1].split('"')[0]

        except aiohttp.ClientError as e:
            raise AuthError(f"CUPRA auth init network error: {e}") from e

        # Step 2: Submit credentials
        login_body = {
            "email": self.username,
            "password": self.password,
            "relayState": relay_state,
            "_csrf": csrf_token,
            "hmac": hmac_value,
        }

        login_submit_url = f"{AUTH_BASE}/signin-service/v1/{self._client_id}/login/identifier"

        logger.debug("POST %s (CUPRA login)", login_submit_url)
        try:
            async with session.post(
                login_submit_url,
                data=urlencode(login_body),
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": "CUPRAApp/1.0 (iOS)",
                },
                ssl=self._ssl,
                allow_redirects=False,
            ) as resp:
                text = await resp.text()

                if resp.status == 401 or resp.status == 400:
                    raise AuthError(
                        f"CUPRA login failed (HTTP {resp.status}): invalid credentials"
                    )

                # Follow redirect chain to extract authorization code
                redirect_url = resp.headers.get("Location", "")

        except aiohttp.ClientError as e:
            raise AuthError(f"CUPRA login network error: {e}") from e

        # Step 3: Follow redirects to get the auth code
        auth_code = None
        max_redirects = 10
        current_url = redirect_url

        for _ in range(max_redirects):
            if not current_url:
                break

            # Check if we have reached the redirect URI with the code
            if current_url.startswith(REDIRECT_URI):
                parsed = urlparse(current_url)
                # Code could be in fragment or query
                fragment_params = parse_qs(parsed.fragment)
                query_params = parse_qs(parsed.query)
                auth_code = (
                    fragment_params.get("code", [None])[0]
                    or query_params.get("code", [None])[0]
                )

                # Also extract id_token from fragment if present
                id_token = fragment_params.get("id_token", [None])[0]
                if id_token:
                    self._id_token = id_token

                # Extract access_token from fragment if present
                token = fragment_params.get("access_token", [None])[0]
                if token:
                    self._access_token = token
                    expires_in = fragment_params.get("expires_in", [3600])[0]
                    self._token_expiry = time.time() + int(expires_in)

                break

            try:
                async with session.get(
                    current_url,
                    ssl=self._ssl,
                    allow_redirects=False,
                ) as resp:
                    current_url = resp.headers.get("Location", "")
            except aiohttp.ClientError:
                break

        # If we already got the access token from the fragment, we are done
        if self._access_token:
            logger.info("CUPRA login successful (implicit flow)")
            return {"access_token": self._access_token}

        # Step 4: Exchange auth code for tokens
        if not auth_code:
            raise AuthError(
                "Failed to obtain authorization code from CUPRA identity"
            )

        token_body = {
            "grant_type": "authorization_code",
            "client_id": self._client_id,
            "code": auth_code,
            "redirect_uri": REDIRECT_URI,
        }

        logger.debug("POST %s (CUPRA token exchange)", TOKEN_URL)
        try:
            async with session.post(
                TOKEN_URL,
                data=urlencode(token_body),
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise AuthError(
                        f"CUPRA token exchange failed (HTTP {resp.status}): {text[:300]}"
                    )

                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    raise AuthError(f"Non-JSON token response: {text[:300]}")
        except aiohttp.ClientError as e:
            raise AuthError(f"CUPRA token exchange network error: {e}") from e

        self._access_token = data.get("access_token")
        self._refresh_token = data.get("refresh_token")
        self._id_token = data.get("id_token") or self._id_token
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in CUPRA token response")

        logger.info("CUPRA login successful (token expires in %ds)", expires_in)
        return data

    async def _refresh_access_token(self) -> None:
        """Refresh the OAuth2 access token using the refresh token."""
        if not self._refresh_token:
            raise AuthError("No refresh token available")

        session = await self._ensure_session()

        refresh_body = {
            "grant_type": "refresh_token",
            "client_id": self._client_id,
            "refresh_token": self._refresh_token,
        }

        logger.debug("POST %s (CUPRA token refresh)", TOKEN_URL)
        try:
            async with session.post(
                TOKEN_URL,
                data=urlencode(refresh_body),
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise AuthError(
                        f"CUPRA token refresh failed (HTTP {resp.status}): {text[:300]}"
                    )
                data = json.loads(text)
        except aiohttp.ClientError as e:
            raise AuthError(f"CUPRA token refresh network error: {e}") from e

        self._access_token = data.get("access_token")
        new_refresh = data.get("refresh_token")
        if new_refresh:
            self._refresh_token = new_refresh
        new_id = data.get("id_token")
        if new_id:
            self._id_token = new_id
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in CUPRA refresh response")

        logger.info("CUPRA token refreshed (expires in %ds)", expires_in)

    async def refresh_session(self) -> bool:
        """Refresh the session. Returns True on success."""
        try:
            if self._refresh_token:
                await self._refresh_access_token()
            else:
                await self.login()
            return True
        except Exception as e:
            logger.warning("CUPRA session refresh failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account.

        Uses the VW Connect API: GET /vehicles
        """
        data = await self._get("/vehicles")

        # VW Group APIs return vehicles under different structures
        if isinstance(data, list):
            self.vehicles = data
        elif isinstance(data, dict):
            self.vehicles = data.get("vehicles", data.get("data", []))
        else:
            self.vehicles = []

        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get vehicle status.

        Endpoint: GET /vehicles/{vin}/status
        """
        data = await self._get(f"/vehicles/{vin}/status")
        return data

    async def get_vehicle_position(self, vin: str) -> dict:
        """Get vehicle position/location.

        Endpoint: GET /vehicles/{vin}/parkingposition
        """
        try:
            data = await self._get(f"/vehicles/{vin}/parkingposition")
            return data
        except VehicleApiError:
            return {}

    async def request_vehicle_data_sync(self, vin: str) -> dict:
        """Request fresh data from the vehicle (wakes the car).

        Endpoint: POST /vehicles/{vin}/requests/status
        """
        data = await self._post(f"/vehicles/{vin}/requests/status")
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Send remote door lock command.

        Endpoint: POST /vehicles/{vin}/requests/lock
        """
        data = await self._post(f"/vehicles/{vin}/requests/lock")
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    async def unlock(self, vin: str) -> dict:
        """Send remote door unlock command.

        Endpoint: POST /vehicles/{vin}/requests/unlock
        """
        data = await self._post(f"/vehicles/{vin}/requests/unlock")
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self, vin: str, temp: int = 72, defrost: bool = False
    ) -> dict:
        """Start remote climatisation.

        Endpoint: POST /vehicles/{vin}/requests/climatisation
        """
        # Convert Fahrenheit to Celsius (VW API uses deci-Celsius)
        temp_celsius = round((temp - 32) * 5 / 9, 1)
        temp_deci = round(temp_celsius * 10)  # e.g., 21.5C -> 215

        body: dict[str, Any] = {
            "action": "start",
            "targetTemperature": temp_deci,
            "climatisationWithoutExternalPower": True,
        }
        if defrost:
            body["defrost"] = True

        data = await self._post(f"/vehicles/{vin}/requests/climatisation", body)
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop remote climatisation.

        Endpoint: POST /vehicles/{vin}/requests/climatisation
        """
        body = {"action": "stop"}
        data = await self._post(f"/vehicles/{vin}/requests/climatisation", body)
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start remote charging.

        Endpoint: POST /vehicles/{vin}/requests/charging
        """
        body = {"action": "start"}
        data = await self._post(f"/vehicles/{vin}/requests/charging", body)
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop remote charging.

        Endpoint: POST /vehicles/{vin}/requests/charging
        """
        body = {"action": "stop"}
        data = await self._post(f"/vehicles/{vin}/requests/charging", body)
        self.last_request_id = data.get("requestId") or data.get("id")
        return data

    async def set_charge_limits(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        """Set charge limits.

        Endpoint: PUT /vehicles/{vin}/charging/settings
        """
        body = {
            "targetSOC_pct": ac_limit,
        }
        data = await self._put(f"/vehicles/{vin}/charging/settings", body)
        return data

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, vin: str) -> bool:
        """Check if the last remote action has completed.

        Returns True if completed, False if still pending.
        """
        if not self.last_request_id:
            return True

        try:
            data = await self._get(
                f"/vehicles/{vin}/requests/{self.last_request_id}/status"
            )
            status = data.get("status", "").upper()
            return status in ("COMPLETED", "SUCCEEDED", "SUCCESSFUL", "FINISHED")
        except VehicleApiError:
            return False
