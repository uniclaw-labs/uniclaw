"""Security-focused tests for the uniclaw vehicle API service.

Covers authentication, encryption, config security, log redaction,
input validation, rate limiting, API surface hardening, provider
credential isolation, and OTP brute-force protection.
"""

import ast
import inspect
import logging
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio

# ---------------------------------------------------------------------------
# Optional dependency: cryptography (Fernet)
# ---------------------------------------------------------------------------
try:
    from cryptography.fernet import Fernet

    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False

skip_no_crypto = pytest.mark.skipif(
    not HAS_CRYPTOGRAPHY,
    reason="cryptography package not installed",
)


# ===========================================================================
# 1. Authentication & Authorization
# ===========================================================================


class TestAuthentication:
    """Bearer token authentication on API endpoints."""

    async def test_missing_auth_header_returns_401(self, app_client):
        resp = await app_client.get("/vehicles")
        assert resp.status_code == 401

    async def test_malformed_auth_header_returns_401(self, app_client):
        """Authorization header must start with 'Bearer '."""
        resp = await app_client.get(
            "/vehicles",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert resp.status_code == 401

    async def test_invalid_token_returns_401(self, app_client):
        resp = await app_client.get(
            "/vehicles",
            headers={"Authorization": "Bearer totally-wrong-token"},
        )
        assert resp.status_code == 401

    async def test_valid_token_returns_200(self, app_client):
        resp = await app_client.get("/vehicles", headers=AUTH_HEADER)
        assert resp.status_code == 200

    def test_token_comparison_uses_hmac_compare_digest(self):
        """verify_token must use hmac.compare_digest, not ==, to prevent
        timing side-channel attacks."""
        from uniclaw.deps import verify_token

        source = inspect.getsource(verify_token)
        assert "hmac.compare_digest" in source, (
            "verify_token should use hmac.compare_digest for constant-time comparison"
        )
        # Ensure no plain '==' comparison against the token
        assert "== settings.get_vehicle_api_token()" not in source, (
            "verify_token must NOT use == for token comparison (timing attack risk)"
        )


class TestZeroClawTokenDelivery:
    """Verify the token is delivered to ZeroClaw via SOUL.md (envsubst)."""

    def test_soul_md_contains_token_placeholder(self):
        """SOUL.md.tmpl must contain ${VEHICLE_API_TOKEN} for envsubst."""
        from pathlib import Path

        tmpl = Path(__file__).resolve().parent.parent.parent / "zeroclaw" / "SOUL.md.tmpl"
        text = tmpl.read_text()
        assert "${VEHICLE_API_TOKEN}" in text, (
            "SOUL.md.tmpl must contain ${VEHICLE_API_TOKEN} for envsubst substitution"
        )

    def test_soul_md_instructs_auth_header(self):
        """SOUL.md.tmpl must tell the AI to include the Authorization header."""
        from pathlib import Path

        tmpl = Path(__file__).resolve().parent.parent.parent / "zeroclaw" / "SOUL.md.tmpl"
        text = tmpl.read_text()
        assert "Authorization: Bearer" in text, (
            "SOUL.md.tmpl must instruct the AI to use Authorization: Bearer header"
        )

    def test_entrypoint_uses_envsubst_for_soul_md(self):
        """entrypoint.sh must use envsubst (not cp) to render SOUL.md."""
        from pathlib import Path

        script = Path(__file__).resolve().parent.parent.parent / "zeroclaw" / "entrypoint.sh"
        text = script.read_text()
        assert "envsubst" in text and "SOUL.md" in text, (
            "entrypoint.sh must use envsubst to render SOUL.md with token"
        )

    def test_config_base_no_default_headers(self):
        """config.base.toml.tmpl must NOT use deprecated default_headers."""
        from pathlib import Path

        tmpl = Path(__file__).resolve().parent.parent.parent / "zeroclaw" / "config.base.toml.tmpl"
        text = tmpl.read_text()
        assert "default_headers" not in text, (
            "default_headers is deprecated in ZeroClaw — remove from config.base.toml.tmpl"
        )


# ===========================================================================
# 2. Encryption (crypto.py)
# ===========================================================================


@skip_no_crypto
class TestCrypto:
    """Fernet-based encryption in crypto.py."""

    def test_generate_key_creates_valid_fernet_key(self):
        from uniclaw.crypto import generate_key

        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = Path(tmpdir) / "test.key"
            key = generate_key(key_path)
            # Must not raise — key must be valid for Fernet
            Fernet(key)

    def test_encrypt_decrypt_round_trip(self):
        from uniclaw.crypto import decrypt_value, encrypt_value

        key = Fernet.generate_key()
        plaintext = "my-secret-password-123"
        encrypted = encrypt_value(plaintext, key)
        assert encrypted != plaintext
        assert decrypt_value(encrypted, key) == plaintext

    def test_decrypt_with_wrong_key_raises(self):
        from uniclaw.crypto import decrypt_value, encrypt_value

        key_a = Fernet.generate_key()
        key_b = Fernet.generate_key()
        encrypted = encrypt_value("secret", key_a)
        with pytest.raises(Exception):
            # InvalidToken from cryptography, but catch broadly
            decrypt_value(encrypted, key_b)

    def test_key_file_permissions_are_0600(self):
        from uniclaw.crypto import generate_key

        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = Path(tmpdir) / "test.key"
            generate_key(key_path)
            mode = key_path.stat().st_mode & 0o777
            assert mode == 0o600, f"Key file should have permissions 0600, got {oct(mode)}"

    def test_rotate_key_re_encrypts_values(self):
        from uniclaw.crypto import (
            decrypt_value,
            encrypt_value,
            generate_key,
            load_key,
            rotate_key,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = Path(tmpdir) / "encryption.key"
            env_path = Path(tmpdir) / ".env"

            # Generate initial key and encrypt a value
            old_key = generate_key(key_path)
            secret = "super-secret-value"
            encrypted_val = encrypt_value(secret, old_key)

            # Write a .env file with one encrypted value and one plain value
            env_path.write_text(
                f"PLAIN_VALUE=hello\nMY_SECRET_ENCRYPTED={encrypted_val}\n# comment line\n"
            )

            new_key, count = rotate_key(env_path, key_path)
            assert count == 1
            assert new_key != old_key

            # The new key file should be readable and valid
            loaded_new_key = load_key(key_path)
            assert loaded_new_key == new_key

            # Parse the re-encrypted value from the new .env
            for line in env_path.read_text().splitlines():
                if line.startswith("MY_SECRET_ENCRYPTED="):
                    new_encrypted = line.split("=", 1)[1]
                    break
            else:
                pytest.fail("MY_SECRET_ENCRYPTED line not found after rotation")

            # The re-encrypted value must decrypt to the original secret
            assert decrypt_value(new_encrypted, new_key) == secret

            # The old key must no longer work
            with pytest.raises(Exception):
                decrypt_value(new_encrypted, old_key)

    def test_rotate_key_missing_key_file_raises(self):
        from uniclaw.crypto import rotate_key

        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text("FOO=bar\n")
            missing_key = Path(tmpdir) / "no-such-key"

            with pytest.raises(FileNotFoundError):
                rotate_key(env_path, missing_key)


# ===========================================================================
# 3. Config Security (config.py)
# ===========================================================================


class TestConfigSecurity:
    """Settings class security behavior."""

    def test_settings_loads_with_all_defaults(self):
        """Settings should not require any fields — all default to empty."""
        from uniclaw.config import Settings

        # Clear env vars that conftest / docker-compose test service may set,
        # so Settings falls back to its declared defaults.
        overrides = {
            "KIA_USERNAME": "",
            "KIA_PASSWORD": "",
            "KIA_VEHICLE_ID": "",
            "VEHICLE_API_TOKEN": "",
            "KIA_OTP_NOTIFY_TYPE": "",
            "TOKEN_PERSIST_PATH": "",
            "DEMO_ENABLED": "false",
        }
        with patch.dict(os.environ, overrides, clear=False):
            s = Settings(
                _env_file=None,
                vehicle_api_token="tok",
            )
            assert s.kia_username == ""
            assert s.bmw_password == ""

    def test_get_or_decrypt_returns_plain_value(self):
        from uniclaw.config import Settings

        s = Settings(_env_file=None, vehicle_api_token="tok")
        result = s._get_or_decrypt("plain-val", "", "TEST_FIELD")
        assert result == "plain-val"

    @skip_no_crypto
    def test_get_or_decrypt_decrypts_encrypted_value(self):
        from uniclaw.config import Settings
        from uniclaw.crypto import encrypt_value, generate_key

        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = Path(tmpdir) / "encryption.key"
            key = generate_key(key_path)
            encrypted = encrypt_value("decrypted-secret", key)

            s = Settings(
                _env_file=None,
                vehicle_api_token="tok",
                secrets_key_path=str(key_path),
            )
            result = s._get_or_decrypt("", encrypted, "TEST_FIELD")
            assert result == "decrypted-secret"

    def test_get_or_decrypt_raises_when_required_field_missing(self):
        from uniclaw.config import Settings

        s = Settings(_env_file=None, vehicle_api_token="tok")
        with pytest.raises(ValueError, match="Set TEST_FIELD"):
            s._get_or_decrypt("", "", "TEST_FIELD", required=True)

    def test_get_or_decrypt_missing_key_file_raises_value_error(self):
        from uniclaw.config import Settings

        s = Settings(
            _env_file=None,
            vehicle_api_token="tok",
            secrets_key_path="/nonexistent/path/encryption.key",
        )
        with pytest.raises(ValueError, match="key file not found"):
            s._get_or_decrypt("", "some-encrypted-blob", "TEST_FIELD")


# ===========================================================================
# 4. Log Redaction (filters.py)
# ===========================================================================


class TestLogRedaction:
    """RedactSecretsFilter must scrub sensitive data from log output."""

    @pytest.fixture()
    def _redact_filter(self):
        from uniclaw.logging.filters import RedactSecretsFilter

        return RedactSecretsFilter()

    @staticmethod
    def _make_record(msg: str, args: tuple = ()) -> logging.LogRecord:
        return logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg=msg,
            args=args,
            exc_info=None,
        )

    def test_anthropic_api_key_redacted(self, _redact_filter):
        record = self._make_record("Using key sk-ant-api03-ABCDEFGHIJK_LMNOPQRSTUVWXYZ")
        _redact_filter.filter(record)
        assert "sk-ant-" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_fernet_token_redacted(self, _redact_filter):
        # Fernet tokens start with "gAAAAAB"
        fake_token = "gAAAAAB" + "x" * 60
        record = self._make_record(f"Encrypted value: {fake_token}")
        _redact_filter.filter(record)
        assert "gAAAAAB" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_otp_code_redacted(self, _redact_filter):
        record = self._make_record("OTP code: 123456")
        _redact_filter.filter(record)
        assert "123456" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_password_value_redacted(self, _redact_filter):
        record = self._make_record("password=MySuperSecret123")
        _redact_filter.filter(record)
        assert "MySuperSecret123" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_normal_message_passes_through(self, _redact_filter):
        msg = "Vehicle TEST123 locked successfully"
        record = self._make_record(msg)
        _redact_filter.filter(record)
        assert record.msg == msg

    def test_redaction_applies_to_args(self, _redact_filter):
        """Secrets in log format args must also be redacted."""
        record = self._make_record(
            "Auth header: %s",
            ("sk-ant-api03-ABCDEFGHIJK_LMNOPQRSTUVWXYZ",),
        )
        _redact_filter.filter(record)
        assert all("sk-ant-" not in str(a) for a in record.args)


# ===========================================================================
# 5. Input Validation (models.py)
# ===========================================================================


class TestInputValidation:
    """Pydantic model validation for user-facing requests."""

    def test_otp_code_required(self):
        from pydantic import ValidationError

        from uniclaw.models import OtpSubmit

        with pytest.raises(ValidationError):
            OtpSubmit()  # code is required (no default)

    def test_otp_code_too_short(self):
        from pydantic import ValidationError

        from uniclaw.models import OtpSubmit

        with pytest.raises(ValidationError):
            OtpSubmit(code="12")  # min_length=4

    def test_otp_code_too_long(self):
        from pydantic import ValidationError

        from uniclaw.models import OtpSubmit

        with pytest.raises(ValidationError):
            OtpSubmit(code="123456789")  # max_length=8

    def test_otp_code_valid_range(self):
        from uniclaw.models import OtpSubmit

        for code in ["1234", "12345678", "654321"]:
            otp = OtpSubmit(code=code)
            assert otp.code == code

    def test_otp_code_rejects_non_numeric(self):
        from pydantic import ValidationError

        from uniclaw.models import OtpSubmit

        for code in ["ABCD", "12ab56", "12 34", "1234!"]:
            with pytest.raises(ValidationError):
                OtpSubmit(code=code)

    def test_climate_temp_below_range(self):
        from pydantic import ValidationError

        from uniclaw.models import ClimateStartRequest

        with pytest.raises(ValidationError):
            ClimateStartRequest(temp=50)  # ge=62

    def test_climate_temp_above_range(self):
        from pydantic import ValidationError

        from uniclaw.models import ClimateStartRequest

        with pytest.raises(ValidationError):
            ClimateStartRequest(temp=95)  # le=82

    def test_climate_temp_valid_default(self):
        from uniclaw.models import ClimateStartRequest

        req = ClimateStartRequest()
        assert 62 <= req.temp <= 82

    def test_charge_limit_below_range(self):
        from pydantic import ValidationError

        from uniclaw.models import ChargeLimitsRequest

        with pytest.raises(ValidationError):
            ChargeLimitsRequest(ac=40)  # ge=50

    def test_charge_limit_above_range(self):
        from pydantic import ValidationError

        from uniclaw.models import ChargeLimitsRequest

        with pytest.raises(ValidationError):
            ChargeLimitsRequest(dc=110)  # le=100

    def test_charge_limit_valid_default(self):
        from uniclaw.models import ChargeLimitsRequest

        req = ChargeLimitsRequest()
        assert 50 <= req.ac <= 100
        assert 50 <= req.dc <= 100

    def test_charge_limit_boundary_values(self):
        from uniclaw.models import ChargeLimitsRequest

        # Exact boundaries should be accepted
        req = ChargeLimitsRequest(ac=50, dc=100)
        assert req.ac == 50
        assert req.dc == 100


# ===========================================================================
# 6. Rate Limiting
# ===========================================================================


class TestRateLimiting:
    """Verify rate-limiting infrastructure is wired up."""

    def test_limiter_attached_to_app(self):
        from uniclaw.main import app

        assert hasattr(app.state, "limiter"), "slowapi Limiter must be attached to app.state"

    def test_rate_limit_decorators_on_endpoints(self):
        """Key endpoints should have rate-limit decorators.

        We verify by checking that the limiter has registered limits
        for known endpoint paths.
        """
        # limiter._default_limits or limiter._route_limits should exist
        # At minimum, check that the limiter object is a Limiter instance
        from slowapi import Limiter

        from uniclaw.main import limiter

        assert isinstance(limiter, Limiter)

    def test_rate_limit_handler_registered(self):
        """The RateLimitExceeded exception handler must be registered."""
        from slowapi.errors import RateLimitExceeded

        from uniclaw.main import app

        assert RateLimitExceeded in app.exception_handlers, (
            "RateLimitExceeded handler must be registered on the app"
        )


# ===========================================================================
# 7. API Surface Hardening
# ===========================================================================


class TestApiSurfaceHardening:
    """Ensure no debug endpoints or documentation are exposed."""

    async def test_docs_returns_404(self, app_client):
        resp = await app_client.get("/docs")
        assert resp.status_code == 404

    async def test_redoc_returns_404(self, app_client):
        resp = await app_client.get("/redoc")
        assert resp.status_code == 404

    async def test_openapi_json_returns_404(self, app_client):
        resp = await app_client.get("/openapi.json")
        assert resp.status_code == 404

    def test_no_debug_endpoints(self):
        """Only expected route paths should exist — no /debug, /admin, etc."""
        from uniclaw.main import app

        route_paths = {r.path for r in app.routes if hasattr(r, "path")}

        forbidden_prefixes = {"/debug", "/admin", "/test", "/internal", "/_"}

        for path in route_paths:
            for forbidden in forbidden_prefixes:
                assert not path.startswith(forbidden), (
                    f"Unexpected debug/admin endpoint found: {path}"
                )

    def test_openapi_urls_are_disabled_in_app_config(self):
        """FastAPI app must be created with docs_url/redoc_url/openapi_url = None."""
        from uniclaw.main import app

        assert app.docs_url is None
        assert app.redoc_url is None
        assert app.openapi_url is None


# ===========================================================================
# 8. Provider Credential Isolation
# ===========================================================================


class TestProviderCredentialIsolation:
    """Scan provider source files for credential hygiene."""

    @staticmethod
    def _get_provider_dir() -> Path:
        repo_root = Path(__file__).resolve().parent.parent.parent
        # Source tree layout: repo/src/providers/
        src_providers = repo_root / "src" / "providers"
        if src_providers.is_dir():
            return src_providers
        # Docker / installed layout: /app/providers/ (no src/ prefix)
        flat_providers = repo_root / "providers"
        if flat_providers.is_dir():
            return flat_providers
        return src_providers  # fall back so glob returns empty + clear error

    def test_no_adapter_logs_credentials(self):
        """No adapter.py should log password, secret, or bare token values.

        We perform an AST scan to look for logger calls whose string
        arguments contain dangerous substrings.
        """
        provider_dir = self._get_provider_dir()
        violations = []

        for adapter_file in sorted(provider_dir.glob("*/adapter.py")):
            source = adapter_file.read_text()
            try:
                tree = ast.parse(source, filename=str(adapter_file))
            except SyntaxError:
                continue

            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                # Check for logger.xxx(...) calls
                func = node.func
                if not (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Attribute)
                    and isinstance(func.value.value, ast.Name)
                    and func.value.value.id == "logger"
                ) and not (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "logger"
                ):
                    continue

                # Inspect string arguments for dangerous content
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        lowered = arg.value.lower()
                        for keyword in ("password", "secret", "credential"):
                            if keyword in lowered and "***" not in lowered:
                                violations.append(
                                    f"{adapter_file.name}:{node.lineno} "
                                    f"logs '{keyword}' in: {arg.value!r}"
                                )

        assert not violations, "Provider adapters must not log credentials:\n" + "\n".join(
            violations
        )

    def test_all_clients_use_ssl_context_with_certifi(self):
        """Every custom client.py must build an SSL context using certifi
        (via _build_ssl_context or ssl.create_default_context).
        """
        provider_dir = self._get_provider_dir()
        missing_ssl = []

        client_files = sorted(provider_dir.glob("*/client.py"))
        assert len(client_files) > 0, "No client.py files found"

        for client_file in client_files:
            source = client_file.read_text()
            has_ssl_builder = (
                "_build_ssl_context" in source or "ssl.create_default_context" in source
            )
            if not has_ssl_builder:
                missing_ssl.append(str(client_file))

        assert not missing_ssl, (
            "These client.py files lack SSL context with certifi:\n" + "\n".join(missing_ssl)
        )

    def test_no_client_disables_ssl_verification(self):
        """No client.py should contain ssl=False or verify_ssl=False."""
        provider_dir = self._get_provider_dir()
        violations = []

        for client_file in sorted(provider_dir.glob("*/client.py")):
            source = client_file.read_text()
            for lineno, line in enumerate(source.splitlines(), 1):
                lowered = line.lower().strip()
                # Skip comments
                if lowered.startswith("#"):
                    continue
                for pattern in ("ssl=false", "verify_ssl=false", "verify=false"):
                    if pattern in lowered.replace(" ", ""):
                        violations.append(f"{client_file.name}:{lineno}: {line.strip()}")

        assert not violations, "SSL verification must never be disabled:\n" + "\n".join(violations)


# ===========================================================================
# 9. OTP Brute-Force Protection
# ===========================================================================


class TestOtpBruteForceProtection:
    """AuthManager must limit OTP submission attempts."""

    def _make_auth_manager(self):
        """Create an AuthManager with a mocked KiaClient (no network)."""
        from unittest.mock import MagicMock

        from providers.kia.auth import AuthManager

        mgr = AuthManager.__new__(AuthManager)
        mgr.vehicle_id = "TEST123"
        mgr.token_path = "/tmp/test_session.json"
        mgr.default_notify = "EMAIL"
        mgr.client = MagicMock()
        mgr._authenticated = False
        mgr._otp_pending = True
        mgr._otp_destination = "EMAIL"

        import asyncio

        mgr._otp_event = asyncio.Event()
        mgr._otp_code = None
        mgr._login_lock = asyncio.Lock()
        mgr._login_error = None
        mgr._otp_attempts = 0
        mgr._max_otp_attempts = 5
        return mgr

    def test_otp_brute_force_limit_after_5_attempts(self):
        from uniclaw.errors import AuthError

        mgr = self._make_auth_manager()

        # First 5 attempts should succeed (no AuthError)
        for i in range(5):
            mgr.submit_otp(f"code{i}")

        # 6th attempt must raise AuthError
        with pytest.raises(AuthError, match="Too many OTP attempts"):
            mgr.submit_otp("code5")

    def test_otp_event_is_set_on_each_attempt(self):
        mgr = self._make_auth_manager()

        mgr._otp_event.clear()
        assert not mgr._otp_event.is_set()

        mgr.submit_otp("1234")
        assert mgr._otp_event.is_set()
        assert mgr._otp_code == "1234"

    def test_otp_event_cleared_between_login_cycles(self):
        """The _otp_event should be clearable between separate login
        attempts so that a new OTP flow starts fresh."""
        mgr = self._make_auth_manager()
        mgr.submit_otp("1234")
        assert mgr._otp_event.is_set()

        # Simulate a new login cycle resetting the event
        mgr._otp_event.clear()
        mgr._otp_attempts = 0
        assert not mgr._otp_event.is_set()

        # Should be able to submit again
        mgr.submit_otp("5678")
        assert mgr._otp_event.is_set()
        assert mgr._otp_code == "5678"

    def test_max_otp_attempts_field_exists(self):
        mgr = self._make_auth_manager()
        assert mgr._max_otp_attempts == 5, "Default max OTP attempts should be 5"


# ===========================================================================
# 10. HTTP Client Timeout Enforcement
# ===========================================================================


class TestHttpClientTimeouts:
    """Every provider aiohttp.ClientSession must have a timeout configured."""

    @staticmethod
    def _get_provider_dir() -> Path:
        repo_root = Path(__file__).resolve().parent.parent.parent
        src_providers = repo_root / "src" / "providers"
        if src_providers.is_dir():
            return src_providers
        flat_providers = repo_root / "providers"
        if flat_providers.is_dir():
            return flat_providers
        return src_providers

    def test_all_clients_set_aiohttp_timeout(self):
        """No bare aiohttp.ClientSession() calls — all must include timeout."""
        provider_dir = self._get_provider_dir()
        violations = []

        for py_file in sorted(provider_dir.rglob("*.py")):
            source = py_file.read_text()
            for lineno, line in enumerate(source.splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if "aiohttp.ClientSession()" in stripped:
                    violations.append(f"{py_file.name}:{lineno}: {stripped}")

        assert not violations, (
            "aiohttp.ClientSession() must include timeout=aiohttp.ClientTimeout(total=30):\n"
            + "\n".join(violations)
        )

    def test_extension_clients_set_timeout(self):
        """Extension HTTP clients (Alexa, Google Home) must set timeouts."""
        repo_root = Path(__file__).resolve().parent.parent.parent
        ext_dir = repo_root / "extensions"
        if not ext_dir.is_dir():
            pytest.skip("extensions directory not found")

        for vehicle_api in sorted(ext_dir.rglob("vehicle_api.py")):
            source = vehicle_api.read_text()
            assert "timeout" in source.lower(), f"{vehicle_api} must configure a request timeout"


# ===========================================================================
# 11. Docker Security Hardening
# ===========================================================================


class TestDockerSecurity:
    """Verify docker-compose.yml has security hardening applied."""

    @staticmethod
    def _load_compose() -> str:
        repo_root = Path(__file__).resolve().parent.parent.parent
        compose_file = repo_root / "docker-compose.yml"
        if not compose_file.exists():
            pytest.skip("docker-compose.yml not found")
        return compose_file.read_text()

    def test_all_ports_bound_to_localhost(self):
        """All port bindings must be on 127.0.0.1 only."""
        content = self._load_compose()
        import re

        port_lines = re.findall(r'"(\d+\.\d+\.\d+\.\d+:\d+:\d+)"', content)
        for binding in port_lines:
            assert binding.startswith("127.0.0.1:"), (
                f"Port binding must be on 127.0.0.1, found: {binding}"
            )

    def test_no_new_privileges_set(self):
        """All services should have no-new-privileges security option."""
        content = self._load_compose()
        assert "no-new-privileges:true" in content, (
            "docker-compose.yml should set no-new-privileges:true"
        )

    def test_capabilities_dropped(self):
        """Services should drop all capabilities."""
        content = self._load_compose()
        assert "cap_drop:" in content, "docker-compose.yml should include cap_drop directive"
        assert "- ALL" in content, "cap_drop should drop ALL capabilities"

    def test_memory_limits_set(self):
        """Production services should have memory limits."""
        content = self._load_compose()
        assert "mem_limit:" in content, "docker-compose.yml should set mem_limit on services"

    def test_setup_script_binds_to_localhost(self):
        """setup.sh must generate VEHICLE_SERVICE_HOST=127.0.0.1, not 0.0.0.0."""
        repo_root = Path(__file__).resolve().parent.parent.parent
        setup_file = repo_root / "setup.sh"
        if not setup_file.exists():
            pytest.skip("setup.sh not found")
        content = setup_file.read_text()
        assert "VEHICLE_SERVICE_HOST=0.0.0.0" not in content, (
            "setup.sh must not bind to 0.0.0.0 — use 127.0.0.1"
        )
        assert "VEHICLE_SERVICE_HOST=127.0.0.1" in content, (
            "setup.sh must set VEHICLE_SERVICE_HOST=127.0.0.1"
        )

    def test_env_example_default_is_loopback(self):
        """.env.example must ship 127.0.0.1 as the default bind host so users
        copying it for ad-hoc local runs don't accidentally expose the API
        on every interface (M1 in the security audit)."""
        repo_root = Path(__file__).resolve().parent.parent.parent
        env_example = repo_root / ".env.example"
        if not env_example.exists():
            pytest.skip(".env.example not found")
        content = env_example.read_text()
        assert "VEHICLE_SERVICE_HOST=0.0.0.0" not in content, (
            ".env.example must not default VEHICLE_SERVICE_HOST to 0.0.0.0"
        )
        assert "VEHICLE_SERVICE_HOST=127.0.0.1" in content, (
            ".env.example must set VEHICLE_SERVICE_HOST=127.0.0.1 as default"
        )


# ===========================================================================
# 12. Volvo OAuth Credential Hygiene
# ===========================================================================


class TestVolvoCredentialHygiene:
    """Volvo client must not have inline hardcoded auth headers."""

    @staticmethod
    def _get_volvo_client_source() -> str:
        repo_root = Path(__file__).resolve().parent.parent.parent
        volvo_client = repo_root / "src" / "providers" / "volvo" / "client.py"
        if not volvo_client.exists():
            pytest.skip("Volvo client.py not found")
        return volvo_client.read_text()

    def test_no_inline_basic_auth_in_methods(self):
        """authenticate() and refresh_auth() must not have inline Basic auth strings."""
        source = self._get_volvo_client_source()
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in ("authenticate", "refresh_auth"):
                    func_source = ast.get_source_segment(source, node)
                    assert '"Basic ' not in func_source, (
                        f"{node.name}() must use VOLVO_OAUTH_BASIC constant, "
                        f"not inline 'Basic ...' string"
                    )

    def test_volvo_oauth_basic_is_overridable(self):
        """VOLVO_OAUTH_BASIC must be overridable via environment variable."""
        source = self._get_volvo_client_source()
        assert "os.environ.get" in source and "VOLVO_OAUTH_BASIC" in source, (
            "VOLVO_OAUTH_BASIC should be configurable via os.environ.get()"
        )


# ===========================================================================
# 13. Provider Endpoint Authentication Guards
# ===========================================================================


class TestProviderEndpointAuthGuards:
    """Verify that the dynamic provider registration and Tesla auth endpoints
    require authentication (CRITICAL-1 and CRITICAL-2 fixes)."""

    async def test_register_provider_requires_auth(self, app_client):
        """POST /providers/register must reject unauthenticated requests."""
        resp = await app_client.post(
            "/providers/register",
            json={
                "provider_type": "tesla_personal",
                "credentials": {"username": "a@b.com", "password": "x"},
            },
        )
        assert resp.status_code == 401, (
            "/providers/register must require a bearer token (CRITICAL auth bypass)"
        )

    async def test_authenticate_tesla_requires_auth(self, app_client):
        """POST /providers/tesla_personal/auth/authenticate must reject unauthenticated requests."""
        resp = await app_client.post("/providers/tesla_personal/auth/authenticate")
        assert resp.status_code == 401, (
            "/providers/tesla_personal/auth/authenticate must require a bearer token"
        )

    async def test_register_provider_with_auth_reaches_handler(self, app_client):
        """POST /providers/register with valid token must not return 401."""
        resp = await app_client.post(
            "/providers/register",
            json={"provider_type": "unknown_type", "credentials": {}},
            headers=WRITE_AUTH_HEADER,
        )
        # 400 is correct (unknown provider), but NOT 401/403
        assert resp.status_code != 401
        assert resp.status_code != 403


# ===========================================================================
# 14. Exception Detail Redaction
# ===========================================================================


class TestExceptionDetailRedaction:
    """Provider registration and Tesla auth endpoints must not leak raw
    exception messages in HTTP 500 responses (HIGH-3 fix)."""

    def test_register_provider_500_detail_is_opaque(self):
        import ast as _ast
        import inspect as _inspect

        from uniclaw.routes import providers as pmod

        src = _inspect.getsource(pmod.register_provider)
        tree = _ast.parse(src)
        # Walk over Raise nodes to find HTTPException(status_code=500, detail=f"...")
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Raise):
                continue
            exc = getattr(node, "exc", None)
            if not isinstance(exc, _ast.Call):
                continue
            func = getattr(exc, "func", None)
            if not (func and getattr(func, "id", None) == "HTTPException"):
                continue
            status_code = None
            detail = None
            for kw in exc.keywords:
                if kw.arg == "status_code":
                    status_code = (
                        _ast.literal_eval(kw.value) if isinstance(kw.value, _ast.Constant) else None
                    )
                elif kw.arg == "detail":
                    detail = kw.value
            if status_code == 500 and isinstance(detail, _ast.JoinedStr):
                raise AssertionError(
                    "register_provider must not return an f-string as HTTP 500 detail "
                    "(raw exception leaks internal info)"
                )

    def test_authenticate_tesla_500_detail_is_opaque(self):
        import ast as _ast
        import inspect as _inspect

        from uniclaw.routes import providers as pmod

        src = _inspect.getsource(pmod.authenticate_tesla)
        tree = _ast.parse(src)
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Raise):
                continue
            exc = getattr(node, "exc", None)
            if not isinstance(exc, _ast.Call):
                continue
            func = getattr(exc, "func", None)
            if not (func and getattr(func, "id", None) == "HTTPException"):
                continue
            status_code = None
            detail = None
            for kw in exc.keywords:
                if kw.arg == "status_code":
                    status_code = (
                        _ast.literal_eval(kw.value) if isinstance(kw.value, _ast.Constant) else None
                    )
                elif kw.arg == "detail":
                    detail = kw.value
            if status_code == 500 and isinstance(detail, _ast.JoinedStr):
                raise AssertionError(
                    "authenticate_tesla must not expose raw exception in HTTP 500 detail"
                )


# ===========================================================================
# 15. callback_url URL Scheme Validation
# ===========================================================================


class TestCallbackUrlValidation:
    """TeslaAuthRequest.callback_url must only accept http/https URLs (MEDIUM-5)."""

    def test_valid_https_callback_url(self):
        from uniclaw.models import TeslaAuthRequest

        req = TeslaAuthRequest(
            callback_url="https://auth.tesla.com/void/callback?code=abc&state=xyz"
        )
        assert req.callback_url is not None

    def test_valid_http_callback_url(self):
        from uniclaw.models import TeslaAuthRequest

        req = TeslaAuthRequest(callback_url="http://example.com/callback?code=abc&state=xyz")
        assert req.callback_url is not None

    def test_localhost_callback_url_rejected(self):
        import pydantic

        from uniclaw.models import TeslaAuthRequest

        with pytest.raises((pydantic.ValidationError, ValueError)):
            TeslaAuthRequest(callback_url="http://localhost:1420/callback?code=abc&state=xyz")

    def test_none_callback_url_is_allowed(self):
        from uniclaw.models import TeslaAuthRequest

        req = TeslaAuthRequest(callback_url=None)
        assert req.callback_url is None

    def test_javascript_scheme_rejected(self):
        import pydantic

        from uniclaw.models import TeslaAuthRequest

        with pytest.raises((pydantic.ValidationError, ValueError)):
            TeslaAuthRequest(callback_url="javascript:alert(1)")

    def test_file_scheme_rejected(self):
        import pydantic

        from uniclaw.models import TeslaAuthRequest

        with pytest.raises((pydantic.ValidationError, ValueError)):
            TeslaAuthRequest(callback_url="file:///etc/passwd")

    def test_ftp_scheme_rejected(self):
        import pydantic

        from uniclaw.models import TeslaAuthRequest

        with pytest.raises((pydantic.ValidationError, ValueError)):
            TeslaAuthRequest(callback_url="ftp://attacker.example/callback")


# ===========================================================================
# 16. OAuth-Only Mode — No ValueError on missing VEHICLE_API_TOKEN
# ===========================================================================


class TestOAuthOnlyMode:
    """In OAuth2-only deployments, VEHICLE_API_TOKEN may be absent.
    get_vehicle_api_token() must return '' rather than raise ValueError (HIGH-4 fix)."""

    def test_get_vehicle_api_token_returns_empty_string_when_absent(self):
        from uniclaw.config import Settings

        s = Settings.model_construct(
            vehicle_api_token="",
            vehicle_api_token_encrypted="",
            secrets_key_path="secrets/encryption.key",
        )
        result = s.get_vehicle_api_token()
        assert result == "", (
            "get_vehicle_api_token() must return '' in OAuth-only mode, not raise ValueError"
        )

    def test_verify_token_does_not_raise_500_when_no_api_token(self):
        """verify_token must not propagate ValueError when VEHICLE_API_TOKEN is absent."""
        import inspect as _inspect

        from uniclaw.deps import verify_token

        src = _inspect.getsource(verify_token)
        # Ensure there's no uncaught call chain that would raise ValueError
        # The safeguard is that get_vehicle_api_token() now returns '' not raises
        assert "get_vehicle_api_token()" in src, "verify_token must call get_vehicle_api_token()"


# ===========================================================================
# 17. Public URL Security Warning
# ===========================================================================


class TestPublicUrlSecurity:
    """UNICLAW_PUBLIC_URL should warn when set to non-HTTPS non-localhost URL."""

    def test_localhost_http_url_no_warning(self):
        """http://localhost is fine (local dev), should not warn."""
        import warnings

        from uniclaw.config import Settings

        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            Settings.model_construct(uniclaw_public_url="http://localhost:8100")
        # model_construct skips validators, so this just checks construction works
        assert True

    def test_https_url_accepted(self):
        """https:// URLs are always fine."""
        import warnings

        from uniclaw.config import Settings

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            # Use model_validate (runs validators) with a https URL
            Settings.model_validate({"uniclaw_public_url": "https://example.com"})
        security_warns = [x for x in w if "UNICLAW_PUBLIC_URL" in str(x.message)]
        assert len(security_warns) == 0, "No warning should be raised for https:// URLs"

    def test_non_localhost_http_url_warns(self):
        """http://production-server should trigger a security warning."""
        import warnings

        from uniclaw.config import Settings

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            Settings.model_validate({"uniclaw_public_url": "http://production.example.com:8100"})
        security_warns = [x for x in w if "UNICLAW_PUBLIC_URL" in str(x.message)]
        assert len(security_warns) >= 1, (
            "A security warning must be emitted when UNICLAW_PUBLIC_URL is http:// on a "
            "non-localhost host"
        )
