"""HTTP client for the UniClaw Vehicle API."""

import logging
import os
import re
import time

import requests

from .mtls import requests_kwargs

logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")

# OAuth2 client credentials (preferred over static token)
OAUTH_CLIENT_ID = os.environ.get("OAUTH_ALEXA_CLIENT_ID", "")
OAUTH_CLIENT_SECRET = os.environ.get("OAUTH_ALEXA_CLIENT_SECRET", "")

# Validate VEHICLE_SERVICE_URL at startup
if not VEHICLE_SERVICE_URL.startswith(("http://", "https://")):
    raise RuntimeError("VEHICLE_SERVICE_URL must start with http:// or https://")

# Mutual-TLS client material for vehicle-service calls. Enabled by default in
# Docker mode; a no-op locally unless UNICLAW_MTLS=1.
_MTLS_KWARGS = requests_kwargs()

_TIMEOUT = 30
_VALID_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")


class _OAuthTokenManager:
    """Fetches and refreshes OAuth2 client credentials tokens.

    Automatically re-fetches when the token is within 60 seconds of expiry.
    """

    def __init__(self) -> None:
        self._token: str = ""
        self._expires_at: float = 0.0
        self._use_oauth = bool(OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET)
        if not self._use_oauth:
            logger.warning(
                "OAUTH_ALEXA_CLIENT_ID/SECRET not set — Vehicle API requests "
                "will be unauthenticated"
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
                **_MTLS_KWARGS,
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
        if _MTLS_KWARGS.get("cert"):
            self._session.cert = _MTLS_KWARGS["cert"]
        if "verify" in _MTLS_KWARGS:
            self._session.verify = _MTLS_KWARGS["verify"]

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

    def _confirmed_post(
        self, vehicle_id: str, action: str, path: str, body: dict | None = None
    ) -> dict:
        headers = self._auth_headers()
        intent = self._session.post(
            f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent",
            json={"action": action, "params": body or {}},
            headers=headers,
            timeout=_TIMEOUT,
        )
        intent.raise_for_status()
        intent_data = intent.json()

        approved = self._session.post(
            f"{VEHICLE_SERVICE_URL}/vehicles/{vehicle_id}/intent/{intent_data['intent_id']}/approve",
            json={"approval_method": intent_data["policy"]},
            headers=headers,
            timeout=_TIMEOUT,
        )
        approved.raise_for_status()
        confirm_token = approved.json()["confirm_token"]

        command_headers = {**headers, "X-Confirm-Token": confirm_token}
        resp = self._session.post(
            f"{VEHICLE_SERVICE_URL}{path}",
            json=body or {},
            headers=command_headers,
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
        return self._confirmed_post(vid, "lock", f"/vehicles/{vid}/lock")

    def unlock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._confirmed_post(vid, "unlock", f"/vehicles/{vid}/unlock")

    def start_climate(self, vehicle_id: str, temp: int = 72, duration: int = 10) -> dict:
        vid = self._validate_id(vehicle_id)
        body = {"temp": temp, "defrost": False, "heating": False, "duration": duration}
        return self._confirmed_post(vid, "climate_start", f"/vehicles/{vid}/climate/start", body)

    def stop_climate(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._confirmed_post(vid, "climate_stop", f"/vehicles/{vid}/climate/stop")

    def start_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._confirmed_post(vid, "charge_start", f"/vehicles/{vid}/charge/start")

    def stop_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return self._confirmed_post(vid, "charge_stop", f"/vehicles/{vid}/charge/stop")

    def get_location(self, vehicle_id: str) -> dict:
        status = self.get_status(vehicle_id)
        return status.get("location", {})
