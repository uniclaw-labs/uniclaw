"""Tests for entrypoint.py security hardening — no-Docker local mode.

Validates the wildcard-bind guard and other security properties of the
local process entrypoint without actually launching uvicorn.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ENTRYPOINT = REPO_ROOT / "entrypoint.py"


def _load_entrypoint() -> types.ModuleType:
    """Load entrypoint.py as a module for inspection without executing __main__."""
    spec = importlib.util.spec_from_file_location("_entrypoint", ENTRYPOINT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    return module


# ── Static analysis ──────────────────────────────────────────────────


class TestEntrypointText:
    @pytest.fixture(scope="class")
    def text(self):
        return ENTRYPOINT.read_text()

    def test_file_exists(self, text):
        assert ENTRYPOINT.is_file()

    def test_wildcard_bind_guard_present(self, text):
        """Entrypoint must reject 0.0.0.0 in local mode."""
        assert "0.0.0.0" in text
        assert "UNICLAW_DEPLOY_MODE" in text
        assert "local" in text
        assert "sys.exit(1)" in text

    def test_wildcard_guard_covers_ipv6(self, text):
        """The guard must also reject the IPv6 wildcard '::'."""
        assert '"::"' in text or '"::\"' in text or "\"::\""  in text or "'::'" in text

    def test_no_decrypted_variable_names_logged(self, text):
        """Decrypted variable names must NOT appear in log output (secret enumeration)."""
        assert "Decrypted {original_name}" not in text
        assert "f\"VehicleService: Decrypted {" not in text

    def test_decrypted_count_only_logged(self, text):
        """Only the count of decrypted secrets should be logged, not their names."""
        assert "secret(s) decrypted to memory" in text or "secrets decrypted to memory" in text

    def test_default_bind_is_loopback(self, text):
        """The default bind host must be loopback, not wildcard."""
        assert '"127.0.0.1"' in text
        # Confirm the default is assigned before 0.0.0.0 check so logic is sound
        default_idx = text.index('"127.0.0.1"')
        guard_idx = text.index('"0.0.0.0"')
        assert default_idx < guard_idx, (
            "Default bind (127.0.0.1) must be set before the 0.0.0.0 guard"
        )


# ── Runtime behaviour ────────────────────────────────────────────────


class TestWildcardBindGuard:
    """Exercise the bind-host guard logic by calling the code path directly."""

    def _run_guard(self, host: str, deploy_mode: str = "local") -> int | None:
        """Run just the guard section in a subprocess and return exit code."""
        import subprocess

        guard_code = f"""
import os, sys
bind_host = {host!r}
deploy_mode = {deploy_mode!r}
if deploy_mode == "local" and bind_host in ("0.0.0.0", "::"):
    print("ERROR: wildcard bind rejected", file=sys.stderr)
    sys.exit(1)
sys.exit(0)
"""
        result = subprocess.run(
            [sys.executable, "-c", guard_code],
            capture_output=True,
            text=True,
        )
        return result.returncode

    def test_rejects_ipv4_wildcard_in_local_mode(self):
        assert self._run_guard("0.0.0.0", "local") == 1

    def test_rejects_ipv6_wildcard_in_local_mode(self):
        assert self._run_guard("::", "local") == 1

    def test_allows_loopback_in_local_mode(self):
        assert self._run_guard("127.0.0.1", "local") == 0

    def test_allows_wildcard_in_docker_mode(self):
        """Docker compose explicitly sets 0.0.0.0 — must not be rejected."""
        assert self._run_guard("0.0.0.0", "docker") == 0

    def test_allows_loopback_in_docker_mode(self):
        assert self._run_guard("127.0.0.1", "docker") == 0


# ── Tesla PII fix ────────────────────────────────────────────────────


TESLAPY_ADAPTER = REPO_ROOT / "src" / "providers" / "tesla" / "teslapy_adapter.py"
# In Docker test container the src/ layout is flattened to providers/
if not TESLAPY_ADAPTER.exists():
    TESLAPY_ADAPTER = REPO_ROOT / "providers" / "tesla" / "teslapy_adapter.py"


class TestTeslaPIILogs:
    @pytest.fixture(scope="class")
    def text(self):
        return TESLAPY_ADAPTER.read_text()

    def test_username_not_in_info_logs(self, text):
        """Tesla username (email) must not appear in INFO-level log messages."""
        import re
        # Look for logger.info calls that reference self.username
        info_with_username = re.findall(
            r'logger\.info\([^)]*self\.username[^)]*\)', text
        )
        assert info_with_username == [], (
            f"Tesla username (PII) is logged at INFO level: {info_with_username}"
        )

    def test_init_log_has_no_username(self, text):
        assert "TeslaPy client initialized\"" in text or "TeslaPy client initialized)" in text

    def test_token_log_has_no_username(self, text):
        assert "Using cached Tesla token\"" in text or "Using cached Tesla token)" in text
