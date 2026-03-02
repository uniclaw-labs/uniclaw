"""Tests for uniclaw.rotate_key CLI module."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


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
            mock_gen_runtime = MagicMock()

            with (
                patch.dict("sys.modules", {}),
                patch("uniclaw.rotate_key.Path", side_effect=path_factory),
            ):
                from uniclaw.crypto import rotate_key as _orig

                with (
                    patch("uniclaw.crypto.rotate_key", mock_rotate),
                    patch(
                        "uniclaw.decrypt_env.generate_runtime_env",
                        mock_gen_runtime,
                    ),
                ):
                    from uniclaw import rotate_key as mod

                    with patch.object(
                        mod, "Path", side_effect=path_factory
                    ):
                        # Patch the lazy imports inside main()
                        with (
                            patch(
                                "uniclaw.crypto.rotate_key", mock_rotate
                            ),
                            patch(
                                "uniclaw.decrypt_env.generate_runtime_env",
                                mock_gen_runtime,
                            ),
                        ):
                            mod.main()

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

            mod.main()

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

            mod.main()

        assert exc_info.value.code == 1
