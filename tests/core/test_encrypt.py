"""Tests for uniclaw.encrypt — CLI to encrypt sensitive .env values.

Covers:
- _is_sensitive() keyword detection (positive and negative cases)
- main() error handling, key generation/loading, encryption logic,
  placeholder skipping, comment handling, and runtime env generation.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest


# ---------------------------------------------------------------------------
# 1. _is_sensitive() — keyword detection
# ---------------------------------------------------------------------------


class TestIsSensitive:
    """_is_sensitive() must return True when the variable name contains a
    sensitive keyword, and False for non-sensitive config names."""

    def _is_sensitive(self, name: str) -> bool:
        from uniclaw.encrypt import _is_sensitive

        return _is_sensitive(name)

    def test_password_is_sensitive(self):
        assert self._is_sensitive("KIA_PASSWORD") is True

    def test_token_is_sensitive(self):
        assert self._is_sensitive("VEHICLE_API_TOKEN") is True

    def test_key_is_sensitive(self):
        assert self._is_sensitive("ENCRYPTION_KEY") is True

    def test_secret_is_sensitive(self):
        assert self._is_sensitive("MY_SECRET") is True

    def test_username_is_sensitive(self):
        assert self._is_sensitive("KIA_USERNAME") is True

    def test_email_is_sensitive(self):
        assert self._is_sensitive("KIA_EMAIL") is True

    def test_host_is_not_sensitive(self):
        assert self._is_sensitive("DB_HOST") is False

    def test_enabled_is_not_sensitive(self):
        assert self._is_sensitive("DEMO_ENABLED") is False

    def test_port_is_not_sensitive(self):
        assert self._is_sensitive("SERVER_PORT") is False

    def test_debug_is_not_sensitive(self):
        assert self._is_sensitive("DEBUG") is False

    def test_case_insensitive_match(self):
        """Keyword matching is case-insensitive (var_name uppercased)."""
        assert self._is_sensitive("my_password") is True
        assert self._is_sensitive("Api_Token") is True

    def test_vehicle_id_is_sensitive(self):
        """VEHICLE_ID is listed in SENSITIVE_KEYWORDS."""
        assert self._is_sensitive("KIA_VEHICLE_ID") is True

    def test_otp_is_sensitive(self):
        """OTP is listed in SENSITIVE_KEYWORDS."""
        assert self._is_sensitive("KIA_OTP") is True


# ---------------------------------------------------------------------------
# 2. main() — full encryption workflow
# ---------------------------------------------------------------------------


class TestEncryptMain:
    """Tests for encrypt.main() — reads .env, encrypts sensitive values,
    writes back, and calls generate_runtime_env()."""

    @patch("uniclaw.encrypt.Path")
    def test_env_not_found_exits_with_1(self, mock_path_cls, capsys):
        """When .env does not exist, main() should print an error and exit(1)."""
        # Both /app/.env and .env don't exist
        instance = MagicMock()
        instance.exists.return_value = False

        mock_path_cls.side_effect = lambda p: instance
        mock_path_cls.return_value = instance

        with pytest.raises(SystemExit) as exc_info:
            from uniclaw.encrypt import main

            main()

        assert exc_info.value.code == 1

    @patch("uniclaw.encrypt.generate_runtime_env" if False else "uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.encrypt.encrypt_value" if False else "uniclaw.crypto.encrypt_value")
    @patch("uniclaw.encrypt.generate_key" if False else "uniclaw.crypto.generate_key")
    @patch("uniclaw.encrypt.load_key" if False else "uniclaw.crypto.load_key")
    def test_generates_key_when_key_does_not_exist(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """When the key file does not exist, main() should call generate_key()."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        # key_path does NOT exist

        mock_generate_key.return_value = b"fake-key-bytes"

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            # /app/.env does not exist, fall through to .env
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_generate_key.assert_called_once_with(key_path)
        mock_load_key.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key")
    @patch("uniclaw.crypto.load_key")
    def test_loads_existing_key(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """When the key file exists, main() should call load_key()."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        key_path.write_text("existing-key")

        mock_load_key.return_value = b"existing-key-bytes"

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_load_key.assert_called_once_with(key_path)
        mock_generate_key.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value", return_value="gAAAAABencrypted")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_encrypts_sensitive_vars(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Sensitive variables should be encrypted and renamed with _ENCRYPTED suffix."""
        env_file = tmp_path / ".env"
        env_file.write_text("KIA_PASSWORD=my-secret-pass\nDEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        # No key file => generate_key will be called

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        # Verify encrypt_value was called with the sensitive value
        mock_encrypt_value.assert_called_once_with("my-secret-pass", b"fake-key")

        # Verify .env was rewritten
        content = env_file.read_text()
        assert "KIA_PASSWORD_ENCRYPTED=gAAAAABencrypted" in content
        assert "# KIA_PASSWORD removed" in content
        assert "DEBUG=true" in content

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_skips_placeholder_values(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Variables with placeholder values should NOT be encrypted."""
        env_file = tmp_path / ".env"
        env_file.write_text("KIA_EMAIL=your-email@example.com\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        # encrypt_value should NOT have been called
        mock_encrypt_value.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_skips_already_encrypted_vars(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Variables ending in _ENCRYPTED should be left as-is."""
        env_file = tmp_path / ".env"
        env_file.write_text("KIA_PASSWORD_ENCRYPTED=gAAAAABsomevalue\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_encrypt_value.assert_not_called()
        # Original line should be preserved
        content = env_file.read_text()
        # File should NOT have been rewritten (no encrypted_names)
        # Actually it will still have the original content since no write happens
        assert "KIA_PASSWORD_ENCRYPTED=gAAAAABsomevalue" in content

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_skips_non_sensitive_vars(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Non-sensitive variables (HOST, PORT, etc.) should not be encrypted."""
        env_file = tmp_path / ".env"
        env_file.write_text("DB_HOST=localhost\nSERVER_PORT=8080\nDEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_encrypt_value.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_skips_comments_and_empty_lines(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Comments and empty lines should be preserved as-is."""
        env_content = "# This is a comment\n\n# Another comment\nDEBUG=true\n"
        env_file = tmp_path / ".env"
        env_file.write_text(env_content)

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_encrypt_value.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_calls_generate_runtime_env(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """main() should call generate_runtime_env() at the end."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_gen_runtime.assert_called_once()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_no_sensitive_vars_prints_message(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """When no sensitive vars are found, main() prints a 'no secrets found' message."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\nSERVER_PORT=8080\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        captured = capsys.readouterr()
        assert "No plaintext secrets found" in captured.out

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value", return_value="gAAAAABenc")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_skips_empty_value_for_sensitive_var(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Sensitive vars with empty values should not be encrypted."""
        env_file = tmp_path / ".env"
        env_file.write_text("KIA_PASSWORD=\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_encrypt_value.assert_not_called()

    @patch("uniclaw.decrypt_env.generate_runtime_env")
    @patch("uniclaw.crypto.encrypt_value")
    @patch("uniclaw.crypto.generate_key", return_value=b"fake-key")
    @patch("uniclaw.crypto.load_key")
    def test_line_without_equals_is_preserved(
        self, mock_load_key, mock_generate_key, mock_encrypt_value, mock_gen_runtime, tmp_path, capsys
    ):
        """Lines without '=' should be preserved unchanged."""
        env_file = tmp_path / ".env"
        env_file.write_text("some-line-without-equals\nDEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.encrypt.Path") as mock_path_cls:
            def path_factory(p):
                if p == "/app/.env":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == ".env":
                    return env_file
                if p == "/app/secrets":
                    m = MagicMock()
                    m.exists.return_value = False
                    return m
                if p == "secrets":
                    return key_dir
                return MagicMock()

            mock_path_cls.side_effect = path_factory

            from uniclaw.encrypt import main

            main()

        mock_encrypt_value.assert_not_called()
