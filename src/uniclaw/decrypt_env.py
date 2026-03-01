"""Generate secrets/runtime.env with decrypted secrets for container use.

Reads the .env file, decrypts any *_ENCRYPTED variables, and writes a
runtime.env file that services (like zeroclaw) can load directly.

Detection is fully dynamic: any variable ending in _ENCRYPTED is
decrypted and written with the original name (suffix stripped).

Usage:
    python -m uniclaw.decrypt_env
    docker compose run --rm encrypt-decrypt
"""

import os
import sys
from pathlib import Path

_ENCRYPTED_SUFFIX = "_ENCRYPTED"


def generate_runtime_env():
    """Read .env, decrypt *_ENCRYPTED vars, write secrets/runtime.env."""
    from .crypto import decrypt_value, load_key

    env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    key_dir = Path("/app/secrets") if Path("/app/secrets").exists() else Path("secrets")
    key_path = key_dir / "encryption.key"
    runtime_path = key_dir / "runtime.env"

    if not env_path.exists():
        print(f"Error: {env_path} not found")
        sys.exit(1)

    # Load encryption key (if it exists)
    key = None
    if key_path.exists():
        key = load_key(key_path)

    lines = env_path.read_text().splitlines()
    output_lines = []
    decrypted_count = 0

    for line in lines:
        stripped = line.strip()

        # Skip encrypt.py's "removed" comments
        if stripped.endswith("removed — encrypted above"):
            continue

        # Skip empty lines and regular comments
        if not stripped or stripped.startswith("#"):
            continue

        # Parse VAR=value
        if "=" not in stripped:
            continue

        var_name, value = stripped.split("=", 1)

        # Check if this is an encrypted variable
        if var_name.endswith(_ENCRYPTED_SUFFIX):
            if not value:
                continue
            if key is None:
                print(f"Error: {var_name} found but no encryption key at {key_path}")
                sys.exit(1)
            original_name = var_name[: -len(_ENCRYPTED_SUFFIX)]
            decrypted = decrypt_value(value, key)
            output_lines.append(f"{original_name}={decrypted}")
            decrypted_count += 1
        else:
            output_lines.append(stripped)

    # Write runtime.env
    key_dir.mkdir(parents=True, exist_ok=True)
    runtime_path.write_text("\n".join(output_lines) + "\n")
    try:
        os.chmod(runtime_path, 0o600)
    except OSError as e:
        print(
            f"WARNING: Could not restrict permissions on {runtime_path}: {e}\n"
            f"  The file contains decrypted secrets and may be readable by other users.\n"
            f"  This is expected on some Docker volume mounts."
        )

    print(f"Generated {runtime_path} ({decrypted_count} value(s) decrypted)")


def main():
    generate_runtime_env()


if __name__ == "__main__":
    main()
