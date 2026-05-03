"""Health check endpoints."""

import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..deps import limiter
from ..readiness import run_readiness_checks

router = APIRouter(tags=["health"])


@router.get("/health")
@limiter.limit("60/minute")
async def health(request: Request):
    return {"status": "ok", "service": "vehicle-api"}


@router.get("/readiness")
@limiter.limit("60/minute")
async def readiness(request: Request):
    """Readiness probe: validates business-level health.
    
    Checks:
    - Provider authentication status
    - Vehicle discovery
    - Channel connectivity (if enabled)
    
    Returns 200 if all applicable checks pass, 503 if any fail.
    """
    report = run_readiness_checks(dict(os.environ))
    status_code = 200 if report.passed else 503

    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if report.passed else "not-ready",
            "passed": report.passed,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "error": c.error,
                    "details": c.details,
                }
                for c in report.checks
            ],
        },
    )
