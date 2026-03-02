"""Tests for uniclaw.decrypt_env — generate decrypted runtime.env for containers.

Covers:
- generate_runtime_env() with missing .env → exit(1)
- No encrypted vars → passthrough copy of all lines
- Encrypted vars + no key → exit(1)
- Encrypted vars + key → decrypts values and strips _ENCRYPTED suffix
- Skips "# ... removed — encrypted above" comment lines from encryption
- Creates output directory if needed
- Sets 0o600 permissions on output file
- Handles chmod OSError gracefully
- Skips empty encrypted values
- Preserves non-encrypted lines verbatim
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


class TestGenerateRuntimeEnv:
    """Tests for decrypt_env.generate_runtime_env()."""

    def _make_path_factory(self, env_file, key_dir):
        """Create a path_factory that maps /app/ paths to local tmp_path paths."""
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
        return path_factory

    @patch("uniclaw.decrypt_env.Path")
    def test_env_missing_exits_with_1(self, mock_path_cls, capsys):
        """When .env does not exist, generate_runtime_env() should exit(1)."""
        instance = MagicMock()
        instance.exists.return_value = False
        mock_path_cls.side_effect = lambda p: instance
        mock_path_cls.return_value = instance

        with pytest.raises(SystemExit) as exc_info:
            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        assert exc_info.value.code == 1

    @patch("uniclaw.crypto.load_key")
    @patch("uniclaw.crypto.decrypt_value")
    def test_no_encrypted_vars_passthrough_copy(
        self, mock_decrypt, mock_load_key, tmp_path, capsys
    ):
        """When there are no *_ENCRYPTED vars, all lines pass through unchanged."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\nSERVER_PORT=8080\nDB_HOST=localhost\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        # No key file needed since nothing to decrypt

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()
        assert "DEBUG=true" in content
        assert "SERVER_PORT=8080" in content
        assert "DB_HOST=localhost" in content

        mock_decrypt.assert_not_called()
        mock_load_key.assert_not_called()

    @patch("uniclaw.crypto.load_key")
    @patch("uniclaw.crypto.decrypt_value")
    def test_encrypted_vars_no_key_exits_with_1(
        self, mock_decrypt, mock_load_key, tmp_path, capsys
    ):
        """Encrypted vars found but no key file should exit(1)."""
        env_file = tmp_path / ".env"
        env_file.write_text("KIA_PASSWORD_ENCRYPTED=gAAAAABencrypted\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        # No key file — key_path.exists() will return False

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            with pytest.raises(SystemExit) as exc_info:
                from uniclaw.decrypt_env import generate_runtime_env
                generate_runtime_env()

        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "no encryption key" in captured.out.lower() or "KIA_PASSWORD_ENCRYPTED" in captured.out

    @patch("uniclaw.crypto.decrypt_value", return_value="my-decrypted-pass")
    @patch("uniclaw.crypto.load_key", return_value=b"fake-key")
    def test_encrypted_vars_with_key_decrypts(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """Encrypted vars with a valid key should be decrypted and suffix stripped."""
        env_file = tmp_path / ".env"
        env_file.write_text(
            "DEBUG=true\n"
            "KIA_PASSWORD_ENCRYPTED=gAAAAABencrypted\n"
        )

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        key_path.write_text("fake-key-content")

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()

        # The decrypted value should use the original name (without _ENCRYPTED)
        assert "KIA_PASSWORD=my-decrypted-pass" in content
        # The _ENCRYPTED suffix should NOT appear in output
        assert "_ENCRYPTED" not in content
        # Non-encrypted vars pass through
        assert "DEBUG=true" in content

        mock_decrypt.assert_called_once_with("gAAAAABencrypted", b"fake-key")

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_skips_removed_comment_lines(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """Lines ending with 'removed -- encrypted above' should be skipped."""
        env_file = tmp_path / ".env"
        env_file.write_text(
            "DEBUG=true\n"
            "# KIA_PASSWORD removed \u2014 encrypted above\n"
            "SERVER_PORT=8080\n"
        )

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()

        # The "removed" comment should NOT be in output
        assert "removed" not in content
        assert "encrypted above" not in content
        # Non-comment lines should still be present
        assert "DEBUG=true" in content
        assert "SERVER_PORT=8080" in content

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_creates_output_directory_if_needed(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """key_dir.mkdir(parents=True, exist_ok=True) should create directories."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        # key_dir does NOT exist yet
        key_dir = tmp_path / "secrets"

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        # Directory should have been created
        assert key_dir.exists()
        assert key_dir.is_dir()

        # runtime.env should exist inside it
        runtime_path = key_dir / "runtime.env"
        assert runtime_path.exists()

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_sets_0o600_permissions(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """runtime.env should have 0o600 permissions set via os.chmod."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            with patch("uniclaw.decrypt_env.os.chmod") as mock_chmod:
                from uniclaw.decrypt_env import generate_runtime_env
                generate_runtime_env()

                # os.chmod should be called with 0o600
                runtime_path = key_dir / "runtime.env"
                mock_chmod.assert_called_once_with(runtime_path, 0o600)

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_handles_chmod_oserror_gracefully(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """When os.chmod raises OSError (e.g. Docker volumes), it should print
        a warning but NOT crash."""
        env_file = tmp_path / ".env"
        env_file.write_text("DEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            with patch("uniclaw.decrypt_env.os.chmod", side_effect=OSError("Permission denied")):
                from uniclaw.decrypt_env import generate_runtime_env
                # Should NOT raise
                generate_runtime_env()

        captured = capsys.readouterr()
        assert "WARNING" in captured.out
        assert "Permission denied" in captured.out

    @patch("uniclaw.crypto.decrypt_value", return_value="decrypted")
    @patch("uniclaw.crypto.load_key", return_value=b"key")
    def test_encrypted_suffix_stripped_from_var_name(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """The _ENCRYPTED suffix should be stripped from the variable name in output."""
        env_file = tmp_path / ".env"
        env_file.write_text("MY_SECRET_TOKEN_ENCRYPTED=gAAAAABenc\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        key_path.write_text("key-content")

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()
        assert "MY_SECRET_TOKEN=decrypted" in content
        assert "MY_SECRET_TOKEN_ENCRYPTED" not in content

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key", return_value=b"key")
    def test_skips_empty_encrypted_values(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """Encrypted vars with empty values should be skipped (not decrypted)."""
        env_file = tmp_path / ".env"
        env_file.write_text("MY_SECRET_ENCRYPTED=\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        key_path.write_text("key-content")

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        mock_decrypt.assert_not_called()

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_skips_empty_lines_and_comments(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """Empty lines and comments (not 'removed' comments) should be skipped."""
        env_file = tmp_path / ".env"
        env_file.write_text(
            "# A normal comment\n"
            "\n"
            "  \n"
            "DEBUG=true\n"
        )

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()

        # Comments and blank lines should NOT appear
        assert "# A normal comment" not in content
        # Only the key=value line should be present
        assert "DEBUG=true" in content

    @patch("uniclaw.crypto.decrypt_value")
    @patch("uniclaw.crypto.load_key")
    def test_lines_without_equals_are_skipped(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """Lines without '=' should be skipped entirely."""
        env_file = tmp_path / ".env"
        env_file.write_text("some-stray-line\nDEBUG=true\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        runtime_path = key_dir / "runtime.env"
        content = runtime_path.read_text()
        assert "some-stray-line" not in content
        assert "DEBUG=true" in content

    @patch("uniclaw.crypto.decrypt_value", return_value="dec1")
    @patch("uniclaw.crypto.load_key", return_value=b"key")
    def test_prints_decrypted_count(
        self, mock_load_key, mock_decrypt, tmp_path, capsys
    ):
        """The function should print the count of decrypted values."""
        env_file = tmp_path / ".env"
        env_file.write_text("MY_SECRET_ENCRYPTED=enc1\n")

        key_dir = tmp_path / "secrets"
        key_dir.mkdir()
        key_path = key_dir / "encryption.key"
        key_path.write_text("key")

        with patch("uniclaw.decrypt_env.Path") as mock_path_cls:
            mock_path_cls.side_effect = self._make_path_factory(env_file, key_dir)

            from uniclaw.decrypt_env import generate_runtime_env
            generate_runtime_env()

        captured = capsys.readouterr()
        assert "1 value(s) decrypted" in captured.out
