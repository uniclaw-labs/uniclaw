"""Unit tests for the strict plaintext-secret readiness validator."""

from uniclaw.readiness import get_all_validators
from uniclaw.secret_resolver import known_secret_env_names
from uniclaw.validators.security import get_security_validators
from uniclaw.validators.security.plaintext_secrets import PlaintextSecretsCheck


class TestKnownSecretEnvNames:
    def test_includes_provider_and_oauth_secrets(self):
        names = known_secret_env_names()
        assert "KIA_PASSWORD" in names
        assert "OAUTH_JWT_SECRET" in names
        assert "OAUTH_ZEROCLAW_CLIENT_SECRET" in names
        assert "VEHICLE_API_TOKEN" in names

    def test_all_names_uppercase(self):
        names = known_secret_env_names()
        assert names
        assert all(n == n.upper() for n in names)

    def test_excludes_non_secret_fields(self):
        names = known_secret_env_names()
        # Fields without an _encrypted twin are not secrets.
        assert "BMW_REGION" not in names
        assert "OAUTH_TOKEN_EXPIRY_SECONDS" not in names


class TestPlaintextSecretsCheck:
    def test_not_applicable_for_empty_env(self):
        check = PlaintextSecretsCheck()
        assert check.is_applicable({}) is False

    def test_clean_env_passes(self):
        check = PlaintextSecretsCheck()
        result = check.check({})
        assert result.passed is True

    def test_applicable_when_plaintext_secret_present(self):
        check = PlaintextSecretsCheck()
        assert check.is_applicable({"KIA_PASSWORD": "hunter2"}) is True

    def test_fails_when_plaintext_secret_present(self):
        check = PlaintextSecretsCheck()
        result = check.check({"KIA_PASSWORD": "hunter2"})
        assert result.passed is False
        assert "1 plaintext secret" in result.error
        assert "KIA_PASSWORD" in result.details

    def test_never_reports_secret_value(self):
        check = PlaintextSecretsCheck()
        result = check.check({"KIA_PASSWORD": "hunter2", "OAUTH_JWT_SECRET": "topsecret"})
        combined = f"{result.error} {result.details}"
        assert "hunter2" not in combined
        assert "topsecret" not in combined

    def test_reports_all_offending_names_sorted(self):
        check = PlaintextSecretsCheck()
        result = check.check({"OAUTH_JWT_SECRET": "x", "KIA_PASSWORD": "y"})
        assert result.details == "Plaintext env vars: KIA_PASSWORD, OAUTH_JWT_SECRET"
        assert "2 plaintext secret" in result.error

    def test_whitespace_value_treated_as_absent(self):
        check = PlaintextSecretsCheck()
        assert check.is_applicable({"KIA_PASSWORD": "   "}) is False

    def test_encrypted_form_is_not_flagged(self):
        check = PlaintextSecretsCheck()
        env = {"KIA_PASSWORD_ENCRYPTED": "gAAAA-cipher"}
        assert check.is_applicable(env) is False
        assert check.check(env).passed is True


class TestSecurityValidatorDiscovery:
    def test_get_security_validators_includes_plaintext_check(self):
        validators = get_security_validators()
        # Auto-discovery loads modules under a separate spec, so compare by
        # class name rather than identity.
        assert any(type(v).__name__ == "PlaintextSecretsCheck" for v in validators)

    def test_get_all_validators_includes_security(self):
        validators = get_all_validators()
        assert any(type(v).__name__ == "PlaintextSecretsCheck" for v in validators)
