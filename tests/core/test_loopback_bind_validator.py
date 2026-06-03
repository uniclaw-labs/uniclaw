"""Tests for the loopback-bind network exposure readiness validator."""

from uniclaw.readiness import get_all_validators
from uniclaw.validators.network import get_network_validators
from uniclaw.validators.network.loopback_bind import LoopbackBindCheck


class TestLoopbackBindCheck:
    def test_not_applicable_in_docker_mode(self):
        check = LoopbackBindCheck()
        assert check.is_applicable({"UNICLAW_DEPLOY_MODE": "docker"}) is False

    def test_applicable_in_local_mode_by_default(self):
        check = LoopbackBindCheck()
        assert check.is_applicable({}) is True

    def test_applicable_for_explicit_local_mode(self):
        check = LoopbackBindCheck()
        assert check.is_applicable({"UNICLAW_DEPLOY_MODE": "local"}) is True

    def test_passes_for_default_loopback_bind(self):
        check = LoopbackBindCheck()
        result = check.check({})
        assert result.passed is True
        assert "127.0.0.1" in (result.details or "")

    def test_passes_for_explicit_loopback_bind(self):
        check = LoopbackBindCheck()
        result = check.check({"VEHICLE_SERVICE_HOST": "127.0.0.1"})
        assert result.passed is True

    def test_fails_for_ipv4_wildcard_bind(self):
        check = LoopbackBindCheck()
        result = check.check({"VEHICLE_SERVICE_HOST": "0.0.0.0"})
        assert result.passed is False
        assert "0.0.0.0" in (result.error or "")
        assert "UNICLAW_DEPLOY_MODE=docker" in (result.details or "")

    def test_fails_for_ipv6_wildcard_bind(self):
        check = LoopbackBindCheck()
        result = check.check({"VEHICLE_SERVICE_HOST": "::"})
        assert result.passed is False
        assert "::" in (result.error or "")

    def test_blank_host_treated_as_loopback(self):
        check = LoopbackBindCheck()
        result = check.check({"VEHICLE_SERVICE_HOST": "  "})
        assert result.passed is True
        assert "127.0.0.1" in (result.details or "")


class TestLoopbackBindDiscovery:
    def test_get_network_validators_includes_loopback_bind_check(self):
        validators = get_network_validators()
        assert any(type(v).__name__ == "LoopbackBindCheck" for v in validators)

    def test_get_all_validators_includes_loopback_bind_check(self):
        validators = get_all_validators()
        assert any(type(v).__name__ == "LoopbackBindCheck" for v in validators)
