"""Standalone Rivian GraphQL API client.

Reimplemented from the home-assistant-rivian integration
(https://github.com/bretterer/home-assistant-rivian).  Communicates with
the Rivian cloud API via GraphQL to control Rivian vehicles (R1T, R1S).

Auth flow:
  1. POST credentials to https://auth.rivianservices.com/auth/api/v1/token/auth
  2. If OTP required, submit OTP to complete auth
  3. Use bearer token for GraphQL queries at https://rivian.com/api/gql/gateway/graphql
"""

import asyncio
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

# ── API Endpoints ──────────────────────────────────────────────────

AUTH_URL = "https://auth.rivianservices.com/auth/api/v1/token/auth"
OTP_URL = "https://auth.rivianservices.com/auth/api/v1/token/auth/otp"
GRAPHQL_URL = "https://rivian.com/api/gql/gateway/graphql"
CSRF_TOKEN_URL = "https://rivian.com/api/gql/gateway/graphql"

_MIN_REQUEST_INTERVAL = 2.0  # seconds


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return ctx


# ── GraphQL Queries ────────────────────────────────────────────────

GET_VEHICLES_QUERY = """
query GetVehicles {
    currentUser {
        vehicles {
            id
            vin
            name
            model
            modelYear
            connectedProducts {
                type
            }
        }
    }
}
"""

GET_VEHICLE_STATE_QUERY = """
query GetVehicleState($vehicleId: String!) {
    vehicleState(id: $vehicleId) {
        powerState { value updatedAt }
        driveMode { value updatedAt }
        gearStatus { value updatedAt }
        batteryLevel { value updatedAt }
        batteryLimit { value updatedAt }
        distanceToEmpty { value updatedAt }
        chargerState { value updatedAt }
        chargerStatus { value updatedAt }
        chargingTimeEstimationValidity { value updatedAt }
        chargingTimeEstimationMinutes { value updatedAt }
        cabinClimateInteriorTemperature { value updatedAt }
        cabinPreconditioningStatus { value updatedAt }
        cabinPreconditioningType { value updatedAt }
        defrostDefogStatus { value updatedAt }
        steeringWheelHeat { value updatedAt }
        seatFrontLeftHeat { value updatedAt }
        seatFrontRightHeat { value updatedAt }
        seatRearLeftHeat { value updatedAt }
        seatRearRightHeat { value updatedAt }
        otherTirePressureStatusFrontLeft { value updatedAt }
        otherTirePressureStatusFrontRight { value updatedAt }
        otherTirePressureStatusRearLeft { value updatedAt }
        otherTirePressureStatusRearRight { value updatedAt }
        gnssLocation { latitude longitude timeStamp }
        gnssSpeed { value updatedAt }
        odometer { value updatedAt }
        closureFrunkClosed { value updatedAt }
        closureSideBinLeftClosed { value updatedAt }
        closureSideBinRightClosed { value updatedAt }
        closureTailgateClosed { value updatedAt }
        closureTonneauClosed { value updatedAt }
        doorFrontLeftClosed { value updatedAt }
        doorFrontRightClosed { value updatedAt }
        doorRearLeftClosed { value updatedAt }
        doorRearRightClosed { value updatedAt }
        doorFrontLeftLocked { value updatedAt }
        doorFrontRightLocked { value updatedAt }
        doorRearLeftLocked { value updatedAt }
        doorRearRightLocked { value updatedAt }
        windowFrontLeftClosed { value updatedAt }
        windowFrontRightClosed { value updatedAt }
        windowRearLeftClosed { value updatedAt }
        windowRearRightClosed { value updatedAt }
        batteryHvThermalEventPropagation { value updatedAt }
        twelveVoltBatteryHealth { value updatedAt }
        vehicleMileage { value updatedAt }
        alarmSoundStatus { value updatedAt }
        timeToEndOfCharge { value updatedAt }
    }
}
"""

LOCK_MUTATION = """
mutation LockDoors($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "LOCK_ALL_CLOSURES"
        }
    ) {
        __typename
    }
}
"""

UNLOCK_MUTATION = """
mutation UnlockDoors($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "UNLOCK_ALL_CLOSURES"
        }
    ) {
        __typename
    }
}
"""

WAKE_MUTATION = """
mutation WakeVehicle($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "WAKE_VEHICLE"
        }
    ) {
        __typename
    }
}
"""

CLIMATE_ON_MUTATION = """
mutation StartClimate($vehicleId: String!, $temp: Float!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "CABIN_PRECONDITIONING_SET_TEMP"
            parameter: { targetTemp: $temp }
        }
    ) {
        __typename
    }
}
"""

CLIMATE_OFF_MUTATION = """
mutation StopClimate($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "CABIN_PRECONDITIONING_OFF"
        }
    ) {
        __typename
    }
}
"""

CHARGE_START_MUTATION = """
mutation StartCharge($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "CHARGING_START"
        }
    ) {
        __typename
    }
}
"""

CHARGE_STOP_MUTATION = """
mutation StopCharge($vehicleId: String!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "CHARGING_STOP"
        }
    ) {
        __typename
    }
}
"""

CHARGE_LIMIT_MUTATION = """
mutation SetChargeLimit($vehicleId: String!, $limit: Int!) {
    sendVehicleCommand(
        attrs: {
            vehicleId: $vehicleId
            command: "SET_CHARGE_LIMIT"
            parameter: { chargeLimit: $limit }
        }
    ) {
        __typename
    }
}
"""


class RivianClient:
    """Async client for the Rivian GraphQL API."""

    def __init__(
        self,
        username: str,
        password: str,
    ):
        self.username = username
        self.password = password

        # Auth state
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._token_expiry: float = 0.0
        self._csrf_token: str | None = None
        self._app_session_token: str | None = None
        self._user_session_token: str | None = None

        # OTP state
        self.otp_needed: bool = False
        self.otp_token: str | None = None  # Intermediate token during OTP flow
        self.otp_destination: str | None = None

        # Vehicle cache
        self.vehicles: list[dict] = []

        # Session
        self._session: aiohttp.ClientSession | None = None
        self._ssl = _build_ssl_context()
        self._last_request_time: float = 0.0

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

    def _gql_headers(self) -> dict[str, str]:
        """Build headers for GraphQL requests."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "RivianApp/1.0 (iOS; UniClaw)",
            "dc-cid": f"m-ios-{uuid.uuid4()}",
        }
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        if self._csrf_token:
            headers["csrf-token"] = self._csrf_token
        if self._app_session_token:
            headers["app-session-token"] = self._app_session_token
        if self._user_session_token:
            headers["user-session-token"] = self._user_session_token
        return headers

    async def _graphql(
        self,
        query: str,
        variables: dict | None = None,
        operation_name: str | None = None,
    ) -> dict:
        """Execute a GraphQL query/mutation against the Rivian API."""
        await self._throttle()
        session = await self._ensure_session()
        headers = self._gql_headers()

        body: dict[str, Any] = {"query": query}
        if variables:
            body["variables"] = variables
        if operation_name:
            body["operationName"] = operation_name

        logger.debug("GraphQL %s", operation_name or "query")
        try:
            async with session.post(
                GRAPHQL_URL,
                json=body,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                return await self._handle_gql_response(resp)
        except aiohttp.ClientError as e:
            raise VehicleApiError(f"Rivian network error: {e}") from e

    async def _handle_gql_response(self, resp: aiohttp.ClientResponse) -> dict:
        """Parse and validate GraphQL response."""
        text = await resp.text()

        if resp.status == 429:
            raise RateError("Rivian API rate limit exceeded")
        if resp.status == 401:
            self._access_token = None
            self._token_expiry = 0
            raise AuthError("Rivian authentication expired")
        if resp.status == 403:
            raise AuthError("Rivian access denied (HTTP 403)")
        if resp.status >= 400:
            raise VehicleApiError(
                f"Rivian API error (HTTP {resp.status}): {text[:500]}"
            )

        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            raise VehicleApiError(
                f"Non-JSON response from Rivian API: {text[:500]}"
            )

        # Extract CSRF and session tokens from response headers
        csrf = resp.headers.get("csrf-token")
        if csrf:
            self._csrf_token = csrf
        app_session = resp.headers.get("app-session-token")
        if app_session:
            self._app_session_token = app_session
        user_session = resp.headers.get("user-session-token")
        if user_session:
            self._user_session_token = user_session

        # Check for GraphQL errors
        errors = data.get("errors")
        if errors:
            error_msg = errors[0].get("message", str(errors))
            extensions = errors[0].get("extensions", {})
            error_code = extensions.get("code", "")

            if error_code in ("UNAUTHENTICATED", "UNAUTHORIZED"):
                raise AuthError(f"Rivian auth error: {error_msg}")
            raise VehicleApiError(f"Rivian GraphQL error: {error_msg}")

        return data.get("data", data)

    # ── Authentication ──────────────────────────────────────────────

    async def login(self) -> dict:
        """Authenticate with Rivian.

        POST to https://auth.rivianservices.com/auth/api/v1/token/auth
        with username and password.

        If OTP is required, sets otp_needed=True and returns immediately.
        Caller must then call verify_otp() with the code.
        """
        session = await self._ensure_session()

        auth_body = {
            "username": self.username,
            "password": self.password,
        }

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "RivianApp/1.0 (iOS; UniClaw)",
        }

        logger.debug("POST %s (Rivian auth)", AUTH_URL)
        try:
            async with session.post(
                AUTH_URL,
                json=auth_body,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()

                if resp.status >= 400 and resp.status != 401:
                    raise AuthError(
                        f"Rivian login failed (HTTP {resp.status}): {text[:300]}"
                    )

                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    raise AuthError(f"Non-JSON auth response: {text[:300]}")
        except aiohttp.ClientError as e:
            raise AuthError(f"Rivian auth network error: {e}") from e

        # Check if OTP is required
        if data.get("otpRequired") or data.get("otp_required") or resp.status == 401:
            self.otp_needed = True
            self.otp_token = data.get("otpToken") or data.get("otp_token") or data.get("sessionToken")
            self.otp_destination = data.get("otpDestination") or data.get("otp_destination", "phone/email")
            logger.info(
                "Rivian OTP required — destination: %s", self.otp_destination
            )
            return data

        # No OTP needed — extract tokens
        self._extract_tokens(data)
        self.otp_needed = False
        logger.info("Rivian login successful (no OTP needed)")
        return data

    async def verify_otp(self, otp_code: str) -> dict:
        """Submit OTP code to complete Rivian authentication.

        POST to the OTP endpoint with the OTP code and intermediate token.
        """
        session = await self._ensure_session()

        otp_body: dict[str, Any] = {
            "otpCode": otp_code,
            "username": self.username,
        }
        if self.otp_token:
            otp_body["otpToken"] = self.otp_token

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "RivianApp/1.0 (iOS; UniClaw)",
        }

        logger.debug("POST %s (Rivian OTP verify)", OTP_URL)
        try:
            async with session.post(
                OTP_URL,
                json=otp_body,
                headers=headers,
                ssl=self._ssl,
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise AuthError(
                        f"Rivian OTP verification failed (HTTP {resp.status}): {text[:300]}"
                    )

                try:
                    data = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    raise AuthError(f"Non-JSON OTP response: {text[:300]}")
        except aiohttp.ClientError as e:
            raise AuthError(f"Rivian OTP network error: {e}") from e

        self._extract_tokens(data)
        self.otp_needed = False
        self.otp_token = None
        logger.info("Rivian OTP verification successful")
        return data

    def _extract_tokens(self, data: dict) -> None:
        """Extract auth tokens from a login/OTP response."""
        self._access_token = (
            data.get("access_token")
            or data.get("accessToken")
        )
        self._refresh_token = (
            data.get("refresh_token")
            or data.get("refreshToken")
        )
        self._csrf_token = data.get("csrfToken") or data.get("csrf_token")
        self._user_session_token = (
            data.get("userSessionToken") or data.get("user_session_token")
        )
        self._app_session_token = (
            data.get("appSessionToken") or data.get("app_session_token")
        )

        expires_in = data.get("expires_in", data.get("expiresIn", 3600))
        self._token_expiry = time.time() + int(expires_in)

        if not self._access_token:
            raise AuthError("No access token in Rivian auth response")

    async def refresh_session(self) -> bool:
        """Refresh the session by re-authenticating.

        Rivian may or may not support token refresh; fall back to login.
        Returns True if successful, False if OTP is needed again.
        """
        try:
            await self.login()
            return not self.otp_needed
        except Exception as e:
            logger.warning("Rivian session refresh failed: %s", e)
            return False

    # ── Vehicle Discovery ───────────────────────────────────────────

    async def get_vehicles(self) -> list[dict]:
        """Get the list of vehicles on this account via GraphQL."""
        data = await self._graphql(
            GET_VEHICLES_QUERY, operation_name="GetVehicles"
        )
        user = data.get("currentUser", {})
        self.vehicles = user.get("vehicles", [])
        return self.vehicles

    # ── Vehicle Status ──────────────────────────────────────────────

    async def get_vehicle_state(self, vehicle_id: str) -> dict:
        """Get vehicle state via GraphQL.

        Returns the full vehicleState object with all queried fields.
        """
        data = await self._graphql(
            GET_VEHICLE_STATE_QUERY,
            variables={"vehicleId": vehicle_id},
            operation_name="GetVehicleState",
        )
        return data.get("vehicleState", {})

    async def wake_vehicle(self, vehicle_id: str) -> dict:
        """Wake the vehicle."""
        data = await self._graphql(
            WAKE_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="WakeVehicle",
        )
        return data

    # ── Door Lock / Unlock ──────────────────────────────────────────

    async def lock(self, vehicle_id: str) -> dict:
        """Lock all closures."""
        data = await self._graphql(
            LOCK_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="LockDoors",
        )
        return data

    async def unlock(self, vehicle_id: str) -> dict:
        """Unlock all closures."""
        data = await self._graphql(
            UNLOCK_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="UnlockDoors",
        )
        return data

    # ── Climate Control ─────────────────────────────────────────────

    async def start_climate(
        self, vehicle_id: str, temp_fahrenheit: int = 72
    ) -> dict:
        """Start cabin preconditioning at the specified temperature."""
        # Convert F to C for the Rivian API
        temp_celsius = round((temp_fahrenheit - 32) * 5 / 9, 1)

        data = await self._graphql(
            CLIMATE_ON_MUTATION,
            variables={"vehicleId": vehicle_id, "temp": temp_celsius},
            operation_name="StartClimate",
        )
        return data

    async def stop_climate(self, vehicle_id: str) -> dict:
        """Stop cabin preconditioning."""
        data = await self._graphql(
            CLIMATE_OFF_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="StopClimate",
        )
        return data

    # ── Charging ────────────────────────────────────────────────────

    async def start_charge(self, vehicle_id: str) -> dict:
        """Start charging."""
        data = await self._graphql(
            CHARGE_START_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="StartCharge",
        )
        return data

    async def stop_charge(self, vehicle_id: str) -> dict:
        """Stop charging."""
        data = await self._graphql(
            CHARGE_STOP_MUTATION,
            variables={"vehicleId": vehicle_id},
            operation_name="StopCharge",
        )
        return data

    async def set_charge_limit(self, vehicle_id: str, limit: int) -> dict:
        """Set the charge limit (target SOC percentage)."""
        data = await self._graphql(
            CHARGE_LIMIT_MUTATION,
            variables={"vehicleId": vehicle_id, "limit": limit},
            operation_name="SetChargeLimit",
        )
        return data
