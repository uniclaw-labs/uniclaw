#!/usr/bin/env python3
"""Decrypt secrets on-the-fly for vehicle-service.

This wrapper:
1. Reads .env and decrypts any *_ENCRYPTED variables
2. Exports them as plain environment variables (in-memory only)
3. Executes uvicorn with decrypted secrets in the environment

Secrets are never written to disk beyond the .env file.
"""

import os
import sys
from pathlib import Path

# Import decryption module (no 'src' prefix in Docker container)
from uniclaw.crypto import decrypt_value, load_key


def decrypt_env():
    """Decrypt *_ENCRYPTED env vars and export them to current process."""
    env_file = (os.environ.get("ENV_FILE") or "").strip()
    env_path = Path(env_file) if env_file else None
    if env_path is None or not env_path.exists() or env_path.is_dir():
        env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    _key_path_str = os.environ.get("SECRETS_KEY_PATH", "")
    if _key_path_str:
        key_path = Path(_key_path_str)
    else:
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
            if not value or key is None:
                continue

            original_name = var_name[: -len("_ENCRYPTED")]
            decrypted = decrypt_value(value, key)
            os.environ[original_name] = decrypted
            # Remove the _ENCRYPTED form so the spawned uvicorn process inherits
            # only the plaintext — prevents resolve_secret from re-decrypting a
            # stale container-env value that differs from the current .env file.
            os.environ.pop(var_name, None)
            decrypted_count += 1

    if decrypted_count > 0:
        print(
            f"VehicleService: {decrypted_count} secret(s) decrypted to memory",
            file=sys.stderr,
        )


if __name__ == "__main__":
    try:
        decrypt_env()
    except Exception as e:
        print(f"Error during decryption: {e}", file=sys.stderr)
        sys.exit(1)

    # Secure-by-default binding: loopback unless explicitly configured.
    bind_host = os.environ.get("VEHICLE_SERVICE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    bind_port = os.environ.get("VEHICLE_SERVICE_PORT", "8100").strip() or "8100"

    # In local (non-Docker) mode reject wildcard binds — they expose the API
    # on all network interfaces, including LAN/WiFi.
    deploy_mode = os.environ.get("UNICLAW_DEPLOY_MODE", "local").strip().lower()
    if deploy_mode == "local" and bind_host in ("0.0.0.0", "::"):  # nosec B104 - rejecting wildcard, not binding
        print(
            "ERROR: VEHICLE_SERVICE_HOST=0.0.0.0 is not allowed in local mode — "
            "it would expose the vehicle API on all network interfaces. "
            "Use 127.0.0.1 (loopback only) or set UNICLAW_DEPLOY_MODE=docker "
            "if you intentionally need container networking.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Mutual-TLS for internal service-to-service traffic. Enabled by default in
    # Docker mode; opt-in locally. The guard fails fast if the certificate
    # material is missing so a misconfigured deployment never serves plaintext.
    from uniclaw.mtls import resolve_mtls_config, uvicorn_ssl_args, verify_server_ready

    mtls_config = resolve_mtls_config(os.environ)
    try:
        verify_server_ready(mtls_config)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if mtls_config.enabled:
        print("VehicleService: mTLS enabled — client certificates required", file=sys.stderr)

    os.execvp(
        "uvicorn",
        [
            "uvicorn",
            "uniclaw.main:app",
            "--host",
            bind_host,
            "--port",
            bind_port,
            *uvicorn_ssl_args(mtls_config),
        ],
    )
