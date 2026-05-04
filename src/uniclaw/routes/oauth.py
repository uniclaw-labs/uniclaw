"""OAuth2 token endpoint."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse

from ..deps import limiter
from ..logging import get_logger
from ..oauth import TOKEN_EXPIRY_SECONDS, create_access_token

logger = get_logger(__name__)

router = APIRouter(tags=["oauth"])


@router.post("/oauth/token")
@limiter.limit("10/minute")
async def oauth_token(
    request: Request,
    grant_type: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(...),
    scope: str = Form(default=""),
):
    """Issue an OAuth2 access token (Client Credentials Grant).

    Accepts: application/x-www-form-urlencoded
    Returns: standard OAuth2 token response
    """
    settings = request.app.state.settings
    oauth_client_registry = request.app.state.oauth_client_registry

    if grant_type != "client_credentials":
        return JSONResponse(
            status_code=400,
            content={
                "error": "unsupported_grant_type",
                "error_description": "Only client_credentials is supported",
            },
        )

    if oauth_client_registry is None:
        return JSONResponse(
            status_code=503,
            content={
                "error": "server_error",
                "error_description": "OAuth2 not configured on this server",
            },
        )

    client = oauth_client_registry.get(client_id)
    if client is None or not oauth_client_registry.verify_secret(client, client_secret):
        return JSONResponse(
            status_code=401,
            content={"error": "invalid_client", "error_description": "Invalid client credentials"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Resolve requested scopes (default to all client scopes)
    if scope:
        requested = scope.split()
        invalid = [s for s in requested if s not in client.scopes]
        if invalid:
            return JSONResponse(
                status_code=400,
                content={
                    "error": "invalid_scope",
                    "error_description": f"Scope(s) not allowed: {' '.join(invalid)}",
                },
            )
        granted_scopes = requested
    else:
        granted_scopes = client.scopes

    try:
        jwt_secret = settings.get_oauth_jwt_secret()
    except Exception:
        return JSONResponse(
            status_code=503,
            content={
                "error": "server_error",
                "error_description": "OAuth2 JWT secret not configured",
            },
        )

    token = create_access_token(client_id, granted_scopes, jwt_secret)
    logger.info("OAuth2 token issued to client '%s' with scopes: %s", client_id, granted_scopes)

    return JSONResponse(
        content={
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": TOKEN_EXPIRY_SECONDS,
            "scope": " ".join(granted_scopes),
        }
    )
