"""OAuth2 Authorization Server — Client Credentials Grant.

Issues short-lived JWT access tokens to registered service clients
(zeroclaw, alexa, google-home). Each client has a unique client_id and
client_secret, and is granted a fixed set of scopes.

Scopes:
  vehicles:read    — GET /vehicles, GET /vehicles/{id}/status, action/status
  vehicles:write   — POST commands (lock, unlock, climate, charge, refresh)
  providers:read   — GET /providers, GET /providers/{id}/auth/status
  providers:write  — POST /providers/{id}/auth/* endpoints

Security notes:
  - Client secrets are stored as bcrypt hashes (never plaintext)
  - JWTs are signed with HS256 using OAUTH_JWT_SECRET
  - Tokens expire after 1 hour by default
  - The legacy VEHICLE_API_TOKEN is accepted as a supertoken (all scopes)
    for backward compatibility during migration
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import bcrypt
import jwt

from .logging import get_logger
from .revocation import RevocationStore

logger = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────────────

ALL_SCOPES = ["vehicles:read", "vehicles:write", "providers:read", "providers:write"]
TOKEN_EXPIRY_SECONDS = 900  # 15 minutes (override via OAUTH_TOKEN_EXPIRY_SECONDS)
JWT_ISSUER = "uniclaw"
JWT_AUDIENCE = "uniclaw-api"


# ── Data classes ─────────────────────────────────────────────────────


@dataclass
class OAuthClient:
    """A registered OAuth2 client (service account)."""

    client_id: str
    client_secret_hash: bytes  # bcrypt hash of the raw secret
    name: str
    scopes: list[str] = field(default_factory=lambda: list(ALL_SCOPES))


@dataclass
class TokenPayload:
    """Decoded JWT payload."""

    client_id: str
    scopes: list[str]
    exp: int
    jti: str = ""
    iat: int = 0


# ── Client registry ──────────────────────────────────────────────────


class ClientRegistry:
    """Holds all registered OAuth2 clients.

    Clients are loaded from config at startup. The registry is
    immutable after initialization.
    """

    def __init__(self) -> None:
        self._clients: dict[str, OAuthClient] = {}

    def register(self, client: OAuthClient) -> None:
        self._clients[client.client_id] = client

    def get(self, client_id: str) -> OAuthClient | None:
        return self._clients.get(client_id)

    def verify_secret(self, client: OAuthClient, raw_secret: str) -> bool:
        """Return True if raw_secret matches client's stored bcrypt hash."""
        try:
            return bcrypt.checkpw(raw_secret.encode(), client.client_secret_hash)
        except Exception:
            return False

    def list_clients(self) -> list[dict[str, Any]]:
        return [
            {"client_id": c.client_id, "name": c.name, "scopes": c.scopes}
            for c in self._clients.values()
        ]


# ── JWT helpers ──────────────────────────────────────────────────────


def hash_secret(raw_secret: str) -> bytes:
    """Bcrypt-hash a raw client secret for storage."""
    return bcrypt.hashpw(raw_secret.encode(), bcrypt.gensalt(rounds=12))


def create_access_token(
    client_id: str,
    scopes: list[str],
    jwt_secret: str,
    expires_in: int = TOKEN_EXPIRY_SECONDS,
) -> str:
    """Sign and return a JWT access token.

    Every token carries a unique ``jti`` so it can be individually revoked
    (see ``RevocationStore``).
    """
    now = int(time.time())
    payload = {
        "sub": client_id,
        "scopes": scopes,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": now,
        "exp": now + expires_in,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, jwt_secret, algorithm="HS256")


def verify_access_token(
    token: str, jwt_secret: str, revocation: RevocationStore | None = None
) -> TokenPayload:
    """Decode and verify a JWT access token.

    Raises jwt.InvalidTokenError on any failure (expired, bad sig, revoked).
    When ``revocation`` is provided, a token whose ``jti`` has been revoked, or
    whose client has a cutoff at/after its ``iat``, is rejected as invalid.
    """
    payload = jwt.decode(
        token, jwt_secret, algorithms=["HS256"], audience=JWT_AUDIENCE, issuer=JWT_ISSUER
    )
    result = TokenPayload(
        client_id=payload["sub"],
        scopes=payload.get("scopes", []),
        exp=payload["exp"],
        jti=payload.get("jti", ""),
        iat=int(payload.get("iat", 0)),
    )
    if revocation is not None and revocation.is_revoked(
        jti=result.jti, client_id=result.client_id, iat=result.iat
    ):
        raise jwt.InvalidTokenError("Token has been revoked")
    return result


# ── Scope enforcement ─────────────────────────────────────────────────


def has_scope(token_payload: TokenPayload, required_scope: str) -> bool:
    return required_scope in token_payload.scopes


# ── Bootstrap helper ─────────────────────────────────────────────────


def build_client_registry(settings: Any) -> ClientRegistry:
    """Construct a ClientRegistry from application settings.

    Expects settings to have get_oauth_*_client_id() and
    get_oauth_*_client_secret() methods for each built-in client.
    Clients with empty credentials are skipped.
    """
    registry = ClientRegistry()

    _register_client(
        registry,
        client_id=settings.get_oauth_zeroclaw_client_id(),
        raw_secret=settings.get_oauth_zeroclaw_client_secret(),
        name="ZeroClaw AI Agent",
        scopes=list(ALL_SCOPES),
    )
    _register_client(
        registry,
        client_id=settings.get_oauth_alexa_client_id(),
        raw_secret=settings.get_oauth_alexa_client_secret(),
        name="Alexa Skill Extension",
        scopes=["vehicles:read", "vehicles:write"],
    )
    _register_client(
        registry,
        client_id=settings.get_oauth_google_home_client_id(),
        raw_secret=settings.get_oauth_google_home_client_secret(),
        name="Google Home Extension",
        scopes=["vehicles:read", "vehicles:write"],
    )
    _register_client(
        registry,
        client_id=settings.get_oauth_command_router_client_id(),
        raw_secret=settings.get_oauth_command_router_client_secret(),
        name="Command Router",
        scopes=["vehicles:read", "vehicles:write"],
    )
    _register_client(
        registry,
        client_id=settings.get_oauth_desktop_client_id(),
        raw_secret=settings.get_oauth_desktop_client_secret(),
        name="Desktop App",
        scopes=list(ALL_SCOPES),
    )

    return registry


def _register_client(
    registry: ClientRegistry,
    client_id: str,
    raw_secret: str,
    name: str,
    scopes: list[str],
) -> None:
    if not client_id or not raw_secret:
        return
    client = OAuthClient(
        client_id=client_id,
        client_secret_hash=hash_secret(raw_secret),
        name=name,
        scopes=scopes,
    )
    registry.register(client)
    logger.info("OAuth2 client registered: %s (%s)", client_id, name)
