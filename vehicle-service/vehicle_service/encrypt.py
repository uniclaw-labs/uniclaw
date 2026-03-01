"""CLI to encrypt the KIA_PASSWORD in your .env file.

Usage:
    docker compose run --rm --build encrypt
"""

import sys
from pathlib import Path


def main():
    from .crypto import encrypt_value, generate_key, load_key

    env_path = Path("/app/.env") if Path("/app/.env").exists() else Path(".env")
    key_dir = Path("/app/secrets") if Path("/app/secrets").exists() else Path("secrets")
    key_path = key_dir / "encryption.key"

    if not env_path.exists():
        print(f"Error: {env_path} not found")
        sys.exit(1)

    # Generate or load encryption key
    if key_path.exists():
        key = load_key(key_path)
        print(f"Using existing key: {key_path}")
    else:
        key = generate_key(key_path)
        print(f"Generated new encryption key: {key_path}")

    # Read and transform .env
    lines = env_path.read_text().splitlines()
    new_lines = []
    found = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("KIA_PASSWORD=") and not stripped.startswith(
            "KIA_PASSWORD_ENCRYPTED"
        ):
            password = stripped.split("=", 1)[1]
            if not password or password == "your-kia-connect-password":
                new_lines.append(line)
                continue
            enc = encrypt_value(password, key)
            new_lines.append(f"KIA_PASSWORD_ENCRYPTED={enc}")
            new_lines.append("# KIA_PASSWORD removed — encrypted above")
            found = True
        else:
            new_lines.append(line)

    if found:
        env_path.write_text("\n".join(new_lines) + "\n")
        print(f"\nKIA_PASSWORD encrypted in {env_path}")
        print(f"Encryption key: {key_path}")
        print("\nIMPORTANT: Keep secrets/encryption.key safe — do NOT commit it.")
        print("If you lose it, set a new KIA_PASSWORD and re-encrypt.")
    else:
        print("No plaintext KIA_PASSWORD found (already encrypted or placeholder).")


if __name__ == "__main__":
    main()
