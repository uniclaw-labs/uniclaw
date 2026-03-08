"""Standalone Mercedes-Benz API client.

Reimplemented from the HA core mercedes_me integration. Communicates with the
Mercedes me connect API to monitor and control Mercedes-Benz vehicles.
Uses OAuth2 authorization_code grant flow.
"""

import json
import ssl
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp
import certifi

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

MB_AUTH_URL = "https://id.mercedes-benz.com/as/authorization.oauth2"
MB_TOKEN_URL = "https://id.mercedes-benz.com/as/token.oauth2"
MB_API_URL = "https://api.mercedes-benz.com"
MB_VEHICLE_API = f"{MB_API_URL}/vehicledata/v2"
MB_COMMAND_API = f"{MB_API_URL}/vehiclecommands/v1"

# Mercedes developer portal client credentials
# These would normally come from config, but we use well-known defaults
MB_CLIENT_ID = ""  # Must be provided at init
MB_CLIENT_SECRET = ""  # Must be provided at init
MB_REDIRECT_URI = "https://localhost/callback"
MB_SCOPE = "mb:vehicle:mbdata:evstatus mb:vehicle:mbdata:fuelstatus mb:vehicle:mbdata:vehiclestatus mb:vehicle:mbdata:vehiclelock mb:vehicle:mbdata:payasyoudrive"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class MercedesClient:
    """Async client for the Mercedes me connect API."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        access_token: str = "",
        refresh_token: str = "",
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self._access_token: str | None = access_token or None
        self._refresh_token: str | None = refresh_token or None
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
        }

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == 429:
            raise RateError("Mercedes API rate limit exceeded")

        if resp.status == 401:
            raise AuthError("Mercedes API authentication failed (401)")

        if resp.status == 403:
            raise AuthError("Mercedes API access forbidden (403)")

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
                    f"Mercedes API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        if resp.status >= 400:
            error_msg = data.get("reason", data.get("error_description", str(data)))
            raise VehicleApiError(
                f"Mercedes API error (HTTP {resp.status}): {error_msg}"
            )

        return data

    # ── OAuth2 Authentication ───────────────────────────────────────

    def get_authorization_url(self, state: str = "") -> str:
        """Generate the OAuth2 authorization URL for user consent."""
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": MB_REDIRECT_URI,
            "scope": MB_SCOPE,
        }
        if state:
            params["state"] = state
        return f"{MB_AUTH_URL}?{urlencode(params)}"

    async def exchange_auth_code(self, code: str) -> bool:
        """Exchange an authorization code for access and refresh tokens."""
        session = await self._ensure_session()

        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": MB_REDIRECT_URI,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Mercedes token exchange)", MB_TOKEN_URL)
        try:
            async with session.post(
                MB_TOKEN_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Mercedes token exchange failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Mercedes token exchange connection error: {e}") from e

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("Mercedes token exchange did not return an access token")

        logger.info("Mercedes authentication successful")
        return True

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token."""
        if not self._refresh_token:
            logger.info("No Mercedes refresh token available")
            return False

        session = await self._ensure_session()

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Mercedes token refresh)", MB_TOKEN_URL)
        try:
            async with session.post(
                MB_TOKEN_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("Mercedes token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("Mercedes token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        logger.info("Mercedes token refreshed successfully")
        return True

    @property
    def is_token_valid(self) -> bool:
        return self._access_token is not None and time.time() < self._token_expiry

    async def _ensure_auth(self) -> None:
        """Ensure we have a valid token, refreshing if needed."""
        if not self.is_token_valid:
            if not await self.refresh_auth():
                raise AuthError(
                    "Mercedes session expired and refresh failed. "
                    "Re-authorization required."
                )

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
        data = await self._get(f"{MB_API_URL}/vehicleapi/v2/vehicles")
        vehicle_list = data.get("vehicles", data.get("data", []))
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_electric_vehicle_status(self, vin: str) -> dict:
        """Get EV-specific status (battery, charging, range)."""
        return await self._get(
            f"{MB_VEHICLE_API}/{vin}/containers/electricvehicle"
        )

    async def get_fuel_status(self, vin: str) -> dict:
        """Get fuel status (range, fuel level)."""
        return await self._get(
            f"{MB_VEHICLE_API}/{vin}/containers/fuelstatus"
        )

    async def get_vehicle_lock_status(self, vin: str) -> dict:
        """Get vehicle lock and door status."""
        return await self._get(
            f"{MB_VEHICLE_API}/{vin}/containers/vehiclelock"
        )

    async def get_vehicle_location(self, vin: str) -> dict:
        """Get vehicle location."""
        return await self._get(
            f"{MB_VEHICLE_API}/{vin}/containers/vehiclelocation"
        )

    async def get_pay_as_you_drive(self, vin: str) -> dict:
        """Get pay-as-you-drive (odometer) data."""
        return await self._get(
            f"{MB_VEHICLE_API}/{vin}/containers/payasyoudrive"
        )

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get combined vehicle status from multiple containers."""
        result: dict[str, Any] = {}

        # Fetch all containers in parallel-like fashion
        for getter_name, getter in [
            ("ev", self.get_electric_vehicle_status),
            ("fuel", self.get_fuel_status),
            ("lock", self.get_vehicle_lock_status),
            ("location", self.get_vehicle_location),
            ("odometer", self.get_pay_as_you_drive),
        ]:
            try:
                data = await getter(vin)
                result[getter_name] = data
            except VehicleApiError as e:
                logger.debug("Mercedes %s container unavailable for %s: %s", getter_name, vin, e)
                result[getter_name] = {}

        return result

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle doors."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/doors/lock",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes lock command sent for %s", vin)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle doors."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/doors/unlock",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes unlock command sent for %s", vin)
        return data

    # ── Climate ─────────────────────────────────────────────────────

    async def start_precondition(self, vin: str) -> dict:
        """Start climate pre-conditioning."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/precond/start",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes precondition start sent for %s", vin)
        return data

    async def stop_precondition(self, vin: str) -> dict:
        """Stop climate pre-conditioning."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/precond/stop",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes precondition stop sent for %s", vin)
        return data

    async def configure_precondition(
        self, vin: str, temp_celsius: float = 22.0
    ) -> dict:
        """Configure pre-conditioning temperature."""
        body = {
            "precondTemperature": {
                "value": temp_celsius,
                "unit": "CELSIUS",
            }
        }
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/precond/configure",
            body=body,
        )
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start charging."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/charge/start",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes charge start sent for %s", vin)
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop charging."""
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/charge/stop",
        )
        self.last_command_id = data.get("id", data.get("commandId"))
        logger.info("Mercedes charge stop sent for %s", vin)
        return data

    async def set_charge_limit(self, vin: str, limit_percent: int) -> dict:
        """Set the charge limit percentage."""
        body = {"maxSoc": limit_percent}
        data = await self._post(
            f"{MB_COMMAND_API}/vehicles/{vin}/charge/configure",
            body=body,
        )
        logger.info("Mercedes charge limit set to %d%% for %s", limit_percent, vin)
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command completed. Returns True if done."""
        if not self.last_command_id:
            return True
        try:
            data = await self._get(
                f"{MB_COMMAND_API}/vehicles/{vin}/commands/{self.last_command_id}"
            )
            status = data.get("state", data.get("status", "")).upper()
            return status in ("COMPLETED", "FINISHED", "FAILED")
        except VehicleApiError:
            return True
