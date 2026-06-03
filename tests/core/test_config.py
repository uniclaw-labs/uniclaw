"""Tests for config getter methods (plain, encrypted, missing, special)."""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from uniclaw.config import Settings

# =========================================================================
# Helpers
# =========================================================================


def _make_settings(**overrides) -> Settings:
    """Create a Settings instance with no .env file and sensible defaults."""
    defaults = {"vehicle_api_token": "tok", "_env_file": None}
    defaults.update(overrides)
    return Settings(**defaults)


# =========================================================================
# Plain value getters
# =========================================================================


class TestConfigGettersPlain:
    """Config getter methods return plain values when the plain field is set."""

    @pytest.mark.parametrize(
        "getter,field,value",
        [
            ("get_bmw_password", "bmw_password", "bmw-pass-123"),
            ("get_tesla_access_token", "tesla_access_token", "tesla-tok-abc"),
            ("get_hyundai_kia_password", "hyundai_kia_password", "hk-pass"),
            ("get_hyundai_kia_pin", "hyundai_kia_pin", "1234"),
            ("get_renault_password", "renault_password", "ren-pass"),
            ("get_subaru_password", "subaru_password", "sub-pass"),
            ("get_subaru_pin", "subaru_pin", "5678"),
            ("get_volkswagen_password", "volkswagen_password", "vw-pass"),
            ("get_mazda_password", "mazda_password", "maz-pass"),
            ("get_porsche_password", "porsche_password", "por-pass"),
            ("get_skoda_password", "skoda_password", "sk-pass"),
            ("get_jlr_password", "jlr_password", "jlr-pass"),
            ("get_audi_password", "audi_password", "audi-pass"),
            ("get_audi_spin", "audi_spin", "9999"),
            ("get_ford_password", "ford_password", "ford-pass"),
            ("get_onstar_password", "onstar_password", "os-pass"),
            ("get_onstar_pin", "onstar_pin", "0000"),
            ("get_mercedes_client_secret", "mercedes_client_secret", "merc-sec"),
            ("get_mercedes_access_token", "mercedes_access_token", "merc-at"),
            ("get_mercedes_refresh_token", "mercedes_refresh_token", "merc-rt"),
            ("get_volvo_password", "volvo_password", "volvo-pass"),
            ("get_polestar_password", "polestar_password", "pol-pass"),
            ("get_toyota_password", "toyota_password", "toy-pass"),
            ("get_nissan_password", "nissan_password", "nis-pass"),
            ("get_honda_password", "honda_password", "hon-pass"),
            ("get_stellantis_password", "stellantis_password", "stel-pass"),
            ("get_stellantis_client_secret", "stellantis_client_secret", "stel-sec"),
            ("get_rivian_password", "rivian_password", "riv-pass"),
            ("get_cupra_password", "cupra_password", "cup-pass"),
            ("get_seat_password", "seat_password", "seat-pass"),
            ("get_lucid_password", "lucid_password", "luc-pass"),
            ("get_byd_password", "byd_password", "byd-pass"),
            ("get_nio_password", "nio_password", "nio-pass"),
            ("get_xpeng_password", "xpeng_password", "xp-pass"),
            (
                "get_oauth_command_router_client_secret",
                "oauth_command_router_client_secret",
                "cr-sec",
            ),
            ("get_oauth_desktop_client_secret", "oauth_desktop_client_secret", "desk-sec"),
        ],
    )
    def test_getter_returns_plain_value(self, getter, field, value):
        s = _make_settings(**{field: value})
        result = getattr(s, getter)()
        assert result == value

    def test_get_oauth_command_router_client_id_returns_plain(self):
        s = _make_settings(oauth_command_router_client_id="cmd-router-123")
        assert s.get_oauth_command_router_client_id() == "cmd-router-123"

    def test_get_oauth_command_router_client_id_returns_empty_when_missing(self):
        env = {k: v for k, v in os.environ.items() if k != "OAUTH_COMMAND_ROUTER_CLIENT_ID"}
        with patch.dict(os.environ, env, clear=True):
            s = _make_settings(oauth_command_router_client_id="")
            assert s.get_oauth_command_router_client_id() == ""

    def test_get_oauth_desktop_client_id_returns_plain(self):
        s = _make_settings(oauth_desktop_client_id="desktop-app-123")
        assert s.get_oauth_desktop_client_id() == "desktop-app-123"

    def test_get_oauth_desktop_client_id_returns_empty_when_missing(self):
        env = {k: v for k, v in os.environ.items() if k != "OAUTH_DESKTOP_CLIENT_ID"}
        with patch.dict(os.environ, env, clear=True):
            s = _make_settings(oauth_desktop_client_id="")
            assert s.get_oauth_desktop_client_id() == ""


# =========================================================================
# Encrypted value getters
# =========================================================================


class TestConfigGettersEncrypted:
    """Config getter methods decrypt when only the _encrypted field is set."""

    @pytest.mark.parametrize(
        "getter,plain_field,encrypted_field",
        [
            ("get_bmw_password", "bmw_password", "bmw_password_encrypted"),
            ("get_ford_password", "ford_password", "ford_password_encrypted"),
            ("get_rivian_password", "rivian_password", "rivian_password_encrypted"),
            ("get_xpeng_password", "xpeng_password", "xpeng_password_encrypted"),
            ("get_onstar_pin", "onstar_pin", "onstar_pin_encrypted"),
        ],
    )
    def test_getter_decrypts_encrypted_value(self, getter, plain_field, encrypted_field):
        try:
            from uniclaw.crypto import encrypt_value, generate_key
        except ImportError:
            pytest.skip("cryptography package not installed")

        with tempfile.TemporaryDirectory() as tmpdir:
            key_path = Path(tmpdir) / "encryption.key"
            key = generate_key(key_path)
            encrypted = encrypt_value("decrypted-secret", key)

            s = _make_settings(
                secrets_key_path=str(key_path),
                **{encrypted_field: encrypted},
            )
            result = getattr(s, getter)()
            assert result == "decrypted-secret"


# =========================================================================
# Missing value getters
# =========================================================================


class TestConfigGettersMissing:
    """Config getter methods return empty string when both plain and encrypted are empty."""

    @pytest.mark.parametrize(
        "getter",
        [
            "get_bmw_password",
            "get_tesla_access_token",
            "get_hyundai_kia_password",
            "get_hyundai_kia_pin",
            "get_renault_password",
            "get_subaru_password",
            "get_subaru_pin",
            "get_volkswagen_password",
            "get_mazda_password",
            "get_porsche_password",
            "get_skoda_password",
            "get_jlr_password",
            "get_audi_password",
            "get_audi_spin",
            "get_ford_password",
            "get_onstar_password",
            "get_onstar_pin",
            "get_mercedes_client_secret",
            "get_mercedes_access_token",
            "get_mercedes_refresh_token",
            "get_volvo_password",
            "get_polestar_password",
            "get_toyota_password",
            "get_nissan_password",
            "get_honda_password",
            "get_stellantis_password",
            "get_stellantis_client_secret",
            "get_rivian_password",
            "get_cupra_password",
            "get_seat_password",
            "get_lucid_password",
            "get_byd_password",
            "get_nio_password",
            "get_xpeng_password",
        ],
    )
    def test_getter_returns_empty_when_missing(self, getter):
        s = _make_settings()
        result = getattr(s, getter)()
        assert result == ""

    def test_get_oauth_command_router_client_secret_returns_empty_when_missing(self):
        env = {k: v for k, v in os.environ.items() if k != "OAUTH_COMMAND_ROUTER_CLIENT_SECRET"}
        with patch.dict(os.environ, env, clear=True):
            s = _make_settings(oauth_command_router_client_secret="")
            assert s.get_oauth_command_router_client_secret() == ""

    def test_get_oauth_desktop_client_secret_returns_empty_when_missing(self):
        env = {k: v for k, v in os.environ.items() if k != "OAUTH_DESKTOP_CLIENT_SECRET"}
        with patch.dict(os.environ, env, clear=True):
            s = _make_settings(oauth_desktop_client_secret="")
            assert s.get_oauth_desktop_client_secret() == ""


# =========================================================================
# Special-case getters
# =========================================================================


class TestConfigGettersSpecial:
    """Special-case config getters: required fields, OTP defaults, Kia getters."""

    def test_get_password_raises_when_missing(self):
        """get_password() is required=True -- must raise ValueError."""
        s = _make_settings(kia_password="", kia_password_encrypted="")
        with pytest.raises(ValueError, match="KIA_PASSWORD"):
            s.get_password()

    def test_get_password_returns_plain(self):
        s = _make_settings(kia_password="kia-pass")
        assert s.get_password() == "kia-pass"

    def test_get_vehicle_api_token_returns_empty_when_missing(self):
        """get_vehicle_api_token() is optional (OAuth2-only mode) -- returns '' when absent."""
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("VEHICLE_API_TOKEN", "VEHICLE_API_TOKEN_ENCRYPTED")
        }
        with patch.dict(os.environ, env, clear=True):
            s = _make_settings(vehicle_api_token="", vehicle_api_token_encrypted="")
            assert s.get_vehicle_api_token() == ""

    def test_get_vehicle_api_token_returns_plain(self):
        # Use model_construct to bypass pydantic-settings env var reading
        s = Settings.model_construct(
            vehicle_api_token="my-token",
            vehicle_api_token_encrypted="",
            secrets_key_path="secrets/encryption.key",
        )
        assert s.get_vehicle_api_token() == "my-token"

    def test_get_kia_username_returns_plain(self):
        s = _make_settings(kia_username="user@kia.com")
        assert s.get_kia_username() == "user@kia.com"

    def test_get_kia_username_returns_empty_when_missing(self):
        s = _make_settings(kia_username="", kia_username_encrypted="")
        assert s.get_kia_username() == ""

    def test_get_kia_vehicle_id_returns_plain(self):
        s = _make_settings(kia_vehicle_id="VID001")
        assert s.get_kia_vehicle_id() == "VID001"

    def test_get_kia_vehicle_id_returns_empty_when_missing(self):
        s = _make_settings(kia_vehicle_id="", kia_vehicle_id_encrypted="")
        assert s.get_kia_vehicle_id() == ""

    def test_get_kia_otp_notify_type_defaults_to_email(self):
        """When both plain and encrypted are empty, falls back to 'EMAIL'."""
        s = _make_settings()
        assert s.get_kia_otp_notify_type() == "EMAIL"

    def test_get_kia_otp_notify_type_returns_set_value(self):
        s = _make_settings(kia_otp_notify_type="SMS")
        assert s.get_kia_otp_notify_type() == "SMS"


class TestOAuthTokenExpiry:
    """OAUTH_TOKEN_EXPIRY_SECONDS controls access-token lifetime."""

    def test_default_is_15_minutes(self):
        s = _make_settings()
        assert s.get_oauth_token_expiry_seconds() == 900

    def test_override_is_respected(self):
        s = _make_settings(oauth_token_expiry_seconds=300)
        assert s.get_oauth_token_expiry_seconds() == 300

    def test_zero_is_rejected(self):
        s = _make_settings(oauth_token_expiry_seconds=0)
        with pytest.raises(ValueError, match="positive integer"):
            s.get_oauth_token_expiry_seconds()

    def test_negative_is_rejected(self):
        s = _make_settings(oauth_token_expiry_seconds=-1)
        with pytest.raises(ValueError, match="positive integer"):
            s.get_oauth_token_expiry_seconds()
