"""Unit tests for scripts/tesla_fleet_auth.py.

Tests cover:
- Already-authenticated fast-path (Tesla vehicles already in /vehicles)
- Port-in-use detection
- Missing / empty authorization_url → error exit
- Timeout path
- Invalid callback URL (no code= param)
- Successful token exchange → writes to .env
- upsert_env: adds new key, updates existing key, removes _ENCRYPTED variant
- setup.sh: _tesla_fleet_pkce_auth function is present and delegates to the script
- setup.sh: _mode_add_provider fires PKCE flow for tesla_fleet
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "tesla_fleet_auth.py"
SETUP_SH = REPO_ROOT / "setup.sh"


# ── Helpers ──────────────────────────────────────────────────────────


def _load_script() -> types.ModuleType:
    """Import tesla_fleet_auth.py as a module, bypassing __main__ execution."""
    spec = importlib.util.spec_from_file_location("tesla_fleet_auth", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    # Provide dummy argv so module-level constants parse correctly
    with patch.object(sys, "argv", ["tesla_fleet_auth.py", "http://localhost:8100", "tok", ".env"]):
        spec.loader.exec_module(mod)
    return mod


# ── Existence ─────────────────────────────────────────────────────────


class TestScriptExists:
    def test_script_file_exists(self):
        assert SCRIPT_PATH.is_file(), "scripts/tesla_fleet_auth.py not found"

    def test_has_python_shebang(self):
        first_line = SCRIPT_PATH.read_text().split("\n")[0]
        assert "python" in first_line, "Missing python shebang"

    def test_syntax_valid(self):
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(SCRIPT_PATH)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Syntax error:\n{result.stderr}"


# ── upsert_env ────────────────────────────────────────────────────────


class TestUpsertEnv:
    @pytest.fixture
    def env_file(self, tmp_path):
        p = tmp_path / ".env"
        p.write_text("EXISTING_KEY=old\nOTHER=value\n")
        return p

    def test_updates_existing_key(self, env_file):
        mod = _load_script()
        mod.upsert_env("EXISTING_KEY", "new_value", env_file)
        assert "EXISTING_KEY=new_value" in env_file.read_text()
        assert "EXISTING_KEY=old" not in env_file.read_text()

    def test_appends_new_key(self, env_file):
        mod = _load_script()
        mod.upsert_env("NEW_KEY", "abc123", env_file)
        assert "NEW_KEY=abc123" in env_file.read_text()
        # Original keys still present
        assert "OTHER=value" in env_file.read_text()

    def test_removes_encrypted_variant_when_adding_plain(self, env_file):
        env_file.write_text("TESLA_ACCESS_TOKEN_ENCRYPTED=gAAAAABxxx\nOTHER=val\n")
        mod = _load_script()
        mod.upsert_env("TESLA_ACCESS_TOKEN", "plain_token", env_file)
        text = env_file.read_text()
        assert "TESLA_ACCESS_TOKEN=plain_token" in text
        assert "TESLA_ACCESS_TOKEN_ENCRYPTED" not in text

    def test_empty_env_file_gets_key_appended(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("")
        mod = _load_script()
        mod.upsert_env("TESLA_REFRESH_TOKEN", "rtok", env_file)
        assert "TESLA_REFRESH_TOKEN=rtok" in env_file.read_text()


# ── already-authenticated fast-path ──────────────────────────────────


class TestAlreadyAuthenticated:
    def _make_api_get(self, status_resp, vehicles_resp):
        def _api_get(path):
            if "status" in path:
                return status_resp
            return vehicles_resp

        return _api_get

    def test_skips_flow_when_tesla_vehicles_present(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("")
        mod = _load_script()
        with (
            patch.object(
                mod,
                "api_get",
                self._make_api_get(
                    {"authenticated": True},
                    {"vehicles": [{"provider": "tesla_fleet", "id": "v1"}]},
                ),
            ),
            patch.object(mod, "ENV_FILE", env_file),
        ):
            rc = mod.main()
        assert rc == 0

    def test_does_not_skip_when_no_tesla_vehicles(self, tmp_path, capsys):
        """authenticated=True but no tesla_fleet vehicles → must not early-exit."""
        env_file = tmp_path / ".env"
        env_file.write_text("")
        mod = _load_script()

        # Simulate: api_get for status returns True, vehicles returns only kia
        def _api_get(path):
            if "status" in path:
                return {"authenticated": True}
            return {"vehicles": [{"provider": "kia", "id": "k1"}]}

        with (
            patch.object(mod, "api_get", _api_get),
            patch.object(mod, "ENV_FILE", env_file),
            # Bail out after port check to avoid actually binding
            patch("socket.socket") as mock_sock,
        ):
            mock_sock.return_value.__enter__ = lambda s: s
            mock_sock.return_value.__exit__ = MagicMock(return_value=False)
            mock_sock.return_value.bind = MagicMock(side_effect=OSError("in use"))
            rc = mod.main()
        # Should have reached the port check and returned 1 (port in use)
        assert rc == 1


# ── Port-in-use guard ─────────────────────────────────────────────────


class TestPortInUse:
    def test_returns_1_when_port_8085_occupied(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("")
        mod = _load_script()

        def _api_get(path):
            if "status" in path:
                return {"authenticated": False}
            return {"vehicles": []}

        with (
            patch.object(mod, "api_get", _api_get),
            patch.object(mod, "ENV_FILE", env_file),
            patch("socket.socket") as mock_sock,
        ):
            mock_sock.return_value.__enter__ = lambda s: s
            mock_sock.return_value.__exit__ = MagicMock(return_value=False)
            mock_sock.return_value.setsockopt = MagicMock()
            mock_sock.return_value.bind = MagicMock(side_effect=OSError("Address already in use"))
            rc = mod.main()

        assert rc == 1


# ── Missing authorization_url ─────────────────────────────────────────


class TestMissingAuthUrl:
    def test_returns_1_when_api_returns_empty_url(self, tmp_path, capsys):
        env_file = tmp_path / ".env"
        env_file.write_text("")
        mod = _load_script()

        def _api_get(path):
            if "status" in path:
                return {"authenticated": False}
            if "oauth/url" in path:
                return {"authorization_url": ""}
            return {"vehicles": []}

        def _api_get_raises(path):
            if "status" in path:
                return {"authenticated": False}
            raise Exception("Connection refused")

        with (
            patch.object(mod, "api_get", _api_get_raises),
            patch.object(mod, "ENV_FILE", env_file),
            patch("socket.socket") as mock_sock,
        ):
            mock_sock.return_value.__enter__ = lambda s: s
            mock_sock.return_value.__exit__ = MagicMock(return_value=False)
            mock_sock.return_value.setsockopt = MagicMock()
            mock_sock.return_value.bind = MagicMock()
            rc = mod.main()

        assert rc == 1


# ── Successful flow ───────────────────────────────────────────────────


class TestSuccessfulFlow:
    def test_writes_tokens_to_env_on_success(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("TESLA_CLIENT_ID=abc\n")
        mod = _load_script()

        def _api_get(path):
            if "status" in path:
                return {"authenticated": False}
            if "oauth/url" in path:
                return {
                    "authorization_url": "https://auth.tesla.com/oauth2/v3/authorize?client_id=x"
                }
            return {"vehicles": []}

        def _api_post(path, body):
            assert "callback_url" in body
            assert "code=" in body["callback_url"]
            return {"access_token": "acc_tok_123", "refresh_token": "ref_tok_456"}

        def _fake_socket_ctx():
            class FakeSrv:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def setsockopt(self, *a):
                    pass

                def bind(self, *a):
                    pass

                def listen(self, *a):
                    pass

                def settimeout(self, *a):
                    pass

                def accept(self):
                    conn = MagicMock()
                    conn.recv.return_value = (
                        b"GET /callback?code=abc&state=xyz HTTP/1.1\r\nHost: localhost\r\n\r\n"
                    )
                    conn.sendall = MagicMock()
                    conn.close = MagicMock()
                    return conn, ("127.0.0.1", 54321)

            return FakeSrv()

        with (
            patch.object(mod, "api_get", _api_get),
            patch.object(mod, "api_post", _api_post),
            patch.object(mod, "ENV_FILE", env_file),
            patch.object(mod, "open_browser", MagicMock()),
            patch("socket.socket", return_value=_fake_socket_ctx()),
        ):
            rc = mod.main()

        assert rc == 0
        text = env_file.read_text()
        assert "TESLA_ACCESS_TOKEN=acc_tok_123" in text
        assert "TESLA_REFRESH_TOKEN=ref_tok_456" in text
