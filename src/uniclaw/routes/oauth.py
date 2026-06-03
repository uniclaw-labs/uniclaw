"""OAuth2 token endpoint."""

import time

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..deps import _providers_write_dep, limiter
from ..logging import get_logger
from ..oauth import TOKEN_EXPIRY_SECONDS, create_access_token

logger = get_logger(__name__)

router = APIRouter(tags=["oauth"])


class RevokeRequest(BaseModel):
    """Body for POST /oauth/revoke. Provide jti, client_id, or both."""

    jti: str | None = None
    client_id: str | None = None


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

    expires_in = settings.get_oauth_token_expiry_seconds()
    token = create_access_token(client_id, granted_scopes, jwt_secret, expires_in=expires_in)
    logger.info("OAuth2 token issued to client '%s' with scopes: %s", client_id, granted_scopes)

    return JSONResponse(
        content={
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": expires_in,
            "scope": " ".join(granted_scopes),
        }
    )


@router.post("/oauth/revoke")
@limiter.limit("10/minute")
async def oauth_revoke(
    request: Request,
    body: RevokeRequest,
    _reg=Depends(_providers_write_dep()),
):
    """Revoke a token by ``jti`` and/or all live tokens for a ``client_id``.

    Requires the ``providers:write`` scope (admin-level). The kill switch for a
    leaked token (jti) or a compromised client (client_id), per the Layer 2
    revocation design in docs/security-design.md.
    """
    store = getattr(request.app.state, "revocation_store", None)
    if store is None:
        return JSONResponse(
            status_code=503,
            content={"error": "server_error", "error_description": "Revocation not available"},
        )

    if not body.jti and not body.client_id:
        return JSONResponse(
            status_code=400,
            content={
                "error": "invalid_request",
                "error_description": "Provide 'jti' and/or 'client_id'",
            },
        )

    revoked: dict[str, object] = {}
    if body.jti:
        # We do not have the token's exp here; use the configured max token
        # lifetime as a prune-safe upper bound so the entry outlives the token.
        try:
            max_life = request.app.state.settings.get_oauth_token_expiry_seconds()
        except Exception:
            max_life = TOKEN_EXPIRY_SECONDS
        store.revoke_jti(body.jti, int(time.time()) + max_life)
        revoked["jti"] = body.jti
        logger.info("Revoked token jti=%s", body.jti)
    if body.client_id:
        cutoff = store.revoke_client(body.client_id)
        revoked["client_id"] = body.client_id
        revoked["cutoff"] = cutoff
        logger.info("Revoked all tokens for client '%s' (cutoff=%s)", body.client_id, cutoff)

    return JSONResponse(content={"status": "ok", "revoked": revoked})
