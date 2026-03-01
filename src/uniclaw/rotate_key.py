"""CLI to rotate the encryption key.

Decrypts all *_ENCRYPTED values with the old key, generates a new key,
and re-encrypts. Also regenerates runtime.env.

Usage:
    python -m uniclaw.rotate_key
    docker compose run --rm encrypt-decrypt python -m uniclaw.rotate_key
"""

import sys
from pathlib import Path


def main():
    from .crypto import rotate_key

    env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    key_dir = Path("/app/secrets") if Path("/app/secrets").exists() else Path("secrets")
    key_path = key_dir / "encryption.key"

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

    # Regenerate runtime.env with new key
    from .decrypt_env import generate_runtime_env

    generate_runtime_env()

    print("\nIMPORTANT: Restart all services to pick up the new key:")
    print("  docker compose down && docker compose up -d")


if __name__ == "__main__":
    main()
