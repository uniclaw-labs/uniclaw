"""HTTP client for the UniClaw Vehicle API."""

import logging
import os
import re
import time

import aiohttp

from .mtls import ssl_context

logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")

# OAuth2 client credentials (preferred over static token)
OAUTH_CLIENT_ID = os.environ.get("OAUTH_GOOGLE_HOME_CLIENT_ID", "")
OAUTH_CLIENT_SECRET = os.environ.get("OAUTH_GOOGLE_HOME_CLIENT_SECRET", "")

# Validate VEHICLE_SERVICE_URL at startup
if not VEHICLE_SERVICE_URL.startswith(("http://", "https://")):
    raise RuntimeError("VEHICLE_SERVICE_URL must start with http:// or https://")

_TIMEOUT = aiohttp.ClientTimeout(total=30)
_VALID_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")

# Mutual-TLS client material for vehicle-service calls. Enabled by default in
# Docker mode; a no-op locally unless UNICLAW_MTLS=1.
_SSL_CONTEXT = ssl_context()


def _make_session() -> aiohttp.ClientSession:
    """Build an aiohttp session, pinning the mTLS client cert when enabled."""
    if _SSL_CONTEXT is not None:
        return aiohttp.ClientSession(
            timeout=_TIMEOUT, connector=aiohttp.TCPConnector(ssl=_SSL_CONTEXT)
        )
    return aiohttp.ClientSession(timeout=_TIMEOUT)


class _OAuthTokenManager:
    """Fetches and refreshes OAuth2 client credentials tokens asynchronously."""

    def __init__(self) -> None:
        self._token: str = ""
        self._expires_at: float = 0.0
        self._use_oauth = bool(OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET)
        if not self._use_oauth:
            logger.warning(
                "OAUTH_GOOGLE_HOME_CLIENT_ID/SECRET not set — Vehicle API requests "
                "will be unauthenticated"
            )

    async def get_token(self) -> str:
        if not self._use_oauth:
            return self._token
        if time.time() < self._expires_at - 60:
            return self._token
        return await self._refresh()

    async def _refresh(self) -> str:
        try:
            async with _make_session() as session:
                async with session.post(
                    f"{VEHICLE_SERVICE_URL}/oauth/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": OAUTH_CLIENT_ID,
                        "client_secret": OAUTH_CLIENT_SECRET,
                        "scope": "vehicles:read vehicles:write",
                    },
                ) as resp:
                    resp.raise_for_status()
                    data = await resp.json()
            self._token = data["access_token"]
            self._expires_at = time.time() + data.get("expires_in", 3600)
            logger.info("OAuth2 token refreshed for Google Home extension")
            return self._token
        except Exception as e:
            logger.error("OAuth2 token refresh failed: %s", e)
            return self._token


_token_manager = _OAuthTokenManager()


class VehicleApiClient:
    """Async client for calling the UniClaw Vehicle API."""

    def __init__(self):
        self._session: aiohttp.ClientSession | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = _make_session()
        return self._session

    async def _get_headers(self) -> dict:
        """Return fresh auth headers, refreshing the token if needed."""
        token = await _token_manager.get_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    async def _get(self, path: str) -> dict:
        session = await self._ensure_session()
        headers = await self._get_headers()
        async with session.get(f"{VEHICLE_SERVICE_URL}{path}", headers=headers) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _post(self, path: str, body: dict | None = None) -> dict:
        session = await self._ensure_session()
        headers = await self._get_headers()
        async with session.post(
            f"{VEHICLE_SERVICE_URL}{path}", json=body or {}, headers=headers
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _confirmed_post(
        self, vehicle_id: str, action: str, path: str, body: dict | None = None
    ) -> dict:
        session = await self._ensure_session()
        headers = await self._get_headers()
        async with session.post(
            f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent",
            json={"action": action, "params": body or {}},
            headers=headers,
        ) as resp:
            resp.raise_for_status()
            intent_data = await resp.json()

        async with session.post(
            f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent/{intent_data['intent_id']}/approve",
            json={"approval_method": intent_data["policy"]},
            headers=headers,
        ) as resp:
            resp.raise_for_status()
            approved = await resp.json()

        command_headers = {**headers, "X-Confirm-Token": approved["confirm_token"]}
        async with session.post(
            f"{VEHICLE_SERVICE_URL}{path}", json=body or {}, headers=command_headers
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def list_vehicles(self) -> list[dict]:
        data = await self._get("/vehicles")
        return data.get("vehicles", [])

    @staticmethod
    def _validate_id(vehicle_id: str) -> str:
        """Validate vehicle_id contains only safe characters (alphanumeric, dash, underscore)."""
        if not vehicle_id or not _VALID_ID.match(vehicle_id):
            raise ValueError("Invalid vehicle ID format")
        return vehicle_id

    async def get_status(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._get(f"/vehicles/{vid}/status")

    async def lock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._confirmed_post(vid, "lock", f"/vehicles/{vid}/lock")

    async def unlock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._confirmed_post(vid, "unlock", f"/vehicles/{vid}/unlock")

    async def start_climate(self, vehicle_id: str, temp: int = 72) -> dict:
        vid = self._validate_id(vehicle_id)
        body = {"temp": temp, "defrost": False, "heating": False, "duration": 10}
        return await self._confirmed_post(
            vid, "climate_start", f"/vehicles/{vid}/climate/start", body
        )

    async def stop_climate(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._confirmed_post(vid, "climate_stop", f"/vehicles/{vid}/climate/stop")

    async def start_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._confirmed_post(vid, "charge_start", f"/vehicles/{vid}/charge/start")

    async def stop_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._confirmed_post(vid, "charge_stop", f"/vehicles/{vid}/charge/stop")
