"""Migrate plaintext secrets in .env to keyring or Fernet.

This module is a setup-time migration utility.

- Local mode: move plaintext secrets into OS keyring when available.
- Docker/headless mode: convert plaintext secrets into *_ENCRYPTED values.

Plaintext secret names are derived from the Settings model (any field with an
``_encrypted`` twin), so new provider secrets are covered automatically.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

from .crypto import encrypt_value, generate_key, load_key
from .secret_resolver import keyring_available, known_secret_env_names, store_secret


@dataclass
class MigrationResult:
    migrated_to_keyring: int = 0
    migrated_to_encrypted: int = 0

    @property
    def migrated_total(self) -> int:
        return self.migrated_to_keyring + self.migrated_to_encrypted


def _collect_plaintext(lines: list[str], secret_names: set[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key in secret_names and value.strip():
            values[key] = value
    return values


def migrate_plaintext_secrets(
    env_path: Path,
    key_path: Path,
    *,
    mode: str = "auto",
) -> MigrationResult:
    """Migrate plaintext secret env vars from ``env_path``.

    Args:
        env_path: Path to the .env file.
        key_path: Fernet key path used when encryption is required.
        mode: One of ``auto``, ``local``, ``docker``.

    Returns:
        MigrationResult with counts by destination.
    """
    if not env_path.exists():
        raise FileNotFoundError(f".env file not found: {env_path}")

    lines = env_path.read_text().splitlines()
    secret_names = known_secret_env_names()
    plaintext = _collect_plaintext(lines, secret_names)
    if not plaintext:
        return MigrationResult()

    target_mode = mode
    if target_mode == "auto":
        target_mode = "local" if keyring_available() else "docker"

    to_keyring: dict[str, str] = {}
    to_encrypted: dict[str, str] = {}

    for name, value in plaintext.items():
        if target_mode == "local" and store_secret(name, value):
            to_keyring[name] = value
        else:
            to_encrypted[name] = value

    migrated_names = set(to_keyring) | set(to_encrypted)

    key = None
    if to_encrypted:
        key = load_key(key_path) if key_path.exists() else generate_key(key_path)

    rewritten: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            rewritten.append(line)
            continue

        key_name, _ = stripped.split("=", 1)
        base_name = key_name[: -len("_ENCRYPTED")] if key_name.endswith("_ENCRYPTED") else key_name

        if base_name in migrated_names:
            continue
        rewritten.append(line)

    for name in sorted(to_keyring):
        rewritten.append(f"# {name} migrated to keyring")

    if to_encrypted and key is not None:
        for name in sorted(to_encrypted):
            rewritten.append(f"{name}_ENCRYPTED={encrypt_value(to_encrypted[name], key)}")
            rewritten.append(f"# {name} removed - encrypted above")

    env_path.write_text("\n".join(rewritten) + "\n")
    return MigrationResult(
        migrated_to_keyring=len(to_keyring),
        migrated_to_encrypted=len(to_encrypted),
    )


def _resolve_paths(env_file: str | None, secrets_key_path: str | None) -> tuple[Path, Path]:
    if env_file:
        env_path = Path(env_file)
    elif os.environ.get("ENV_FILE"):
        env_path = Path(os.environ["ENV_FILE"])
    elif Path("/app/.env").exists():
        env_path = Path("/app/.env")
    else:
        env_path = Path(".env")

    if secrets_key_path:
        key_path = Path(secrets_key_path)
    elif os.environ.get("SECRETS_KEY_PATH"):
        key_path = Path(os.environ["SECRETS_KEY_PATH"])
    elif Path("/app/secrets").exists():
        key_path = Path("/app/secrets/encryption.key")
    else:
        key_path = Path("secrets/encryption.key")

    return env_path, key_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate plaintext secrets in .env")
    parser.add_argument("--mode", choices=["auto", "local", "docker"], default="auto")
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--secrets-key-path", default=None)
    args = parser.parse_args()

    env_path, key_path = _resolve_paths(args.env_file, args.secrets_key_path)
    result = migrate_plaintext_secrets(env_path, key_path, mode=args.mode)

    if result.migrated_total == 0:
        print("No plaintext secrets found to migrate")
        return

    print(
        "Migrated plaintext secrets: "
        f"keyring={result.migrated_to_keyring}, "
        f"encrypted={result.migrated_to_encrypted}"
    )


if __name__ == "__main__":
    main()
