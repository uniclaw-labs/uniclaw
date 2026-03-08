"""HTTP client for the UniClaw Vehicle API."""

import logging
import os
import re

import requests

logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")
VEHICLE_API_TOKEN = os.environ.get("VEHICLE_API_TOKEN", "")

if not VEHICLE_API_TOKEN:
    logger.warning("VEHICLE_API_TOKEN is not set — Vehicle API requests will be unauthenticated")

# Validate VEHICLE_SERVICE_URL at startup
if not VEHICLE_SERVICE_URL.startswith(("http://", "https://")):
    raise RuntimeError(f"VEHICLE_SERVICE_URL must start with http:// or https://")

_TIMEOUT = 30
_VALID_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")


class VehicleApiClient:
    """Synchronous client for calling the UniClaw Vehicle API."""

    def __init__(self):
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {VEHICLE_API_TOKEN}"
        self._session.timeout = _TIMEOUT

    def close(self):
        self._session.close()

    def _get(self, path: str) -> dict:
        resp = self._session.get(f"{VEHICLE_SERVICE_URL}{path}", timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, body: dict | None = None) -> dict:
        resp = self._session.post(f"{VEHICLE_SERVICE_URL}{path}", json=body or {}, timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()

    def list_vehicles(self) -> list[dict]:
        data = self._get("/vehicles")
        return data.get("vehicles", [])

    @staticmethod
    def _validate_id(vehicle_id: str) -> str:
        """Validate vehicle_id contains only safe characters (alphanumeric, dash, underscore)."""
        if not vehicle_id or not _VALID_ID.match(vehicle_id):
            raise ValueError(f"Invalid vehicle ID format")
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
