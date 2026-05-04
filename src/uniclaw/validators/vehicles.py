"""Vehicle provider readiness check.

Validates that:
- At least one provider is configured
- The configured provider is authenticated
- The provider has discovered at least one vehicle
"""

from pathlib import Path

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
        """Get authorization headers if token is available.

        Handles both the plaintext VEHICLE_API_TOKEN and the encrypted form
        VEHICLE_API_TOKEN_ENCRYPTED (written by uniclaw.encrypt at setup time).
        """
        token = env.get("VEHICLE_API_TOKEN")
        if not token:
            # Try to decrypt inline if the key is present
            encrypted = env.get("VEHICLE_API_TOKEN_ENCRYPTED")
            key_path_str = env.get("SECRETS_KEY_PATH", "secrets/encryption.key")
            if encrypted and key_path_str:
                try:
                    from uniclaw.crypto import decrypt_value, load_key

                    key_path = Path(key_path_str)
                    if key_path.exists():
                        key = load_key(key_path)
                        token = decrypt_value(encrypted, key)
                except Exception:
                    pass
        if token:
            return {"Authorization": f"Bearer {token}"}
        return {}
