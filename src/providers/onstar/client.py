"""Standalone OnStar (GM) API client.

Reimplemented from the ha-onstar Home Assistant integration
(https://github.com/WrathOfChris/ha-onstar). Communicates with the
GM/OnStar RemoteLink API to control Chevrolet, GMC, Buick, and Cadillac vehicles.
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

GM_AUTH_URL = "https://custlogin.gm.com/gmb2cprod.onmicrosoft.com/B2C_1A_SeamlessMigration_SignUpOrSignIn/oauth2/v2.0/token"
GM_API_URL = "https://na-mobile-api.gm.com/api/v1"
GM_CLIENT_ID = "3ff7e542-177b-4a88-8b27-c5d3eaa9e62c"
GM_SCOPE = "openid msso profile offline_access https://gmb2cprod.onmicrosoft.com/3ff7e542-177b-4a88-8b27-c5d3eaa9e62c/user_vehicle_data"
GM_USER_AGENT = "myChevrolet/2023.3 (iPhone; iOS 16.5; Scale/3.00)"

# Command status polling
COMMAND_POLL_INTERVAL = 5
COMMAND_POLL_MAX_ATTEMPTS = 12


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


class OnStarClient:
    """Async client for the GM OnStar RemoteLink API."""

    def __init__(
        self,
        username: str,
        password: str,
        pin: str = "",
    ):
        self.username = username
        self.password = password
        self.pin = pin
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
            "User-Agent": GM_USER_AGENT,
            "Accept-Language": "en-US",
        }

    def _command_headers(self) -> dict[str, str]:
        """Headers for command requests (includes PIN)."""
        headers = self._auth_headers()
        if self.pin:
            headers["onstarpin"] = self.pin
        return headers

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == 429:
            raise RateError("GM API rate limit exceeded")

        if resp.status in (401, 403):
            raise AuthError(f"GM API authentication error (HTTP {resp.status})")

        text = await resp.text()

        if resp.status == 200 and not text:
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            if resp.status >= 400:
                raise VehicleApiError(
                    f"GM API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        if resp.status >= 400:
            error_msg = data.get("error", {}).get("message", str(data))
            raise VehicleApiError(f"GM API error (HTTP {resp.status}): {error_msg}")

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with GM/OnStar using OAuth2 ROPC flow."""
        session = await self._ensure_session()

        payload = {
            "client_id": GM_CLIENT_ID,
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
            "scope": GM_SCOPE,
            "nonce": str(uuid.uuid4()),
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": GM_USER_AGENT,
        }

        logger.debug("POST %s (GM OAuth login)", GM_AUTH_URL)
        try:
            async with session.post(
                GM_AUTH_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"GM OAuth login failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"GM OAuth connection error: {e}") from e

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("GM OAuth did not return an access token")

        logger.info("GM/OnStar authentication successful")
        return True

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token."""
        if not self._refresh_token:
            logger.info("No GM refresh token available")
            return False

        session = await self._ensure_session()

        payload = {
            "client_id": GM_CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "scope": GM_SCOPE,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": GM_USER_AGENT,
        }

        logger.debug("POST %s (GM token refresh)", GM_AUTH_URL)
        try:
            async with session.post(
                GM_AUTH_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("GM token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("GM token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        logger.info("GM token refreshed successfully")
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
        url = f"{GM_API_URL}/{endpoint}"
        logger.debug("GET %s", url)
        async with session.get(
            url, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def _post(
        self, endpoint: str, body: dict | None = None, use_pin: bool = False
    ) -> dict:
        await self._ensure_auth()
        session = await self._ensure_session()
        url = f"{GM_API_URL}/{endpoint}"
        headers = self._command_headers() if use_pin else self._auth_headers()
        logger.debug("POST %s", url)
        async with session.post(
            url, json=body or {}, headers=headers, ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Fetch list of vehicles on the account."""
        data = await self._get("account/vehicles")
        vehicle_list = data.get("vehicles", [])
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status (Diagnostics) ────────────────────────────────

    async def get_diagnostics(self, vin: str) -> dict:
        """Get vehicle diagnostics data."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={
                "diagnosticsRequest": {
                    "diagnosticItem": [
                        "ODOMETER",
                        "TIRE PRESSURE",
                        "AMBIENT AIR TEMPERATURE",
                        "LAST TRIP DISTANCE",
                        "EV BATTERY LEVEL",
                        "EV PLUG STATE",
                        "EV CHARGE STATE",
                        "EV ESTIMATED CHARGE END",
                        "FUEL TANK INFO",
                        "LIFETIME FUEL ECON",
                        "HOTSPOT CONFIG",
                        "LOCATION",
                        "ENGINE COOLANT TEMP",
                        "OIL LIFE",
                    ],
                }
            },
        )
        return data

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get vehicle status (combines diagnostics + other data)."""
        data = await self._get(f"account/vehicles/{vin}/status")
        return data

    async def request_diagnostics(self, vin: str) -> dict:
        """Request fresh diagnostic data from the vehicle."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={
                "diagnosticsRequest": {
                    "diagnosticItem": [
                        "ODOMETER",
                        "EV BATTERY LEVEL",
                        "EV PLUG STATE",
                        "EV CHARGE STATE",
                        "FUEL TANK INFO",
                        "TIRE PRESSURE",
                        "LOCATION",
                    ],
                }
            },
        )
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle doors (requires PIN)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"lockDoorRequest": {"delay": 0}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar lock command sent for %s", vin)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle doors (requires PIN)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"unlockDoorRequest": {"delay": 0}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar unlock command sent for %s", vin)
        return data

    # ── Engine / Climate ────────────────────────────────────────────

    async def start_vehicle(self, vin: str) -> dict:
        """Remote start the vehicle (requires PIN)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"startRequest": {"delay": 0}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar start command sent for %s", vin)
        return data

    async def cancel_start(self, vin: str) -> dict:
        """Cancel remote start / stop engine (requires PIN)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"cancelStartRequest": {"delay": 0}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar cancel start command sent for %s", vin)
        return data

    async def start_climate(
        self,
        vin: str,
        temp_f: int = 72,
        defrost: bool = False,
        heated_steering: bool = False,
        heated_rear_window: bool = False,
    ) -> dict:
        """Start climate pre-conditioning via remote start."""
        # OnStar uses remote start with precondition settings
        body: dict[str, Any] = {
            "startRequest": {
                "delay": 0,
                "preconditioningRequest": {
                    "cabinTemp": temp_f,
                    "defrost": defrost,
                    "heatedSteeringWheel": heated_steering,
                    "heatedRearWindow": heated_rear_window,
                },
            },
        }
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body=body,
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar climate start sent for %s (temp=%dF)", vin, temp_f)
        return data

    async def stop_climate(self, vin: str) -> dict:
        """Stop climate by cancelling remote start."""
        return await self.cancel_start(vin)

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vin: str) -> dict:
        """Start charging (EV)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"chargeOverrideRequest": {"mode": "CHARGE_NOW"}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar charge start command sent for %s", vin)
        return data

    async def stop_charge(self, vin: str) -> dict:
        """Stop charging (EV)."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"chargeOverrideRequest": {"mode": "CANCEL_OVERRIDE"}},
            use_pin=True,
        )
        self.last_command_id = data.get("commandResponse", {}).get("requestId")
        logger.info("OnStar charge stop command sent for %s", vin)
        return data

    async def set_charge_mode(
        self, vin: str, charge_mode: str = "IMMEDIATE"
    ) -> dict:
        """Set the charge mode."""
        data = await self._post(
            f"account/vehicles/{vin}/requests",
            body={"chargingProfileRequest": {"chargeMode": charge_mode}},
            use_pin=True,
        )
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command has completed. Returns True if done."""
        if not self.last_command_id:
            return True
        try:
            data = await self._get(
                f"account/vehicles/{vin}/requests/{self.last_command_id}"
            )
            status = (
                data.get("commandResponse", {})
                .get("status", "")
                .upper()
            )
            return status in ("SUCCESS", "FAILURE", "COMPLETED")
        except VehicleApiError:
            return True
