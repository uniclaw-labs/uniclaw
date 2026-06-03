"""Agent containment readiness validator.

Ensures the deployed AI-agent path follows the containment model:
ZeroClaw receives read-only OAuth scopes and Command Router owns vehicle writes.
"""

from uniclaw.oauth import COMMAND_ROUTER_SCOPES, ZEROCLAW_SCOPES
from uniclaw.validators.base import CheckResult, ReadinessCheck


class AgentContainmentCheck(ReadinessCheck):
    """Validate OAuth credential separation for ZeroClaw command routing."""

    @property
    def name(self) -> str:
        return "Agent containment"

    def is_applicable(self, env: dict[str, str]) -> bool:
        ai_mode = env.get("AI_MODE", "").strip().lower()
        if ai_mode in {"command", "gemma"}:
            return True
        relevant = {
            "OAUTH_ZEROCLAW_CLIENT_ID",
            "OAUTH_ZEROCLAW_CLIENT_SECRET",
            "OAUTH_COMMAND_ROUTER_CLIENT_ID",
            "OAUTH_COMMAND_ROUTER_CLIENT_SECRET",
            "VEHICLE_API_TOKEN",
            "VEHICLE_BEARER_TOKEN",
        }
        return any(env.get(name, "").strip() for name in relevant)

    def check(self, env: dict[str, str]) -> CheckResult:
        issues: list[str] = []
        ai_mode = env.get("AI_MODE", "").strip().lower()
        zero_id = env.get("OAUTH_ZEROCLAW_CLIENT_ID", "").strip()
        zero_secret = env.get("OAUTH_ZEROCLAW_CLIENT_SECRET", "").strip()
        router_id = env.get("OAUTH_COMMAND_ROUTER_CLIENT_ID", "").strip()
        router_secret = env.get("OAUTH_COMMAND_ROUTER_CLIENT_SECRET", "").strip()

        if env.get("VEHICLE_API_TOKEN", "").strip():
            issues.append("legacy VEHICLE_API_TOKEN is configured")
        if env.get("VEHICLE_BEARER_TOKEN", "").strip():
            issues.append("static VEHICLE_BEARER_TOKEN is configured")

        agent_enabled = ai_mode in {"command", "gemma"} or bool(zero_id or zero_secret)
        if agent_enabled:
            if not zero_id or not zero_secret:
                issues.append("ZeroClaw OAuth client id/secret must both be configured")
            if not router_id or not router_secret:
                issues.append("Command Router OAuth client id/secret must both be configured")

        if zero_id and router_id and zero_id == router_id:
            issues.append("ZeroClaw and Command Router client ids must be distinct")
        if zero_secret and router_secret and zero_secret == router_secret:
            issues.append("ZeroClaw and Command Router client secrets must be distinct")

        if any(scope.endswith(":write") for scope in ZEROCLAW_SCOPES):
            issues.append("ZeroClaw OAuth scopes must be read-only")
        if COMMAND_ROUTER_SCOPES != ["vehicles:read", "vehicles:write"]:
            issues.append("Command Router OAuth scopes must be vehicles read/write only")

        if issues:
            return CheckResult(
                name=self.name,
                passed=False,
                error=f"{len(issues)} agent containment issue(s)",
                details="; ".join(issues),
            )

        return CheckResult(
            name=self.name,
            passed=True,
            details="ZeroClaw read-only; Command Router owns vehicle writes",
        )
