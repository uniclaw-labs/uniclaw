#!/usr/bin/env python3
"""Decrypt secrets on-the-fly for command-router.

This wrapper:
1. Reads .env and decrypts any *_ENCRYPTED variables
2. Exports them as plain environment variables (in-memory only)
3. Executes uvicorn with decrypted secrets in the environment

Secrets are never written to disk beyond the .env file.
"""

import os
import sys
from pathlib import Path

# Load decryption module from vehicle-service
sys.path.insert(0, "/app/src")

# Import after path modification
from uniclaw.crypto import decrypt_value, load_key


def decrypt_env():
    """Decrypt *_ENCRYPTED env vars and export them to current process."""
    env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    key_dir = Path("/app/secrets") if Path("/app/secrets").exists() else Path("secrets")
    key_path = key_dir / "encryption.key"

    if not env_path.exists():
        print(f"Error: {env_path} not found", file=sys.stderr)
        sys.exit(1)

    # Load encryption key if it exists
    key = None
    if key_path.exists():
        key = load_key(key_path)
    else:
        # No key = no encrypted values to decrypt
        return

    # Read .env and decrypt
    lines = env_path.read_text().splitlines()
    decrypted_count = 0

    def maybe_set_decrypted(original_name: str, encrypted_value: str) -> bool:
        """Decrypt and export unless plaintext variable is already non-empty."""
        if not encrypted_value or key is None:
            return False
        if os.environ.get(original_name):
            return False

        decrypted = decrypt_value(encrypted_value, key)
        os.environ[original_name] = decrypted
        print(f"CommandRouter: Decrypted {original_name}", file=sys.stderr)
        return True

    for line in lines:
        stripped = line.strip()

        # Skip comments and empty lines
        if not stripped or stripped.startswith("#"):
            continue

        if "=" not in stripped:
            continue

        var_name, value = stripped.split("=", 1)

        # Check if this is an encrypted variable
        if var_name.endswith("_ENCRYPTED"):
            original_name = var_name[: -len("_ENCRYPTED")]
            if maybe_set_decrypted(original_name, value):
                decrypted_count += 1
            # Remove the _ENCRYPTED form from process env so the spawned uvicorn
            # process doesn't inherit a stale container-env value that could cause
            # resolve_secret to return the wrong secret.
            os.environ.pop(var_name, None)

    # Also decrypt *_ENCRYPTED variables already present in the process env
    # (e.g. values injected by docker compose env interpolation).
    for var_name, value in list(os.environ.items()):
        if not var_name.endswith("_ENCRYPTED"):
            continue
        original_name = var_name[: -len("_ENCRYPTED")]
        if maybe_set_decrypted(original_name, value):
            decrypted_count += 1
        os.environ.pop(var_name, None)

    if decrypted_count > 0:
        print(
            f"CommandRouter: {decrypted_count} secrets decrypted to memory",
            file=sys.stderr,
        )


if __name__ == "__main__":
    try:
        decrypt_env()
    except Exception as e:
        print(f"Error during decryption: {e}", file=sys.stderr)
        sys.exit(1)

    # Secure-by-default binding: loopback unless explicitly configured.
    bind_host = os.environ.get("COMMAND_ROUTER_HOST", "127.0.0.1").strip() or "127.0.0.1"
    bind_port = os.environ.get("COMMAND_ROUTER_PORT", "8200").strip() or "8200"
    # Ensure /app/src is on PYTHONPATH so uvicorn's child process can import
    # 'uniclaw' after execvp (sys.path modifications don't survive exec).
    existing_pp = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = "/app/src" + (":" + existing_pp if existing_pp else "")
    os.execvp(
        "uvicorn",
        ["uvicorn", "src.main:app", "--host", bind_host, "--port", bind_port],
    )
