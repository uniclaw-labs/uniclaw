"""HTTP client for the UniClaw Vehicle API."""

import logging
import os

import aiohttp


logger = logging.getLogger(__name__)

VEHICLE_SERVICE_URL = os.environ.get("VEHICLE_SERVICE_URL", "http://vehicle-service:8100")
VEHICLE_API_TOKEN = os.environ.get("VEHICLE_API_TOKEN", "")

if not VEHICLE_API_TOKEN:
    logger.warning("VEHICLE_API_TOKEN is not set — Vehicle API requests will be unauthenticated")

_TIMEOUT = aiohttp.ClientTimeout(total=30)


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

    async def get_status(self, vehicle_id: str) -> dict:
        return await self._get(f"/vehicles/{vehicle_id}/status")

    async def lock(self, vehicle_id: str) -> dict:
        return await self._post(f"/vehicles/{vehicle_id}/lock")

    async def unlock(self, vehicle_id: str) -> dict:
        return await self._post(f"/vehicles/{vehicle_id}/unlock")

    async def start_climate(self, vehicle_id: str, temp: int = 72, duration: int = 10) -> dict:
        return await self._post(
            f"/vehicles/{vehicle_id}/climate/start",
            {"temp": temp, "defrost": False, "heating": False, "duration": duration},
        )

    async def stop_climate(self, vehicle_id: str) -> dict:
        return await self._post(f"/vehicles/{vehicle_id}/climate/stop")

    async def start_charge(self, vehicle_id: str) -> dict:
        return await self._post(f"/vehicles/{vehicle_id}/charge/start")

    async def stop_charge(self, vehicle_id: str) -> dict:
        return await self._post(f"/vehicles/{vehicle_id}/charge/stop")

    async def get_location(self, vehicle_id: str) -> dict:
        status = await self.get_status(vehicle_id)
        return status.get("location", {})
