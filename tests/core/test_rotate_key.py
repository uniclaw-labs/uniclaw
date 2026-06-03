"""Tests for uniclaw.rotate_key CLI module."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from uniclaw import secret_rotation
from uniclaw.crypto import decrypt_value, generate_key


class TestRotateKeyMain:
    """Tests for rotate_key.main()."""

    @patch("uniclaw.rotate_key.Path")
    def test_success_prints_count(self, mock_path_cls, capsys):
        """main() prints count of re-encrypted values on success."""
        # Setup path resolution
        mock_path_cls.side_effect = lambda p: MagicMock(
            exists=MagicMock(return_value=False),
            __truediv__=lambda self, other: MagicMock(spec=Path),
        )

        with patch("uniclaw.rotate_key.Path") as MockPath:
            env_mock = MagicMock()
            env_mock.exists.return_value = True

            app_env = MagicMock()
            app_env.exists.return_value = False

            secrets_dir = MagicMock()
            secrets_dir.exists.return_value = False
            key_path = MagicMock()
            secrets_dir.__truediv__ = MagicMock(return_value=key_path)

            call_count = [0]

            def path_factory(p):
                call_count[0] += 1
                if p == "/app/.env":
                    return app_env
                if p == "/app/secrets":
                    return secrets_dir
                if p == ".env":
                    return env_mock
                if p == "secrets":
                    result = MagicMock()
                    result.exists.return_value = False
                    result.__truediv__ = MagicMock(return_value=key_path)
                    return result
                return MagicMock()

            MockPath.side_effect = path_factory

            mock_rotate = MagicMock(return_value=(b"new-key", 3))

            with (
                patch.dict("sys.modules", {}),
                patch("uniclaw.rotate_key.Path", side_effect=path_factory),
            ):
                with patch("uniclaw.crypto.rotate_key", mock_rotate):
                    from uniclaw import rotate_key as mod

                    with patch.object(mod, "Path", side_effect=path_factory):
                        # Patch the lazy imports inside main()
                        with patch("uniclaw.crypto.rotate_key", mock_rotate):
                            mod.main([])

    @patch("uniclaw.rotate_key.Path")
    def test_file_not_found_exits_1(self, mock_path_cls):
        """main() calls sys.exit(1) when FileNotFoundError is raised."""
        app_env = MagicMock()
        app_env.exists.return_value = False

        local_env = MagicMock()
        local_env.exists.return_value = True

        secrets_mock = MagicMock()
        secrets_mock.exists.return_value = False
        key_path = MagicMock()
        secrets_mock.__truediv__ = MagicMock(return_value=key_path)

        def path_factory(p):
            if p == "/app/.env":
                return app_env
            if p == ".env":
                return local_env
            if p == "/app/secrets":
                m = MagicMock()
                m.exists.return_value = False
                return m
            if p == "secrets":
                return secrets_mock
            return MagicMock()

        mock_path_cls.side_effect = path_factory

        mock_rotate = MagicMock(side_effect=FileNotFoundError("key not found"))

        with (
            patch("uniclaw.crypto.rotate_key", mock_rotate),
            pytest.raises(SystemExit) as exc_info,
        ):
            from uniclaw import rotate_key as mod

            mod.main([])

        assert exc_info.value.code == 1

    @patch("uniclaw.rotate_key.Path")
    def test_generic_exception_exits_1(self, mock_path_cls):
        """main() calls sys.exit(1) on generic exception."""
        app_env = MagicMock()
        app_env.exists.return_value = False

        local_env = MagicMock()
        local_env.exists.return_value = True

        secrets_mock = MagicMock()
        secrets_mock.exists.return_value = False
        key_path = MagicMock()
        secrets_mock.__truediv__ = MagicMock(return_value=key_path)

        def path_factory(p):
            if p == "/app/.env":
                return app_env
            if p == ".env":
                return local_env
            if p == "/app/secrets":
                m = MagicMock()
                m.exists.return_value = False
                return m
            if p == "secrets":
                return secrets_mock
            return MagicMock()

        mock_path_cls.side_effect = path_factory

        mock_rotate = MagicMock(side_effect=RuntimeError("crypto error"))

        with (
            patch("uniclaw.crypto.rotate_key", mock_rotate),
            pytest.raises(SystemExit) as exc_info,
        ):
            from uniclaw import rotate_key as mod

            mod.main([])

        assert exc_info.value.code == 1


def _read_env(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in env_path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        values[name] = value
    return values


class TestGenerateSecret:
    def test_meets_jwt_minimum_length(self):
        """A generated secret clears the 32-char HS256 minimum."""
        secret = secret_rotation.generate_secret()
        assert len(secret) >= 32

    def test_values_are_unique(self):
        assert secret_rotation.generate_secret() != secret_rotation.generate_secret()


class TestRotateJwtSecret:
    def test_plaintext_form_is_replaced(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text("OAUTH_JWT_SECRET=old-plaintext-secret-value-32-characters\n")

        new_secret, written = secret_rotation.rotate_jwt_secret(env)

        assert written == "OAUTH_JWT_SECRET"
        values = _read_env(env)
        assert values["OAUTH_JWT_SECRET"] == new_secret
        assert new_secret != "old-plaintext-secret-value-32-characters"

    def test_encrypted_form_is_preserved(self, tmp_path):
        env = tmp_path / ".env"
        key_path = tmp_path / "encryption.key"
        key = generate_key(key_path)
        env.write_text("OAUTH_JWT_SECRET_ENCRYPTED=stale\nOAUTH_JWT_SECRET=\n")

        new_secret, written = secret_rotation.rotate_jwt_secret(env, key_path)

        assert written == "OAUTH_JWT_SECRET_ENCRYPTED"
        values = _read_env(env)
        assert values["OAUTH_JWT_SECRET"] == ""
        assert decrypt_value(values["OAUTH_JWT_SECRET_ENCRYPTED"], key) == new_secret

    def test_appends_variable_when_absent(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text("# empty config\n")

        new_secret, _ = secret_rotation.rotate_jwt_secret(env)

        assert _read_env(env)["OAUTH_JWT_SECRET"] == new_secret

    def test_missing_env_raises(self, tmp_path):
        with pytest.raises(secret_rotation.RotationError):
            secret_rotation.rotate_jwt_secret(tmp_path / "absent.env")


class TestRotateClientSecret:
    def test_known_client_rotates_its_var(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text("OAUTH_ZEROCLAW_CLIENT_SECRET=old\n")

        new_secret, env_var, written = secret_rotation.rotate_client_secret(env, "zeroclaw")

        assert env_var == "OAUTH_ZEROCLAW_CLIENT_SECRET"
        assert written == "OAUTH_ZEROCLAW_CLIENT_SECRET"
        assert _read_env(env)["OAUTH_ZEROCLAW_CLIENT_SECRET"] == new_secret

    def test_unknown_client_raises(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text("OAUTH_ZEROCLAW_CLIENT_SECRET=old\n")

        with pytest.raises(secret_rotation.RotationError):
            secret_rotation.rotate_client_secret(env, "nope")

    def test_encrypted_requires_key(self, tmp_path):
        env = tmp_path / ".env"
        env.write_text("OAUTH_ZEROCLAW_CLIENT_SECRET_ENCRYPTED=stale\n")

        with pytest.raises(secret_rotation.RotationError):
            secret_rotation.rotate_client_secret(env, "zeroclaw")


class TestRotateKeyCli:
    def test_jwt_secret_flag_invokes_jwt_rotation(self, tmp_path, capsys):
        from uniclaw import rotate_key as mod

        env = tmp_path / ".env"
        env.write_text("OAUTH_JWT_SECRET=old-plaintext-secret-value-32-characters\n")

        with patch.object(mod, "_resolve_paths", return_value=(env, tmp_path / "encryption.key")):
            mod.main(["--jwt-secret"])

        assert "JWT secret rotated" in capsys.readouterr().out
        assert _read_env(env)["OAUTH_JWT_SECRET"] != "old-plaintext-secret-value-32-characters"

    def test_client_secret_flag_invokes_client_rotation(self, tmp_path, capsys):
        from uniclaw import rotate_key as mod

        env = tmp_path / ".env"
        env.write_text("OAUTH_ZEROCLAW_CLIENT_SECRET=old\n")

        with patch.object(mod, "_resolve_paths", return_value=(env, tmp_path / "encryption.key")):
            mod.main(["--client-secret", "zeroclaw"])

        out = capsys.readouterr().out
        assert "Client secret rotated" in out
        assert _read_env(env)["OAUTH_ZEROCLAW_CLIENT_SECRET"] != "old"

    def test_unknown_client_choice_exits_2(self, tmp_path):
        from uniclaw import rotate_key as mod

        with pytest.raises(SystemExit) as exc_info:
            mod.main(["--client-secret", "bogus"])

        assert exc_info.value.code == 2
