"""Tests for the agent containment readiness validator."""

from uniclaw.readiness import get_all_validators
from uniclaw.validators.security import get_security_validators
from uniclaw.validators.security.agent_containment import AgentContainmentCheck


def _contained_env() -> dict[str, str]:
    return {
        "AI_MODE": "command",
        "OAUTH_ZEROCLAW_CLIENT_ID": "zeroclaw",
        "OAUTH_ZEROCLAW_CLIENT_SECRET": "zero-secret",
        "OAUTH_COMMAND_ROUTER_CLIENT_ID": "command-router",
        "OAUTH_COMMAND_ROUTER_CLIENT_SECRET": "router-secret",
    }


class TestAgentContainmentCheck:
    def test_not_applicable_for_empty_env(self):
        check = AgentContainmentCheck()
        assert check.is_applicable({}) is False

    def test_applicable_for_command_mode(self):
        check = AgentContainmentCheck()
        assert check.is_applicable({"AI_MODE": "command"}) is True

    def test_passes_for_separated_agent_credentials(self):
        check = AgentContainmentCheck()
        result = check.check(_contained_env())
        assert result.passed is True
        assert "ZeroClaw read-only" in (result.details or "")

    def test_fails_for_static_vehicle_tokens(self):
        check = AgentContainmentCheck()
        env = _contained_env() | {
            "VEHICLE_API_TOKEN": "legacy-token",
            "VEHICLE_BEARER_TOKEN": "static-bearer",
        }
        result = check.check(env)
        assert result.passed is False
        assert "VEHICLE_API_TOKEN" in (result.details or "")
        assert "VEHICLE_BEARER_TOKEN" in (result.details or "")
        assert "legacy-token" not in f"{result.error} {result.details}"
        assert "static-bearer" not in f"{result.error} {result.details}"

    def test_fails_when_command_router_credentials_missing(self):
        check = AgentContainmentCheck()
        env = _contained_env()
        env.pop("OAUTH_COMMAND_ROUTER_CLIENT_SECRET")
        result = check.check(env)
        assert result.passed is False
        assert "Command Router OAuth" in (result.details or "")

    def test_fails_for_shared_agent_credentials(self):
        check = AgentContainmentCheck()
        env = _contained_env() | {
            "OAUTH_COMMAND_ROUTER_CLIENT_ID": "zeroclaw",
            "OAUTH_COMMAND_ROUTER_CLIENT_SECRET": "zero-secret",
        }
        result = check.check(env)
        assert result.passed is False
        assert "client ids must be distinct" in (result.details or "")
        assert "client secrets must be distinct" in (result.details or "")


class TestAgentContainmentDiscovery:
    def test_get_security_validators_includes_agent_containment_check(self):
        validators = get_security_validators()
        assert any(type(v).__name__ == "AgentContainmentCheck" for v in validators)

    def test_get_all_validators_includes_agent_containment_check(self):
        validators = get_all_validators()
        assert any(type(v).__name__ == "AgentContainmentCheck" for v in validators)
