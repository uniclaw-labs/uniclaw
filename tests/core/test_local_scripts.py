"""Tests for local-mode helper scripts.

Covers unit-testable pure functions in:
  - scripts/telegram_fallback.py
  - scripts/channel_suppression_monitor.py

Network calls and file I/O are either mocked or exercised against
temporary directories — no real API calls are made.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"


# ─────────────────────────────────────────────────────────────────────
# Module loading helpers
# ─────────────────────────────────────────────────────────────────────


def _load_script(name: str, env: dict[str, str] | None = None) -> types.ModuleType:
    """Load a script from scripts/ as a module with optional env overrides."""
    path = SCRIPTS_DIR / name
    spec = importlib.util.spec_from_file_location(f"_local_scripts_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    overrides = env or {}
    with patch.dict(os.environ, overrides, clear=False):
        spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module


@pytest.fixture(scope="module")
def tg() -> types.ModuleType:
    """telegram_fallback loaded with neutral env (no real tokens)."""
    return _load_script(
        "telegram_fallback.py",
        {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_ALLOWED_USER": ""},
    )


@pytest.fixture(scope="module")
def csm() -> types.ModuleType:
    """channel_suppression_monitor loaded with neutral env."""
    return _load_script("channel_suppression_monitor.py", {"UNICLAW_DEPLOY_MODE": "local"})


# ═════════════════════════════════════════════════════════════════════
# telegram_fallback.py
# ═════════════════════════════════════════════════════════════════════


class TestLoadEnvVars:
    def test_parses_key_value_pairs(self, tg, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("FOO=bar\nBAZ=qux\n")
        with patch.object(tg, "ENV_FILE", env_file):
            result = tg._load_env_vars()
        assert result["FOO"] == "bar"
        assert result["BAZ"] == "qux"

    def test_skips_comments_and_empty_lines(self, tg, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("# comment\n\nFOO=bar\n")
        with patch.object(tg, "ENV_FILE", env_file):
            result = tg._load_env_vars()
        assert result == {"FOO": "bar"}

    def test_returns_empty_dict_when_file_missing(self, tg, tmp_path):
        with patch.object(tg, "ENV_FILE", tmp_path / "nonexistent.env"):
            result = tg._load_env_vars()
        assert result == {}

    def test_handles_equals_sign_in_value(self, tg, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("TOKEN=abc==\n")
        with patch.object(tg, "ENV_FILE", env_file):
            result = tg._load_env_vars()
        assert result["TOKEN"] == "abc=="


class TestDecryptSecret:
    def test_returns_empty_for_empty_input(self, tg):
        assert tg._decrypt_secret("") == ""

    def test_returns_empty_when_cryptography_unavailable(self, tg):
        with patch.dict(sys.modules, {"cryptography.fernet": None}):
            assert tg._decrypt_secret("anything") == ""

    def test_decrypts_valid_token(self, tg, tmp_path):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        token = Fernet(key).encrypt(b"secret-value").decode()
        key_file = tmp_path / "encryption.key"
        key_file.write_bytes(key)
        with patch.object(tg, "SECRETS_KEY_PATH", key_file):
            result = tg._decrypt_secret(token)
        assert result == "secret-value"

    def test_returns_empty_for_bad_token(self, tg, tmp_path):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        key_file = tmp_path / "encryption.key"
        key_file.write_bytes(key)
        with patch.object(tg, "SECRETS_KEY_PATH", key_file):
            result = tg._decrypt_secret("not-a-valid-fernet-token")
        assert result == ""


class TestResolveSecret:
    def test_uses_plain_value_first(self, tg):
        result = tg._resolve_secret("MY_KEY", {"MY_KEY": "plain", "MY_KEY_ENCRYPTED": "enc"})
        assert result == "plain"

    def test_falls_back_to_encrypted(self, tg, tmp_path):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        token = Fernet(key).encrypt(b"decrypted").decode()
        key_file = tmp_path / "encryption.key"
        key_file.write_bytes(key)
        with patch.object(tg, "SECRETS_KEY_PATH", key_file):
            result = tg._resolve_secret("MY_KEY", {"MY_KEY_ENCRYPTED": token})
        assert result == "decrypted"

    def test_falls_back_to_environ(self, tg):
        with patch.dict(os.environ, {"MY_KEY": "from-env"}):
            result = tg._resolve_secret("MY_KEY", {})
        assert result == "from-env"

    def test_returns_empty_when_nothing_available(self, tg):
        result = tg._resolve_secret("NONEXISTENT_KEY_XYZ", {})
        assert result == ""


class TestVehicleId:
    def test_extracts_id_field(self, tg):
        assert tg._vehicle_id({"id": "v1"}) == "v1"

    def test_falls_back_to_vehicle_id_field(self, tg):
        assert tg._vehicle_id({"vehicle_id": "v2"}) == "v2"

    def test_falls_back_to_vehicleIdentifier(self, tg):
        assert tg._vehicle_id({"vehicleIdentifier": "v3"}) == "v3"

    def test_falls_back_to_vin(self, tg):
        assert tg._vehicle_id({"vin": "VIN123"}) == "VIN123"

    def test_prefers_id_over_others(self, tg):
        assert tg._vehicle_id({"id": "a", "vin": "b"}) == "a"

    def test_returns_none_when_empty(self, tg):
        assert tg._vehicle_id({}) is None


class TestVehicleRows:
    def test_list_of_dicts(self, tg):
        rows = [{"id": "a"}, {"id": "b"}]
        assert tg._vehicle_rows(rows) == rows

    def test_list_of_strings_becomes_dicts(self, tg):
        result = tg._vehicle_rows(["v1", "v2"])
        assert result == [{"id": "v1"}, {"id": "v2"}]

    def test_dict_with_vehicles_key(self, tg):
        rows = [{"id": "a"}]
        assert tg._vehicle_rows({"vehicles": rows}) == rows

    def test_dict_with_items_key(self, tg):
        rows = [{"id": "b"}]
        assert tg._vehicle_rows({"items": rows}) == rows

    def test_dict_with_data_key(self, tg):
        rows = [{"id": "c"}]
        assert tg._vehicle_rows({"data": rows}) == rows

    def test_empty_input(self, tg):
        assert tg._vehicle_rows([]) == []
        assert tg._vehicle_rows({}) == []


class TestMatchRow:
    @pytest.fixture
    def rows(self):
        return [
            {"id": "kia_1", "provider": "kia", "name": "My Kia", "model": "EV9"},
            {"id": "tesla_1", "provider": "tesla", "name": "Tesla", "model": "Model 3"},
        ]

    def test_select_by_index_one_based(self, tg, rows):
        assert tg._match_row(rows, "1") == rows[0]
        assert tg._match_row(rows, "2") == rows[1]

    def test_select_by_provider_name(self, tg, rows):
        assert tg._match_row(rows, "kia") == rows[0]
        assert tg._match_row(rows, "tesla") == rows[1]

    def test_select_by_vehicle_id(self, tg, rows):
        assert tg._match_row(rows, "kia_1") == rows[0]

    def test_select_by_name(self, tg, rows):
        assert tg._match_row(rows, "my kia") == rows[0]

    def test_out_of_range_index_returns_none(self, tg, rows):
        assert tg._match_row(rows, "5") is None

    def test_empty_selector_returns_none(self, tg, rows):
        assert tg._match_row(rows, "") is None
        assert tg._match_row(rows, None) is None  # type: ignore[arg-type]

    def test_no_match_returns_none(self, tg, rows):
        assert tg._match_row(rows, "bmw") is None


class TestIsStatusCommand:
    def test_plain_status(self, tg):
        assert tg._is_status_command("status")

    def test_aliases(self, tg):
        for cmd in ("detail", "details", "info", "state"):
            assert tg._is_status_command(cmd), f"'{cmd}' should be a status command"

    def test_prefixed_status(self, tg):
        assert tg._is_status_command("status kia")

    def test_non_status(self, tg):
        assert not tg._is_status_command("lock")
        assert not tg._is_status_command("help")
        assert not tg._is_status_command("")


class TestActionFromMessage:
    @pytest.mark.parametrize(
        "text,expected_suffix",
        [
            ("lock", "/lock"),
            ("lock car", "/lock"),
            ("secure", "/lock"),
            ("unlock", "/unlock"),
            ("unlock car", "/unlock"),
            ("refresh", "/refresh"),
            ("sync", "/refresh"),
            ("update", "/refresh"),
            ("start charging", "/charge/start"),
            ("charge on", "/charge/start"),
            ("stop charging", "/charge/stop"),
            ("charge off", "/charge/stop"),
            ("start climate", "/climate/start"),
            ("climate on", "/climate/start"),
            ("stop climate", "/climate/stop"),
            ("climate off", "/climate/stop"),
        ],
    )
    def test_known_commands(self, tg, text, expected_suffix):
        result = tg._action_from_message(text)
        assert result is not None
        _method, suffix, _ = result
        assert suffix == expected_suffix

    def test_unknown_command_returns_none(self, tg):
        assert tg._action_from_message("status") is None
        assert tg._action_from_message("help") is None
        assert tg._action_from_message("") is None

    def test_lock_uses_post_method(self, tg):
        method, _, _ = tg._action_from_message("lock")
        assert method == "POST"

    def test_climate_start_includes_defaults(self, tg):
        _, _, body = tg._action_from_message("start climate")
        assert isinstance(body, dict)
        assert "temp" in body


class TestFormatHelpers:
    def test_fmt_miles_integer(self, tg):
        assert tg._fmt_miles(100) == "100"
        assert tg._fmt_miles(1234) == "1,234"

    def test_fmt_miles_float(self, tg):
        assert tg._fmt_miles(99.7) == "100"

    def test_fmt_miles_none(self, tg):
        assert tg._fmt_miles(None) == "0"

    def test_fmt_num_two_decimal(self, tg):
        assert tg._fmt_num(3.14159) == "3.14"
        assert tg._fmt_num(0) == "0.00"

    def test_fmt_num_none(self, tg):
        assert tg._fmt_num(None) == "0.00"

    def test_fmt_charge_eta_hours(self, tg):
        result = tg._fmt_charge_eta(120)
        assert "hr" in result
        assert "2" in result

    def test_fmt_charge_eta_minutes(self, tg):
        result = tg._fmt_charge_eta(45)
        assert "45" in result
        assert "min" in result

    def test_fmt_charge_eta_zero(self, tg):
        assert tg._fmt_charge_eta(0) == ""
        assert tg._fmt_charge_eta(-5) == ""

    def test_fmt_charge_eta_none(self, tg):
        assert tg._fmt_charge_eta(None) == ""


class TestIsPowerwallRow:
    def test_detects_by_model(self, tg):
        assert tg._is_powerwall_row({"model": "Powerwall 3", "id": "xyz"})

    def test_detects_by_model_case_insensitive(self, tg):
        assert tg._is_powerwall_row({"model": "POWERWALL", "id": "xyz"})

    def test_detects_by_id_prefix(self, tg):
        assert tg._is_powerwall_row({"id": "tesla_pw_abc", "model": ""})

    def test_false_for_normal_vehicles(self, tg):
        assert not tg._is_powerwall_row({"id": "kia_1", "model": "EV9"})
        assert not tg._is_powerwall_row({})


class TestHelpText:
    def test_includes_core_commands(self, tg):
        text = tg._help_text()
        for cmd in ("status", "lock", "unlock", "refresh"):
            assert cmd in text

    def test_lists_vehicles_when_multiple(self, tg):
        rows = [{"id": "v1", "provider": "kia"}, {"id": "v2", "provider": "tesla"}]
        text = tg._help_text(rows)
        assert "kia" in text.lower()
        assert "tesla" in text.lower()

    def test_omits_vehicle_list_when_single(self, tg):
        rows = [{"id": "v1", "provider": "kia"}]
        text = tg._help_text(rows)
        # Single vehicle shouldn't show a selection list
        assert "1." not in text


class TestMainGuard:
    def test_main_function_exists(self, tg):
        assert callable(getattr(tg, "main", None))

    def test_main_returns_zero_when_deploy_mode_not_local(self, tg):
        with patch.object(tg, "DEPLOY_MODE", "docker"):
            assert tg.main() == 0

    def test_main_returns_zero_when_no_bot_token(self, tg):
        with (
            patch.object(tg, "DEPLOY_MODE", "local"),
            patch.object(tg, "TELEGRAM_BOT_TOKEN", ""),
            patch.object(tg, "TELEGRAM_CHAT_ID", ""),
        ):
            assert tg.main() == 0


# ═════════════════════════════════════════════════════════════════════
# channel_suppression_monitor.py
# ═════════════════════════════════════════════════════════════════════


class TestReadJson:
    def test_reads_valid_json(self, csm, tmp_path):
        f = tmp_path / "data.json"
        f.write_text('{"key": "value"}')
        assert csm._read_json(f, {}) == {"key": "value"}

    def test_returns_default_on_missing_file(self, csm, tmp_path):
        assert csm._read_json(tmp_path / "missing.json", {"d": 1}) == {"d": 1}

    def test_returns_default_on_invalid_json(self, csm, tmp_path):
        f = tmp_path / "bad.json"
        f.write_text("not json {{{")
        assert csm._read_json(f, []) == []


class TestWriteJson:
    def test_writes_json_file(self, csm, tmp_path):
        out = tmp_path / "out.json"
        csm._write_json(out, {"a": 1})
        assert json.loads(out.read_text()) == {"a": 1}

    def test_creates_parent_directories(self, csm, tmp_path):
        out = tmp_path / "nested" / "dir" / "out.json"
        csm._write_json(out, [1, 2, 3])
        assert out.exists()
        assert json.loads(out.read_text()) == [1, 2, 3]

    def test_silently_handles_write_error(self, csm, tmp_path):
        # Should not raise even on permission error
        out = tmp_path / "out.json"
        with patch("builtins.open", side_effect=PermissionError("denied")):
            csm._write_json(out, {"x": 1})  # must not raise


class TestDetectChannel:
    @pytest.mark.parametrize(
        "filename,expected",
        [
            ("telegram_12345_session.jsonl", "telegram"),
            ("discord_GUILD_user.jsonl", "discord"),
            ("whatsapp_15551234567_abc.jsonl", "whatsapp"),
            ("slack_U123_session.jsonl", "slack"),
            ("matrix_room_user.jsonl", "matrix"),
        ],
    )
    def test_extracts_channel_from_filename(self, csm, filename, expected):
        assert csm._detect_channel(filename) == expected

    def test_strips_whitespace(self, csm):
        assert csm._detect_channel("  telegram_123.jsonl") == "telegram"

    def test_unknown_format_returns_unknown(self, csm):
        assert csm._detect_channel("") == "unknown"


class TestSuppressionMainGuard:
    def test_main_function_exists(self, csm):
        assert callable(getattr(csm, "main", None))

    def test_main_returns_zero_when_deploy_mode_not_local(self, csm):
        with patch.object(csm, "DEPLOY_MODE", "docker"):
            assert csm.main() == 0
