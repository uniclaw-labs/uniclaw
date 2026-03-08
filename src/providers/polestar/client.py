"""Standalone Polestar API client.

Reimplemented from the HA core polestar integration. Communicates with the
Polestar API using Volvo-family OAuth2 authentication and GraphQL queries
for vehicle data and commands.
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

# Polestar uses Volvo-family auth infrastructure
POLESTAR_AUTH_URL = "https://polestarid.eu.polestar.com/as/token.oauth2"
POLESTAR_API_URL = "https://pc-api.polestar.com/eu-north-1/my-star"
POLESTAR_REDIRECT_URI = "https://www.polestar.com/sign-in-callback"
POLESTAR_CLIENT_ID = "polmystar"

# GraphQL endpoint for vehicle data
GRAPHQL_URL = f"{POLESTAR_API_URL}/mystar-v2"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


# ── GraphQL Queries ─────────────────────────────────────────────────

GET_VEHICLES_QUERY = """
query getCars {
  getConsumerCarsV2 {
    vin
    internalVehicleIdentifier
    salesType
    modelYear
    content {
      model {
        name
        code
      }
      images {
        studio {
          url
        }
      }
    }
    software {
      version
      versionTimestamp
    }
    registrationNo
    deliveryDate
    currentPlannedDeliveryDate
  }
}
"""

GET_BATTERY_QUERY = """
query GetBatteryData($vin: String!) {
  getBatteryData(vin: $vin) {
    batteryChargeLevelPercentage
    chargerConnectionStatus
    chargingStatus
    estimatedChargingTimeToFullMinutes
    estimatedDistanceToEmptyKm
    estimatedDistanceToEmptyMiles
    eventUpdatedTimestamp {
      iso
      unix
    }
  }
}
"""

GET_ODOMETER_QUERY = """
query GetOdometerData($vin: String!) {
  getOdometerData(vin: $vin) {
    averageSpeedKmPerHour
    eventUpdatedTimestamp {
      iso
      unix
    }
    odometerMeters
    tripMeterAutomaticKm
    tripMeterManualKm
  }
}
"""


class PolestarClient:
    """Async client for the Polestar API (GraphQL-based)."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password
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
        }

    async def _handle_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Handle API response, raising appropriate errors."""
        if resp.status == 429:
            raise RateError("Polestar API rate limit exceeded")

        if resp.status == 401:
            raise AuthError("Polestar API authentication failed (401)")

        if resp.status == 403:
            raise AuthError("Polestar API access forbidden (403)")

        text = await resp.text()

        if resp.status == 200 and not text:
            return {}

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            if resp.status >= 400:
                raise VehicleApiError(
                    f"Polestar API error (HTTP {resp.status}): {text[:500]}"
                )
            return {}

        # GraphQL errors
        if "errors" in data and data["errors"]:
            errors = data["errors"]
            error_msg = errors[0].get("message", str(errors)) if errors else "Unknown GraphQL error"
            extensions = errors[0].get("extensions", {}) if errors else {}
            error_code = extensions.get("code", "")

            if error_code in ("UNAUTHENTICATED", "FORBIDDEN"):
                raise AuthError(f"Polestar GraphQL auth error: {error_msg}")
            raise VehicleApiError(f"Polestar GraphQL error: {error_msg}")

        if resp.status >= 400:
            error_msg = data.get("error", data.get("message", str(data)))
            raise VehicleApiError(
                f"Polestar API error (HTTP {resp.status}): {error_msg}"
            )

        return data

    # ── Authentication ──────────────────────────────────────────────

    async def authenticate(self) -> bool:
        """Authenticate with Polestar ID using username/password.

        Polestar uses a Volvo-family OAuth2 flow. The auth process:
        1. POST to token endpoint with username/password (ROPC grant)
        2. Receive access_token + refresh_token
        """
        session = await self._ensure_session()

        # Step 1: Get initial auth code via login
        login_url = "https://polestarid.eu.polestar.com/as/authorization.oauth2"
        login_params = {
            "response_type": "code",
            "client_id": POLESTAR_CLIENT_ID,
            "redirect_uri": POLESTAR_REDIRECT_URI,
        }

        # Step 2: Submit credentials
        auth_payload = {
            "pf.username": self.username,
            "pf.pass": self.password,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Polestar login)", login_url)
        try:
            # Use allow_redirects=False to capture the auth code from redirect
            async with session.post(
                login_url,
                params=login_params,
                data=auth_payload,
                headers=headers,
                ssl=self._ssl,
                allow_redirects=False,
            ) as resp:
                if resp.status in (301, 302, 303):
                    redirect_url = resp.headers.get("Location", "")
                    if "code=" in redirect_url:
                        code = redirect_url.split("code=")[1].split("&")[0]
                        return await self._exchange_code(code)
                    raise AuthError(f"Polestar login redirect without code: {redirect_url[:200]}")

                if resp.status == 200:
                    # May need to handle a form response
                    text = await resp.text()
                    if "code=" in text:
                        code = text.split("code=")[1].split("&")[0].split('"')[0]
                        return await self._exchange_code(code)

                # Try ROPC flow as fallback
                return await self._ropc_authenticate()

        except aiohttp.ClientError as e:
            raise AuthError(f"Polestar login connection error: {e}") from e

    async def _ropc_authenticate(self) -> bool:
        """Fallback: authenticate with ROPC grant type."""
        session = await self._ensure_session()

        payload = {
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
            "client_id": POLESTAR_CLIENT_ID,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Polestar ROPC auth)", POLESTAR_AUTH_URL)
        try:
            async with session.post(
                POLESTAR_AUTH_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Polestar ROPC auth failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Polestar ROPC connection error: {e}") from e

        return self._store_tokens(token_data)

    async def _exchange_code(self, code: str) -> bool:
        """Exchange authorization code for tokens."""
        session = await self._ensure_session()

        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": POLESTAR_CLIENT_ID,
            "redirect_uri": POLESTAR_REDIRECT_URI,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Polestar code exchange)", POLESTAR_AUTH_URL)
        try:
            async with session.post(
                POLESTAR_AUTH_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise AuthError(
                        f"Polestar code exchange failed (HTTP {resp.status}): {text[:500]}"
                    )
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            raise AuthError(f"Polestar code exchange connection error: {e}") from e

        return self._store_tokens(token_data)

    def _store_tokens(self, token_data: dict) -> bool:
        """Store tokens from an OAuth2 response."""
        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            raise AuthError("Polestar did not return an access token")

        logger.info("Polestar authentication successful")
        return True

    async def refresh_auth(self) -> bool:
        """Refresh the authentication token."""
        if not self._refresh_token:
            logger.info("No Polestar refresh token available")
            return False

        session = await self._ensure_session()

        payload = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": POLESTAR_CLIENT_ID,
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
        }

        logger.debug("POST %s (Polestar token refresh)", POLESTAR_AUTH_URL)
        try:
            async with session.post(
                POLESTAR_AUTH_URL,
                data=payload,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                if resp.status != 200:
                    logger.warning("Polestar token refresh failed (HTTP %d)", resp.status)
                    return False
                token_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.warning("Polestar token refresh connection error: %s", e)
            return False

        self._access_token = token_data.get("access_token")
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = token_data.get("expires_in", 3600)
        self._token_expiry = time.time() + int(expires_in) - 60

        if not self._access_token:
            return False

        logger.info("Polestar token refreshed successfully")
        return True

    @property
    def is_token_valid(self) -> bool:
        return self._access_token is not None and time.time() < self._token_expiry

    async def _ensure_auth(self) -> None:
        """Ensure we have a valid token, refreshing if needed."""
        if not self.is_token_valid:
            if not await self.refresh_auth():
                await self.authenticate()

    # ── GraphQL Requests ────────────────────────────────────────────

    async def _graphql(
        self, query: str, variables: dict | None = None
    ) -> dict:
        """Execute a GraphQL query."""
        await self._ensure_auth()
        session = await self._ensure_session()

        body: dict[str, Any] = {"query": query}
        if variables:
            body["variables"] = variables

        logger.debug("POST %s (GraphQL)", GRAPHQL_URL)
        async with session.post(
            GRAPHQL_URL,
            json=body,
            headers=self._auth_headers(),
            ssl=self._ssl,
        ) as resp:
            data = await self._handle_response(resp)

        return data.get("data", data)

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Fetch list of vehicles on the account."""
        data = await self._graphql(GET_VEHICLES_QUERY)
        vehicle_list = data.get("getConsumerCarsV2", [])
        if isinstance(vehicle_list, dict):
            vehicle_list = [vehicle_list]
        self.vehicles = vehicle_list
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_battery_data(self, vin: str) -> dict:
        """Get battery and charging data."""
        data = await self._graphql(
            GET_BATTERY_QUERY, variables={"vin": vin}
        )
        return data.get("getBatteryData", {})

    async def get_odometer_data(self, vin: str) -> dict:
        """Get odometer data."""
        data = await self._graphql(
            GET_ODOMETER_QUERY, variables={"vin": vin}
        )
        return data.get("getOdometerData", {})

    async def get_vehicle_status(self, vin: str) -> dict:
        """Get combined vehicle status."""
        battery = {}
        odometer = {}

        try:
            battery = await self.get_battery_data(vin)
        except VehicleApiError as e:
            logger.debug("Polestar battery data unavailable for %s: %s", vin, e)

        try:
            odometer = await self.get_odometer_data(vin)
        except VehicleApiError as e:
            logger.debug("Polestar odometer data unavailable for %s: %s", vin, e)

        return {"battery": battery, "odometer": odometer}

    # ── Commands (via REST API) ─────────────────────────────────────

    async def _post_command(self, url: str, body: dict | None = None) -> dict:
        """Send a command via REST API."""
        await self._ensure_auth()
        session = await self._ensure_session()
        logger.debug("POST %s (command)", url)
        async with session.post(
            url, json=body or {}, headers=self._auth_headers(), ssl=self._ssl
        ) as resp:
            return await self._handle_response(resp)

    async def lock(self, vin: str) -> dict:
        """Lock the vehicle."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/lock",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar lock command sent for %s", vin)
        return data

    async def unlock(self, vin: str) -> dict:
        """Unlock the vehicle."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/unlock",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar unlock command sent for %s", vin)
        return data

    async def start_climatization(self, vin: str) -> dict:
        """Start climatization."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/climatization/start",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar climatization start sent for %s", vin)
        return data

    async def stop_climatization(self, vin: str) -> dict:
        """Stop climatization."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/climatization/stop",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar climatization stop sent for %s", vin)
        return data

    async def start_charging(self, vin: str) -> dict:
        """Start charging."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/charging/start",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar charge start sent for %s", vin)
        return data

    async def stop_charging(self, vin: str) -> dict:
        """Stop charging."""
        data = await self._post_command(
            f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/charging/stop",
        )
        self.last_command_id = data.get("commandId", data.get("id"))
        logger.info("Polestar charge stop sent for %s", vin)
        return data

    # ── Command Status ──────────────────────────────────────────────

    async def check_command_status(self, vin: str) -> bool:
        """Check if the last command completed. Returns True if done."""
        if not self.last_command_id:
            return True
        try:
            await self._ensure_auth()
            session = await self._ensure_session()
            url = f"{POLESTAR_API_URL}/v1/vehicles/{vin}/commands/{self.last_command_id}"
            async with session.get(
                url, headers=self._auth_headers(), ssl=self._ssl
            ) as resp:
                data = await self._handle_response(resp)
            status = data.get("status", "").upper()
            return status in ("COMPLETED", "DELIVERED", "FAILED")
        except VehicleApiError:
            return True
