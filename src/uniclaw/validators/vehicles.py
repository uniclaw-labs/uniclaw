"""Vehicle provider readiness check.

Validates that:
- At least one provider is configured
- The configured provider is authenticated
- The provider has discovered at least one vehicle
"""

import requests

from uniclaw.validators.base import CheckResult, ReadinessCheck


class VehicleProviderReadinessCheck(ReadinessCheck):
    """Validate provider authentication and vehicle discovery via FastAPI endpoint."""

    @property
    def name(self) -> str:
        return "Vehicles (provider auth + discovery)"

    def is_applicable(self, env: dict[str, str]) -> bool:
        """Applicable if either VEHICLE_API_URL or VEHICLE_SERVICE_URL is set."""
        return bool(env.get("VEHICLE_API_URL") or env.get("VEHICLE_SERVICE_URL"))

    def check(self, env: dict[str, str]) -> CheckResult:
        """Check provider authentication and vehicle count via API."""
        api_url = (env.get("VEHICLE_API_URL") or env.get("VEHICLE_SERVICE_URL") or "").rstrip("/")
        if not api_url:
            return CheckResult(
                name=self.name,
                passed=False,
                error="VEHICLE_API_URL not set",
            )

        try:
            # Call vehicles endpoint to verify provider is authenticated
            # and has discovered vehicles
            response = requests.get(
                f"{api_url}/vehicles",
                timeout=10,
                headers=self._get_auth_headers(env),
            )

            if response.status_code == 401:
                return CheckResult(
                    name=self.name,
                    passed=False,
                    error="Provider not authenticated",
                )

            if response.status_code != 200:
                return CheckResult(
                    name=self.name,
                    passed=False,
                    error=f"Vehicles endpoint returned {response.status_code}",
                )

            data = response.json()
            vehicles = data.get("vehicles", [])

            if not vehicles:
                return CheckResult(
                    name=self.name,
                    passed=False,
                    error="No vehicles discovered",
                )

            return CheckResult(
                name=self.name,
                passed=True,
                details=f"{len(vehicles)} vehicle(s) discovered",
            )

        except requests.RequestException as e:
            return CheckResult(
                name=self.name,
                passed=False,
                error=f"API request failed: {str(e)[:50]}",
            )

    def _get_auth_headers(self, env: dict[str, str]) -> dict[str, str]:
        """Get authorization headers via OAuth2 client credentials.

        Acquires a short-lived JWT from the OAuth2 token endpoint using any
        configured built-in client (zeroclaw, command-router, desktop). The
        legacy static VEHICLE_API_TOKEN is no longer accepted.
        """
        api_url = (env.get("VEHICLE_API_URL") or env.get("VEHICLE_SERVICE_URL") or "").rstrip("/")
        if not api_url:
            return {}

        for client_id, client_secret in self._oauth_client_pairs(env):
            try:
                resp = requests.post(
                    f"{api_url}/oauth/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "scope": "vehicles:read providers:read",
                    },
                    timeout=10,
                )
                if resp.status_code != 200:
                    continue
                token = str(resp.json().get("access_token") or "")
                if token:
                    return {"Authorization": f"Bearer {token}"}
            except requests.RequestException:
                continue
        return {}

    @staticmethod
    def _oauth_client_pairs(env: dict[str, str]) -> list[tuple[str, str]]:
        """Return configured (client_id, client_secret) OAuth2 pairs in priority order."""
        pairs: list[tuple[str, str]] = []
        for prefix in (
            "OAUTH_ZEROCLAW",
            "OAUTH_COMMAND_ROUTER",
            "OAUTH_DESKTOP",
        ):
            cid = env.get(f"{prefix}_CLIENT_ID", "")
            secret = env.get(f"{prefix}_CLIENT_SECRET", "")
            if cid and secret:
                pairs.append((cid, secret))
        return pairs
