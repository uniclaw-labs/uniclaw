"""Standalone SEAT Connect API client.

Custom aiohttp-based async client for the SEAT Connect API, part of the
VW Group connected-car platform. Uses the MAL-3A (Mobile Application Layer)
endpoints shared across VW, Skoda, SEAT, and CUPRA brands.

Reference: https://github.com/farfar/homeassistant-custom-components-seat
"""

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

# VW Group MAL-3A base URL for SEAT
API_BASE = "https://mal-3a.prd.eu.dp.vwg-connect.com/api"
TOKEN_URL = "https://tokenrefreshservice.apps.emea.vwapps.io/exchangeAuthCode"
REFRESH_URL = "https://tokenrefreshservice.apps.emea.vwapps.io/refreshTokens"

# SEAT Connect OAuth2 / client identity
CLIENT_ID = "50f215ac-4f68-4c63-94bc-d56b5e0a0e45@apps_vw-dilab_com"
BRAND = "seat"
COUNTRY = "ES"
X_APP_NAME = "SEATConnect"
X_APP_VERSION = "1.6.0"
USER_AGENT = "okhttp/3.12.12"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class SeatClient:
    """Async client for the SEAT Connect (VW Group) API."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()

        # Auth tokens
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._id_token: str | None = None
        self._token_expiry: float = 0.0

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
            "x-app-name": X_APP_NAME,
            "x-app-version": X_APP_VERSION,
        }
        if auth and self._access_token:
            headers["authorization"] = f"Bearer {self._access_token}"
        return headers

    # ── HTTP Helpers ────────────────────────────────────────────────

    async def _request(
        self,
        method: str,
        url: str,
        headers: dict | None = None,
        json_body: dict | None = None,
        data: str | None = None,
        auth: bool = True,
    ) -> dict:
        session = await self._ensure_session()
        hdrs = self._headers(auth=auth)
        if headers:
            hdrs.update(headers)
        logger.debug("%s %s", method, url)

        kwargs: dict[str, Any] = {"headers": hdrs, "ssl": self._ssl}
        if json_body is not None:
            kwargs["json"] = json_body
        if data is not None:
            kwargs["data"] = data
            hdrs["content-type"] = "application/x-www-form-urlencoded"

        async with session.request(method, url, **kwargs) as resp:
            return await self._handle_response(resp)

    async def _get(self, url: str, **kwargs) -> dict:
        return await self._request("GET", url, **kwargs)

    async def _post(self, url: str, **kwargs) -> dict:
        return await self._request("POST", url, **kwargs)

    async def _put(self, url: str, **kwargs) -> dict:
        return await self._request("PUT", url, **kwargs)

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        text = await resp.text()

        if resp.status == 401:
            raise AuthError(f"SEAT API authentication failed (HTTP 401)")
        if resp.status == 429:
            raise RateError("SEAT API rate limit exceeded (HTTP 429)")
        if resp.status == 204:
            return {}

        if resp.status >= 400:
            logger.error("SEAT API error %d: %s", resp.status, text[:500])
            raise VehicleApiError(
                f"SEAT API error (HTTP {resp.status}): {text[:200]}"
            )

        if not text or not text.strip():
            return {}

        try:
            return json.loads(text)
        except (json.JSONDecodeError, ValueError):
            logger.error("Non-JSON response: %s", text[:500])
            raise VehicleApiError(f"Non-JSON response (HTTP {resp.status})")

    # ── Authentication (OAuth2 / VW Group Identity Kit) ─────────────

    async def authenticate(self) -> bool:
        """Perform OAuth2 login against the VW Group identity platform.

        The VW Group flow is:
        1. POST to identity login with username/password to get an auth code
        2. Exchange the auth code for access + refresh tokens via the token
           refresh service

        Returns True if authentication succeeds.
        """
        try:
            auth_code = await self._get_auth_code()
            await self._exchange_auth_code(auth_code)
            logger.info("SEAT authentication successful")
            return True
        except AuthError:
            raise
        except Exception as e:
            raise AuthError(f"SEAT authentication failed: {e}") from e

    async def _get_auth_code(self) -> str:
        """Login with username/password via VW Group identity to obtain an auth code."""
        session = await self._ensure_session()

        # Step 1: Initiate the OAuth2 authorization flow
        auth_url = "https://identity.vwgroup.io/oidc/v1/authorize"
        params = {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": "seatconnect://identity-kit/login",
            "scope": "openid profile address email phone birthdate nationalityAndResidenceCountry",
            "nonce": str(uuid.uuid4()),
            "state": str(uuid.uuid4()),
        }
        auth_url_full = f"{auth_url}?{urlencode(params)}"

        # Step 2: Follow redirects to get login page, then POST credentials
        login_url = "https://identity.vwgroup.io/signin-service/v1/signin"
        login_data = {
            "email": self.username,
            "password": self.password,
            "relayState": "",
            "hmac": "",
            "_csrf": "",
        }

        headers = {
            "content-type": "application/x-www-form-urlencoded",
            "user-agent": USER_AGENT,
            "accept": "text/html,application/xhtml+xml",
        }

        # Perform the login request; the server responds with a redirect
        # that contains the auth code in the Location header
        async with session.post(
            login_url,
            data=urlencode(login_data),
            headers=headers,
            ssl=self._ssl,
            allow_redirects=False,
            params={"client_id": CLIENT_ID},
        ) as resp:
            if resp.status in (301, 302, 303):
                location = resp.headers.get("Location", "")
                if "code=" in location:
                    # Extract code from redirect URL
                    for part in location.split("?")[1].split("&"):
                        if part.startswith("code="):
                            return part.split("=", 1)[1]

            # If we reach here, try to parse the response for error info
            text = await resp.text()
            if resp.status == 200 and "code=" in text:
                # Sometimes the code is in the response body
                for line in text.split("\n"):
                    if "code=" in line:
                        for part in line.split("code="):
                            if part:
                                code = part.split("&")[0].split('"')[0].split("'")[0]
                                if len(code) > 10:
                                    return code

        raise AuthError(
            "Failed to obtain auth code from VW Group identity service. "
            "Check credentials."
        )

    async def _exchange_auth_code(self, auth_code: str) -> None:
        """Exchange the auth code for access/refresh tokens."""
        body = {
            "auth_code": auth_code,
            "id_token": self._id_token or "",
            "brand": BRAND,
            "country": COUNTRY,
        }
        data = await self._post(TOKEN_URL, json_body=body, auth=False)
        self._extract_tokens(data)

    async def refresh_session(self) -> bool:
        """Refresh the access token using the refresh token.

        Returns True if successful.
        """
        if not self._refresh_token:
            logger.info("No refresh token available for SEAT session refresh")
            return False

        try:
            body = {
                "refresh_token": self._refresh_token,
                "brand": BRAND,
                "country": COUNTRY,
            }
            data = await self._post(REFRESH_URL, json_body=body, auth=False)
            self._extract_tokens(data)
            logger.info("SEAT session refreshed via refresh token")
            return True
        except Exception as e:
            logger.warning("SEAT session refresh failed: %s", e)
            return False

    def _extract_tokens(self, data: dict) -> None:
        """Extract access/refresh/id tokens from token exchange response."""
        self._access_token = data.get("access_token")
        if not self._access_token:
            raise AuthError("No access_token in SEAT token response")
        self._refresh_token = data.get("refresh_token", self._refresh_token)
        self._id_token = data.get("id_token", self._id_token)
        expires_in = data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

    async def _ensure_token(self) -> None:
        """Ensure the access token is valid; refresh if expired."""
        if self._access_token and time.time() < self._token_expiry:
            return
        if self._refresh_token:
            success = await self.refresh_session()
            if success:
                return
        raise AuthError("SEAT access token expired and refresh failed")

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account."""
        await self._ensure_token()
        url = f"{API_BASE}/usermanagement/users/v1/{BRAND}/{COUNTRY}/vehicles"
        data = await self._get(url)
        # VW Group API returns vehicles under various keys
        raw_vehicles = (
            data.get("userVehicles", {}).get("vehicle", [])
            if isinstance(data.get("userVehicles"), dict)
            else data.get("vehicles", data.get("data", []))
        )
        self.vehicles = raw_vehicles if isinstance(raw_vehicles, list) else []
        logger.info("SEAT: found %d vehicle(s)", len(self.vehicles))
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get the cached status for a vehicle (does not wake the car)."""
        await self._ensure_token()
        url = f"{API_BASE}/bs/vsr/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/status"
        return await self._get(url)

    async def get_vehicle_position(self, vin: str) -> dict:
        """Get the last known position of the vehicle."""
        await self._ensure_token()
        url = f"{API_BASE}/bs/cf/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/position"
        return await self._get(url)

    async def get_charger_status(self, vin: str) -> dict:
        """Get EV charger / battery status."""
        await self._ensure_token()
        url = f"{API_BASE}/bs/batterycharge/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/charger"
        return await self._get(url)

    async def get_climater_status(self, vin: str) -> dict:
        """Get climatisation status."""
        await self._ensure_token()
        url = f"{API_BASE}/bs/climatisation/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/climater"
        return await self._get(url)

    async def refresh_vehicle_data(self, vin: str) -> dict:
        """Request fresh data from the vehicle (wakes the car)."""
        await self._ensure_token()
        url = f"{API_BASE}/bs/vsr/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/requests"
        return await self._post(url, json_body={})

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/rlu/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/actions"
        body = {"rluAction": {"action": True}}
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("rluActionResponse", {}).get("requestId")
        return data

    async def unlock(self, vin: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/rlu/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/actions"
        body = {"rluAction": {"action": False}}
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("rluActionResponse", {}).get("requestId")
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self,
        vin: str,
        temp_f: int = 72,
        defrost: bool = False,
    ) -> dict:
        await self._ensure_token()
        # Convert Fahrenheit to deciCelsius (VW Group API unit)
        temp_c = (temp_f - 32) * 5 / 9
        temp_deci_c = round(temp_c * 10 + 2731)  # deciKelvin

        url = f"{API_BASE}/bs/climatisation/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/climater/actions"
        body = {
            "action": {
                "type": "startClimatisation",
                "settings": {
                    "targetTemperature": temp_deci_c,
                    "climatisationWithoutHVpower": defrost,
                    "heaterSource": "electric",
                },
            }
        }
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("action", {}).get("actionId")
        return data

    async def stop_climate(self, vin: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/climatisation/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/climater/actions"
        body = {"action": {"type": "stopClimatisation"}}
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("action", {}).get("actionId")
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/batterycharge/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/charger/actions"
        body = {"action": {"type": "start"}}
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("action", {}).get("actionId")
        return data

    async def stop_charge(self, vin: str) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/batterycharge/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/charger/actions"
        body = {"action": {"type": "stop"}}
        data = await self._post(url, json_body=body)
        self.last_action_id = data.get("action", {}).get("actionId")
        return data

    async def set_charge_limits(
        self, vin: str, ac_limit: int = 90, dc_limit: int = 90
    ) -> dict:
        await self._ensure_token()
        url = f"{API_BASE}/bs/batterycharge/v1/{BRAND}/{COUNTRY}/vehicles/{vin}/charger/actions"
        body = {
            "action": {
                "type": "setSettings",
                "settings": {
                    "maxChargeCurrent": "maximum",
                    "targetSOC_pct": ac_limit,
                },
            }
        }
        return await self._post(url, json_body=body)

    # ── Action Status ───────────────────────────────────────────────

    async def check_action_status(self, vin: str) -> bool:
        """Check if the last remote action has completed.

        Returns True if finished (or no pending action).
        """
        if not self.last_action_id:
            return True
        await self._ensure_token()
        url = (
            f"{API_BASE}/bs/rlu/v1/{BRAND}/{COUNTRY}/vehicles/{vin}"
            f"/requests/{self.last_action_id}/status"
        )
        try:
            data = await self._get(url)
            status = data.get("requestStatusResponse", {}).get("status")
            return status in ("successful", "finished", "completed", None)
        except VehicleApiError:
            # If we can't check, assume complete
            return True
