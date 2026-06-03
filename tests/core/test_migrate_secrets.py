"""Tests for plaintext secret migration utility."""

from pathlib import Path

from uniclaw.crypto import decrypt_value, load_key
from uniclaw.migrate_secrets import migrate_plaintext_secrets


def _write_env(path: Path, text: str) -> None:
    path.write_text(text.strip() + "\n")


class TestMigratePlaintextSecrets:
    def test_docker_mode_encrypts_plaintext_secrets(self, tmp_path):
        env_path = tmp_path / ".env"
        key_path = tmp_path / "secrets" / "encryption.key"
        _write_env(
            env_path,
            """
            KIA_PASSWORD=hunter2
            OAUTH_JWT_SECRET=jwt-secret
            BMW_REGION=NORTH_AMERICA
            """,
        )

        result = migrate_plaintext_secrets(env_path, key_path, mode="docker")
        text = env_path.read_text()

        assert result.migrated_to_encrypted == 2
        assert result.migrated_to_keyring == 0
        assert "KIA_PASSWORD=" not in text
        assert "OAUTH_JWT_SECRET=" not in text
        assert "KIA_PASSWORD_ENCRYPTED=" in text
        assert "OAUTH_JWT_SECRET_ENCRYPTED=" in text
        assert "BMW_REGION=NORTH_AMERICA" in text

        env_lines = dict(
            line.split("=", 1)
            for line in text.splitlines()
            if line and not line.startswith("#") and "=" in line
        )
        key = load_key(key_path)
        assert decrypt_value(env_lines["KIA_PASSWORD_ENCRYPTED"], key) == "hunter2"
        assert decrypt_value(env_lines["OAUTH_JWT_SECRET_ENCRYPTED"], key) == "jwt-secret"

    def test_local_mode_prefers_keyring_and_removes_plaintext(self, tmp_path, monkeypatch):
        env_path = tmp_path / ".env"
        key_path = tmp_path / "secrets" / "encryption.key"
        _write_env(env_path, "KIA_PASSWORD=hunter2")

        seen = {}

        def _store(name: str, value: str) -> bool:
            seen[name] = value
            return True

        monkeypatch.setattr("uniclaw.migrate_secrets.store_secret", _store)

        result = migrate_plaintext_secrets(env_path, key_path, mode="local")
        text = env_path.read_text()

        assert result.migrated_to_keyring == 1
        assert result.migrated_to_encrypted == 0
        assert seen == {"KIA_PASSWORD": "hunter2"}
        assert "KIA_PASSWORD=" not in text
        assert "KIA_PASSWORD_ENCRYPTED=" not in text

    def test_local_mode_falls_back_to_encryption_when_keyring_store_fails(
        self, tmp_path, monkeypatch
    ):
        env_path = tmp_path / ".env"
        key_path = tmp_path / "secrets" / "encryption.key"
        _write_env(env_path, "KIA_PASSWORD=hunter2")

        monkeypatch.setattr("uniclaw.migrate_secrets.store_secret", lambda *_args: False)

        result = migrate_plaintext_secrets(env_path, key_path, mode="local")
        text = env_path.read_text()

        assert result.migrated_to_keyring == 0
        assert result.migrated_to_encrypted == 1
        assert "KIA_PASSWORD=" not in text
        assert "KIA_PASSWORD_ENCRYPTED=" in text

    def test_no_plaintext_secrets_is_noop(self, tmp_path):
        env_path = tmp_path / ".env"
        key_path = tmp_path / "secrets" / "encryption.key"
        _write_env(env_path, "BMW_REGION=NORTH_AMERICA")

        before = env_path.read_text()
        result = migrate_plaintext_secrets(env_path, key_path, mode="docker")

        assert result.migrated_to_keyring == 0
        assert result.migrated_to_encrypted == 0
        assert env_path.read_text() == before
