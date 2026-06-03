"""Loopback-bind exposure readiness validator.

Fails readiness when the vehicle service is configured to bind a non-loopback
(wildcard) address in local mode, which would expose the API on every network
interface (LAN/Wi-Fi). This mirrors the hard guard in ``entrypoint.py`` so the
exposure is caught at readiness time as well as at process start.

In Docker mode a wildcard bind is expected and safe: the container is network
isolated and the host port is mapped to loopback only, so the check is inert.
"""

from uniclaw.validators.base import CheckResult, ReadinessCheck

_WILDCARD_HOSTS = {"0.0.0.0", "::", "[::]", "*"}  # nosec B104 - deny-list, not a bind


class LoopbackBindCheck(ReadinessCheck):
    """Fail readiness if the vehicle service binds a wildcard host in local mode."""

    @property
    def name(self) -> str:
        return "Network exposure"

    def _bind_host(self, env: dict[str, str]) -> str:
        return env.get("VEHICLE_SERVICE_HOST", "127.0.0.1").strip() or "127.0.0.1"

    def _deploy_mode(self, env: dict[str, str]) -> str:
        return env.get("UNICLAW_DEPLOY_MODE", "local").strip().lower()

    def is_applicable(self, env: dict[str, str]) -> bool:
        """Applicable only in local mode — Docker mode binds wildcard by design."""
        return self._deploy_mode(env) == "local"

    def check(self, env: dict[str, str]) -> CheckResult:
        """Fail when the local bind host is a wildcard address."""
        bind_host = self._bind_host(env)
        if bind_host in _WILDCARD_HOSTS:
            return CheckResult(
                name=self.name,
                passed=False,
                error=(
                    f"VEHICLE_SERVICE_HOST={bind_host} exposes the vehicle API on all "
                    "network interfaces in local mode"
                ),
                details=(
                    "Bind 127.0.0.1 (loopback only), or set UNICLAW_DEPLOY_MODE=docker "
                    "if container networking is intended"
                ),
            )
        return CheckResult(
            name=self.name,
            passed=True,
            details=f"Vehicle API bound to {bind_host} (loopback)",
        )
