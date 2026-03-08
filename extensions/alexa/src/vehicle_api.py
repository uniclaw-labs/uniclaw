"""HTTP client for the UniClaw Vehicle API."""

import logging
import os
import re
import time

import requests

logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")

# OAuth2 client credentials (preferred over static token)
OAUTH_CLIENT_ID = os.environ.get("OAUTH_ALEXA_CLIENT_ID", "")
OAUTH_CLIENT_SECRET = os.environ.get("OAUTH_ALEXA_CLIENT_SECRET", "")

# Legacy static token (used if OAuth2 credentials are not configured)
VEHICLE_API_TOKEN = os.environ.get("VEHICLE_API_TOKEN", "")

# Validate VEHICLE_SERVICE_URL at startup
if not VEHICLE_SERVICE_URL.startswith(("http://", "https://")):
    raise RuntimeError("VEHICLE_SERVICE_URL must start with http:// or https://")

_TIMEOUT = 30
_VALID_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")


class _OAuthTokenManager:
    """Fetches and refreshes OAuth2 client credentials tokens.

    Automatically re-fetches when the token is within 60 seconds of expiry.
    Falls back to the legacy VEHICLE_API_TOKEN if OAuth2 is not configured.
    """

    def __init__(self) -> None:
        self._token: str = ""
        self._expires_at: float = 0.0
        self._use_oauth = bool(OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET)
        if not self._use_oauth:
            if VEHICLE_API_TOKEN:
                self._token = VEHICLE_API_TOKEN
                self._expires_at = float("inf")
            else:
                logger.warning(
                    "Neither OAUTH_ALEXA_CLIENT_ID/SECRET nor VEHICLE_API_TOKEN is set "
                    "— Vehicle API requests will be unauthenticated"
                )

    def get_token(self) -> str:
        if not self._use_oauth:
            return self._token
        if time.time() < self._expires_at - 60:
            return self._token
        return self._refresh()

    def _refresh(self) -> str:
        try:
            resp = requests.post(
                f"{VEHICLE_SERVICE_URL}/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": OAUTH_CLIENT_ID,
                    "client_secret": OAUTH_CLIENT_SECRET,
                    "scope": "vehicles:read vehicles:write",
                },
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
            self._token = data["access_token"]
            self._expires_at = time.time() + data.get("expires_in", 3600)
            logger.info("OAuth2 token refreshed for Alexa extension")
            return self._token
        except Exception as e:
            logger.error("OAuth2 token refresh failed: %s", e)
            # Return whatever we have (may be empty or stale)
            return self._token


_token_manager = _OAuthTokenManager()


class VehicleApiClient:
    """Synchronous client for calling the UniClaw Vehicle API."""

    def __init__(self):
        self._session = requests.Session()
        self._session.timeout = _TIMEOUT

    def _auth_headers(self) -> dict:
        token = _token_manager.get_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def close(self):
        self._session.close()

    def _get(self, path: str) -> dict:
        resp = self._session.get(
            f"{VEHICLE_SERVICE_URL}{path}",
            headers=self._auth_headers(),
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, body: dict | None = None) -> dict:
        resp = self._session.post(
            f"{VEHICLE_SERVICE_URL}{path}",
            json=body or {},
            headers=self._auth_headers(),
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    def list_vehicles(self) -> list[dict]:
        data = self._get("/vehicles")
        return data.get("vehicles", [])

    @staticmethod
    def _validate_id(vehicle_id: str) -> str:
        """Validate vehicle_id contains only safe characters (alphanumeric, dash, underscore)."""
        if not vehicle_id or not _VALID_ID.match(vehicle_id):
            raise ValueError("Invalid vehicle ID format")
        return vehicle_id

    def get_status(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._get(f"/vehicles/{vid}/status")

    def lock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(f"/vehicles/{vid}/lock")

    def unlock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(f"/vehicles/{vid}/unlock")

    def start_climate(self, vehicle_id: str, temp: int = 72, duration: int = 10) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(
            f"/vehicles/{vid}/climate/start",
            {"temp": temp, "defrost": False, "heating": False, "duration": duration},
        )

    def stop_climate(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(f"/vehicles/{vid}/climate/stop")

    def start_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(f"/vehicles/{vid}/charge/start")

    def stop_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._post(f"/vehicles/{vid}/charge/stop")

    def get_location(self, vehicle_id: str) -> dict:
        status = self.get_status(vehicle_id)
        return status.get("location", {})
