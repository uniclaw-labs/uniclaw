"""Health check endpoints."""

from fastapi import APIRouter, Request

from ..deps import limiter

router = APIRouter(tags=["health"])


@router.get("/health")
@limiter.limit("60/minute")
async def health(request: Request):
    return {"status": "ok", "service": "vehicle-api"}
