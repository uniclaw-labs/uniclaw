"""Tesla Fleet API OAuth2 helper.

Mirrors the logic in register_app.py but as async/non-interactive code
that can be driven from the application flow:

  1. get_partner_token()        — client_credentials grant → partner access_token
  2. register_app()             — POST /api/1/partner_accounts with the domain
  3. get_authorization_url()    — generate user OAuth2 authorization URL (auth code flow)
  4. exchange_code_for_token()  — exchange auth code for access_token + refresh_token
"""

import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx

from uniclaw.errors import AuthError
from uniclaw.logging import get_logger

logger = get_logger(__name__)

_FLEET_ENDPOINTS: dict[str, str] = {
    "NA": "https://fleet-api.prd.na.vn.cloud.tesla.com",
    "EU": "https://fleet-api.prd.eu.vn.cloud.tesla.com",
    "CN": "https://fleet-api.prd.cn.vn.cloud.tesla.com",
}

_SSO_BASE = "https://auth.tesla.com"
_USER_AGENT = "UniClaw/1.0"
_DEFAULT_SCOPE = (
    "openid offline_access email vehicle_device_data vehicle_cmds vehicle_charging_cmds "
    "energy_device_data energy_cmds user_data vehicle_location"
)


class FleetAPIAuthenticator:
    """Handles Tesla Fleet API partner registration via OAuth2 client_credentials."""

    def __init__(self, client_id: str, client_secret: str, region: str = "NA") -> None:
        if not client_id or not client_secret:
            raise AuthError("TESLA_CLIENT_ID and TESLA_CLIENT_SECRET are required")
        self.client_id = client_id
        self.client_secret = client_secret
        self.fleet_base = _FLEET_ENDPOINTS.get(region.upper(), _FLEET_ENDPOINTS["NA"])

    # ── Public API ─────────────────────────────────────────────────

    async def get_partner_token(self) -> str:
        """Obtain a partner-scoped access_token via client_credentials grant.

        Equivalent to step 1 in register_app.py.
        """
        logger.info("Requesting Tesla Fleet API partner token (client_credentials)…")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{_SSO_BASE}/oauth2/v3/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": _DEFAULT_SCOPE,
                    "audience": self.fleet_base,
                },
                headers={"User-Agent": _USER_AGENT},
            )

        if resp.status_code != 200:
            raise AuthError(
                f"Tesla partner token request failed ({resp.status_code}): {resp.text[:400]}"
            )

        token: str = resp.json().get("access_token", "")
        if not token:
            raise AuthError(f"No access_token in Tesla partner response: {resp.text[:400]}")

        logger.info("Tesla partner token obtained")
        return token

    async def register_app(self, domain: str = "localhost") -> None:
        """Register this client_id with the Fleet API region.

        The domain must exactly match the allowed origin configured on
        https://developer.tesla.com/dashboard.  Defaults to 'localhost'.
        Equivalent to step 2 in register_app.py.  Safe to call repeatedly —
        Tesla returns 200 if the app is already registered.
        """
        # Normalize: strip scheme and trailing slashes so "https://example.com/"
        # becomes "example.com" as Tesla expects.
        for prefix in ("https://", "http://"):
            if domain.startswith(prefix):
                domain = domain[len(prefix) :]
        domain = domain.rstrip("/")

        partner_token = await self.get_partner_token()
        logger.info("Registering Tesla Fleet API app for domain '%s'…", domain)

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.fleet_base}/api/1/partner_accounts",
                json={"domain": domain},
                headers={
                    "Authorization": f"Bearer {partner_token}",
                    "User-Agent": _USER_AGENT,
                    "Content-Type": "application/json",
                },
            )

        if resp.status_code not in (200, 201):
            raise AuthError(
                f"Tesla Fleet API registration failed ({resp.status_code}): {resp.text[:400]}"
            )

        logger.info(
            "Tesla Fleet API app registration succeeded (domain=%s, fleet_base=%s)",
            domain,
            self.fleet_base,
        )

    def get_authorization_url(
        self, redirect_uri: str, state: str | None = None
    ) -> tuple[str, str, str]:
        """Generate a Tesla OAuth2 authorization URL using PKCE (S256).

        Returns (authorization_url, state, code_verifier).
        The caller must store `state` for CSRF verification and pass
        `code_verifier` to `exchange_code_for_token()`.
        """
        if state is None:
            state = secrets.token_urlsafe(32)

        # PKCE: random 32-byte verifier → SHA-256 → base64url challenge
        verifier_bytes = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=")
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier_bytes).digest()).rstrip(b"=").decode()
        )
        code_verifier = verifier_bytes.decode()

        params = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": _DEFAULT_SCOPE,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{_SSO_BASE}/oauth2/v3/authorize?{params}", state, code_verifier

    async def exchange_code_for_token(
        self, code: str, redirect_uri: str, code_verifier: str = ""
    ) -> dict:
        """Exchange an authorization code for access_token + refresh_token.

        `code_verifier` must be the value returned by `get_authorization_url()`
        (PKCE S256 flow).  Omitting it will cause a 400 from Tesla.
        Returns the full token response dict from Tesla SSO.
        """
        logger.info("Exchanging Tesla Fleet API authorization code for token…")
        payload: dict = {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "audience": self.fleet_base,
        }
        if code_verifier:
            payload["code_verifier"] = code_verifier

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{_SSO_BASE}/oauth2/v3/token",
                data=payload,
                headers={"User-Agent": _USER_AGENT},
            )

        if resp.status_code != 200:
            raise AuthError(
                f"Tesla Fleet API token exchange failed ({resp.status_code}): {resp.text[:400]}"
            )

        data = resp.json()
        if not data.get("access_token"):
            raise AuthError(f"No access_token in Tesla token response: {resp.text[:400]}")

        logger.info("Tesla Fleet API user token obtained")
        return data

    async def refresh_access_token(self, refresh_token: str) -> dict:
        """Exchange a refresh_token for a new access_token + refresh_token pair.

        Tesla issues a new refresh_token with each refresh, so callers must
        persist the returned ``refresh_token`` to avoid needing re-auth.
        Returns the full token response dict from Tesla SSO.
        """
        logger.info("Refreshing Tesla Fleet API access token…")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{_SSO_BASE}/oauth2/v3/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "refresh_token": refresh_token,
                },
                headers={"User-Agent": _USER_AGENT},
            )

        if resp.status_code != 200:
            raise AuthError(f"Tesla token refresh failed ({resp.status_code}): {resp.text[:400]}")

        data = resp.json()
        if not data.get("access_token"):
            raise AuthError(f"No access_token in Tesla refresh response: {resp.text[:400]}")

        logger.info("Tesla Fleet API access token refreshed successfully")
        return data
