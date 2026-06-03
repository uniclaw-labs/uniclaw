"""CLI to rotate secrets.

Three rotation targets, all writing back to the same ``.env``:

* (default) the Fernet **encryption key** — decrypts every ``*_ENCRYPTED``
  value with the old key and re-encrypts with a freshly generated one;
* ``--jwt-secret`` — the OAuth2 JWT signing secret (invalidates all live
  access tokens once the service restarts);
* ``--client-secret <name>`` — a single OAuth2 client secret.

Usage:
    python -m uniclaw.rotate_key
    python -m uniclaw.rotate_key --jwt-secret
    python -m uniclaw.rotate_key --client-secret zeroclaw
    docker compose run --rm encrypt-decrypt python -m uniclaw.rotate_key --jwt-secret

The business logic lives in ``uniclaw.crypto`` (key rotation) and
``uniclaw.secret_rotation`` (secret rotation); this module only parses
arguments, resolves paths, and reports results.
"""

import argparse
import sys
from pathlib import Path

from .secret_rotation import CLIENT_SECRET_VARS, DEFAULT_STATE_FILENAME


def _resolve_paths() -> tuple[Path, Path]:
    """Return (env_path, key_path), preferring the in-container locations."""
    env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    key_dir = Path("/app/secrets") if Path("/app/secrets").exists() else Path("secrets")
    return env_path, key_dir / "encryption.key"


def _rotate_encryption_key(env_path: Path, key_path: Path) -> None:
    from .crypto import rotate_key

    print("Rotating encryption key...")
    print(f"  Env file:  {env_path}")
    print(f"  Key file:  {key_path}")

    try:
        _, count = rotate_key(env_path, key_path)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error during key rotation: {e}")
        sys.exit(1)

    print(f"\nKey rotated successfully: {count} value(s) re-encrypted.")
    print(f"New key saved to: {key_path}")
    print("\nIMPORTANT: Restart all services to pick up the new key:")
    print("  docker compose down && docker compose up -d")


def _rotate_jwt_secret(env_path: Path, key_path: Path) -> None:
    from .secret_rotation import RotationError, rotate_jwt_secret

    print("Rotating OAuth JWT signing secret...")
    print(f"  Env file:  {env_path}")

    state_path = key_path.parent / DEFAULT_STATE_FILENAME
    try:
        _, written = rotate_jwt_secret(
            env_path,
            key_path if key_path.exists() else None,
            state_path=state_path,
        )
    except RotationError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error during JWT secret rotation: {e}")
        sys.exit(1)

    print(f"\nJWT secret rotated successfully ({written}).")
    print("\nIMPORTANT: Restart the vehicle service to pick up the new secret.")
    print("All existing access tokens are invalidated; clients re-mint automatically:")
    print("  docker compose restart vehicle-service")


def _rotate_client_secret(env_path: Path, key_path: Path, client: str) -> None:
    from .secret_rotation import RotationError, rotate_client_secret

    print(f"Rotating client secret for '{client}'...")
    print(f"  Env file:  {env_path}")

    state_path = key_path.parent / DEFAULT_STATE_FILENAME
    try:
        secret, env_var, written = rotate_client_secret(
            env_path, client, key_path if key_path.exists() else None, state_path=state_path
        )
    except RotationError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error during client secret rotation: {e}")
        sys.exit(1)

    print(f"\nClient secret rotated successfully ({written}).")
    print(f"\nNew secret for '{client}' (store it in that client's config):\n")
    print(f"  {env_var}={secret}\n")
    print("IMPORTANT: Restart the vehicle service to load the new secret hash,")
    print("then update the client with the value above. To cut off any live")
    print("tokens immediately, POST /oauth/revoke with this client_id.")


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        prog="python -m uniclaw.rotate_key",
        description="Rotate the encryption key, the JWT secret, or a client secret.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--jwt-secret",
        action="store_true",
        help="Rotate the OAuth2 JWT signing secret instead of the encryption key.",
    )
    group.add_argument(
        "--client-secret",
        metavar="NAME",
        choices=sorted(CLIENT_SECRET_VARS),
        help="Rotate one OAuth2 client secret (e.g. zeroclaw, command-router).",
    )
    args = parser.parse_args(argv)

    env_path, key_path = _resolve_paths()

    if args.jwt_secret:
        _rotate_jwt_secret(env_path, key_path)
    elif args.client_secret:
        _rotate_client_secret(env_path, key_path, args.client_secret)
    else:
        _rotate_encryption_key(env_path, key_path)


if __name__ == "__main__":
    main()
