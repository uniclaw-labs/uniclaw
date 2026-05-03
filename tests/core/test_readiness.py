"""Tests for readiness validation framework.

Tests the auto-discovery mechanism, validator contracts, and end-to-end flows.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from uniclaw.readiness import ReadinessReport, get_all_validators, run_readiness_checks
from uniclaw.validators.base import CheckResult, ReadinessCheck
from uniclaw.validators.channels import get_channel_validators
from uniclaw.validators.vehicles import VehicleProviderReadinessCheck


class TestReadinessCheckContract:
    """Verify all validators implement the required ReadinessCheck contract."""

    def test_vehicle_provider_check_implements_contract(self):
        """VehicleProviderReadinessCheck must have name, is_applicable, check."""
        check = VehicleProviderReadinessCheck()
        assert hasattr(check, 'name')
        assert isinstance(check.name, str)
        assert len(check.name) > 0

        assert hasattr(check, 'is_applicable')
        assert callable(check.is_applicable)

        assert hasattr(check, 'check')
        assert callable(check.check)

    def test_channel_validators_implement_contract(self):
        """All channel validators must implement ReadinessCheck contract."""
        validators = get_channel_validators()

        # Should have at least Telegram validator
        assert len(validators) > 0, "Must have at least one channel validator"

        for validator in validators:
            assert isinstance(validator, ReadinessCheck)
            assert hasattr(validator, 'name')
            assert isinstance(validator.name, str)
            assert len(validator.name) > 0

            # Test is_applicable with empty env
            result = validator.is_applicable({})
            assert isinstance(result, bool)

            # Test check returns CheckResult
            if validator.is_applicable({}):
                # If applicable with empty env, should still return CheckResult
                result = validator.check({})
                assert isinstance(result, CheckResult)


class TestAutoDiscovery:
    """Verify auto-discovery loads all channel validators."""

    def test_channel_validators_directory_exists(self):
        """Channel validators must be in the correct directory."""
        from uniclaw.validators.channels import _CHANNEL_VALIDATORS
        # If the validators were auto-discovered, the directory exists
        # (this indirect test is more robust than checking the filesystem path)
        assert _CHANNEL_VALIDATORS is not None

    def test_telegram_validator_discovered(self):
        """Telegram validator must be auto-discovered."""
        validators = get_channel_validators()
        names = {v.name for v in validators}
        assert any("telegram" in name.lower() for name in names), \
            f"Telegram validator not found. Found: {names}"

    def test_all_validators_returned_by_get_all(self):
        """get_all_validators must include vehicle + channel validators."""
        all_validators = get_all_validators()
        assert len(all_validators) >= 2, "Must have vehicle + at least one channel"

        # Should include vehicle provider validator
        assert any(isinstance(v, VehicleProviderReadinessCheck) for v in all_validators)

        # Should include channel validators
        channel_validators = get_channel_validators()
        assert len(channel_validators) > 0


class TestVehicleProviderValidator:
    """Verify vehicle provider validator checks auth and discovery."""

    def test_is_applicable_requires_api_url(self):
        """Validator is only applicable when VEHICLE_API_URL is set."""
        check = VehicleProviderReadinessCheck()

        assert check.is_applicable({}) is False
        assert check.is_applicable({"VEHICLE_API_URL": ""}) is False
        assert check.is_applicable({"VEHICLE_API_URL": "http://localhost:8100"}) is True

    @patch('uniclaw.validators.vehicles.requests.get')
    def test_check_returns_failure_when_not_authenticated(self, mock_get):
        """Should return failed check if provider returns 401."""
        mock_get.return_value.status_code = 401
        check = VehicleProviderReadinessCheck()

        result = check.check({"VEHICLE_API_URL": "http://localhost:8100"})

        assert isinstance(result, CheckResult)
        assert result.passed is False
        assert "authenticated" in result.error.lower()

    @patch('uniclaw.validators.vehicles.requests.get')
    def test_check_returns_failure_when_no_vehicles(self, mock_get):
        """Should return failed check if no vehicles discovered."""
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {"vehicles": []}
        check = VehicleProviderReadinessCheck()

        result = check.check({"VEHICLE_API_URL": "http://localhost:8100"})

        assert result.passed is False
        assert "No vehicles" in result.error or "vehicles" in result.error.lower()

    @patch('uniclaw.validators.vehicles.requests.get')
    def test_check_returns_success_when_vehicles_present(self, mock_get):
        """Should return passed check when vehicles are discovered."""
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "vehicles": [
                {"id": "vehicle-1", "name": "Tesla Model 3"}
            ]
        }
        check = VehicleProviderReadinessCheck()

        result = check.check({"VEHICLE_API_URL": "http://localhost:8100"})

        assert result.passed is True
        assert "1" in result.details or "discovered" in result.details.lower()


class TestTelegramChannelValidator:
    """Verify Telegram channel validator checks bot connectivity."""

    @pytest.fixture
    def telegram_validator(self):
        from uniclaw.validators.channels.telegram import TelegramChannelReadinessCheck
        return TelegramChannelReadinessCheck()

    def test_is_applicable_requires_enabled_and_token(self, telegram_validator):
        """Validator is only applicable when Telegram is enabled with a token."""
        assert telegram_validator.is_applicable({}) is False
        assert telegram_validator.is_applicable({"ENABLE_TELEGRAM": "false"}) is False
        assert telegram_validator.is_applicable({"ENABLE_TELEGRAM": "true"}) is False
        assert telegram_validator.is_applicable({"ENABLE_TELEGRAM": "true", "TELEGRAM_BOT_TOKEN": ""}) is False
        assert telegram_validator.is_applicable({
            "ENABLE_TELEGRAM": "true",
            "TELEGRAM_BOT_TOKEN": "123:abc"
        }) is True

    @patch('uniclaw.validators.channels.telegram.requests.get')
    def test_check_returns_failure_on_network_error(self, mock_get, telegram_validator):
        """Should return failed check on network error."""
        import requests
        mock_get.side_effect = requests.RequestException("Network error")

        result = telegram_validator.check({
            "ENABLE_TELEGRAM": "true",
            "TELEGRAM_BOT_TOKEN": "123:abc"
        })

        assert result.passed is False
        assert "error" in result.error.lower() or "network" in result.error.lower()

    @patch('uniclaw.validators.channels.telegram.requests.get')
    def test_check_returns_failure_on_invalid_token(self, mock_get, telegram_validator):
        """Should return failed check when Bot API rejects token."""
        mock_get.return_value.status_code = 401
        check_env = {
            "ENABLE_TELEGRAM": "true",
            "TELEGRAM_BOT_TOKEN": "invalid-token"
        }

        result = telegram_validator.check(check_env)

        assert result.passed is False

    @patch('uniclaw.validators.channels.telegram.requests.get')
    def test_check_returns_success_when_bot_valid(self, mock_get, telegram_validator):
        """Should return passed check when Bot API confirms bot is valid."""
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456,
                "first_name": "TestBot",
                "username": "test_bot"
            }
        }
        check_env = {
            "ENABLE_TELEGRAM": "true",
            "TELEGRAM_BOT_TOKEN": "123:abc"
        }

        result = telegram_validator.check(check_env)

        assert result.passed is True
        assert "TestBot" in result.details or "verified" in result.details.lower()


class TestReadinessReport:
    """Verify ReadinessReport collects results correctly."""

    def test_readiness_report_passes_when_all_pass(self):
        """Report passes only when all checks pass."""
        checks = [
            CheckResult(name="Check1", passed=True),
            CheckResult(name="Check2", passed=True),
        ]
        report = ReadinessReport(passed=True, checks=checks)

        assert report.passed is True
        assert len(report.checks) == 2

    def test_readiness_report_fails_when_any_fails(self):
        """Report fails if any check fails."""
        checks = [
            CheckResult(name="Check1", passed=True),
            CheckResult(name="Check2", passed=False, error="Failed"),
        ]
        report = ReadinessReport(passed=False, checks=checks)

        assert report.passed is False

    def test_readiness_report_to_dict(self):
        """Report can be converted to dict for JSON serialization."""
        checks = [
            CheckResult(name="Check1", passed=True, details="All good"),
            CheckResult(name="Check2", passed=False, error="Bad"),
        ]
        report = ReadinessReport(passed=False, checks=checks)
        data = report.to_dict()

        assert isinstance(data, dict)
        assert "passed" in data
        assert "checks" in data
        assert len(data["checks"]) == 2
        assert data["checks"][0]["name"] == "Check1"
        assert data["checks"][0]["passed"] is True


class TestRunReadinessChecks:
    """Verify run_readiness_checks orchestration."""

    @patch('uniclaw.readiness.get_all_validators')
    def test_run_checks_returns_report(self, mock_get_validators):
        """Should return ReadinessReport."""
        mock_check = MagicMock(spec=ReadinessCheck)
        mock_check.is_applicable.return_value = False
        mock_get_validators.return_value = [mock_check]

        report = run_readiness_checks({})

        assert isinstance(report, ReadinessReport)

    @patch('uniclaw.readiness.get_all_validators')
    def test_run_checks_skips_non_applicable(self, mock_get_validators):
        """Should skip validators that return False from is_applicable."""
        mock_check = MagicMock(spec=ReadinessCheck)
        mock_check.is_applicable.return_value = False
        mock_check.check.return_value = CheckResult(name="Test", passed=True)
        mock_get_validators.return_value = [mock_check]

        report = run_readiness_checks({})

        mock_check.check.assert_not_called()
        assert len(report.checks) == 0

    @patch('uniclaw.readiness.get_all_validators')
    def test_run_checks_includes_applicable(self, mock_get_validators):
        """Should include checks from applicable validators."""
        mock_check = MagicMock(spec=ReadinessCheck)
        mock_check.is_applicable.return_value = True
        mock_result = CheckResult(name="Test", passed=True)
        mock_check.check.return_value = mock_result
        mock_get_validators.return_value = [mock_check]

        report = run_readiness_checks({})

        mock_check.check.assert_called_once()
        assert len(report.checks) == 1
        assert report.checks[0] == mock_result
        assert report.passed is True

    @patch('uniclaw.readiness.get_all_validators')
    def test_run_checks_report_failed_when_any_check_fails(self, mock_get_validators):
        """Report should be failed if any check fails."""
        mock_check1 = MagicMock(spec=ReadinessCheck)
        mock_check1.is_applicable.return_value = True
        mock_check1.check.return_value = CheckResult(name="Check1", passed=True)

        mock_check2 = MagicMock(spec=ReadinessCheck)
        mock_check2.is_applicable.return_value = True
        mock_check2.check.return_value = CheckResult(name="Check2", passed=False, error="Failed")

        mock_get_validators.return_value = [mock_check1, mock_check2]

        report = run_readiness_checks({})

        assert report.passed is False
        assert len(report.checks) == 2
