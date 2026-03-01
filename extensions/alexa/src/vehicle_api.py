"""HTTP client for the UniClaw Vehicle API."""

import logging
import os
import re

import aiohttp


logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")
VEHICLE_API_TOKEN = os.environ.get("VEHICLE_API_TOKEN", "")

if not VEHICLE_API_TOKEN:
    logger.warning("VEHICLE_API_TOKEN is not set — Vehicle API requests will be unauthenticated")

# Validate VEHICLE_SERVICE_URL at startup
if not VEHICLE_SERVICE_URL.startswith(("http://", "https://")):
    raise RuntimeError(f"VEHICLE_SERVICE_URL must start with http:// or https://")

_TIMEOUT = aiohttp.ClientTimeout(total=30)
_VALID_ID = re.compile(r"^[a-zA-Z0-9_\-]+$")


class VehicleApiClient:
    """Async client for calling the UniClaw Vehicle API."""

    def __init__(self):
        self._session: aiohttp.ClientSession | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {VEHICLE_API_TOKEN}"},
                timeout=_TIMEOUT,
            )
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    async def _get(self, path: str) -> dict:
        session = await self._ensure_session()
        async with session.get(f"{VEHICLE_SERVICE_URL}{path}") as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _post(self, path: str, body: dict | None = None) -> dict:
        session = await self._ensure_session()
        async with session.post(f"{VEHICLE_SERVICE_URL}{path}", json=body or {}) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def list_vehicles(self) -> list[dict]:
        data = await self._get("/vehicles")
        return data.get("vehicles", [])

    @staticmethod
    def _validate_id(vehicle_id: str) -> str:
        """Validate vehicle_id contains only safe characters (alphanumeric, dash, underscore)."""
        if not vehicle_id or not _VALID_ID.match(vehicle_id):
            raise ValueError(f"Invalid vehicle ID format")
        return vehicle_id

    async def get_status(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._get(f"/vehicles/{vid}/status")

    async def lock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(f"/vehicles/{vid}/lock")

    async def unlock(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(f"/vehicles/{vid}/unlock")

    async def start_climate(self, vehicle_id: str, temp: int = 72, duration: int = 10) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(
            f"/vehicles/{vid}/climate/start",
            {"temp": temp, "defrost": False, "heating": False, "duration": duration},
        )

    async def stop_climate(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(f"/vehicles/{vid}/climate/stop")

    async def start_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(f"/vehicles/{vid}/charge/start")

    async def stop_charge(self, vehicle_id: str) -> dict:
        vid = self._validate_id(vehicle_id)
        return await self._post(f"/vehicles/{vid}/charge/stop")

    async def get_location(self, vehicle_id: str) -> dict:
        status = await self.get_status(vehicle_id)
        return status.get("location", {})
