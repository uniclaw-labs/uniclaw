"""CLI to encrypt sensitive values in your .env file.

Automatically detects and encrypts any env var whose name contains a
sensitive keyword (password, token, key, username, email, phone, etc.).
Non-sensitive config (ports, hosts, booleans, URLs) is left as-is.

Usage:
    docker compose run --rm --build encrypt-decrypt
"""

import sys
from pathlib import Path

# Any env var whose name contains one of these keywords is sensitive.
SENSITIVE_KEYWORDS = {
    "PASSWORD", "TOKEN", "KEY", "SECRET",   # credentials
    "USERNAME", "EMAIL", "USER",             # identity
    "PHONE", "ALLOWED",                      # contact info
    "VEHICLE_ID", "OTP",                     # provider-specific PII
}

# Placeholder values from .env.example — never encrypt these.
PLACEHOLDER_VALUES = {
    "",
    "your-email@example.com",
    "your-kia-connect-password",
    "sk-ant-your-key-here",
    "change-me-to-a-random-string",
    "11234567890",
    "+11234567890",
}


def _is_sensitive(var_name: str) -> bool:
    """Check if a variable name contains a sensitive keyword."""
    upper = var_name.upper()
    return any(kw in upper for kw in SENSITIVE_KEYWORDS)


def main():
    import os

    from .crypto import encrypt_value, generate_key, load_key

    if os.environ.get("ENV_FILE"):
        env_path = Path(os.environ["ENV_FILE"])
    elif Path("/app/.env").exists():
        env_path = Path("/app/.env")
    else:
        env_path = Path(".env")

    if os.environ.get("SECRETS_KEY_PATH"):
        key_path = Path(os.environ["SECRETS_KEY_PATH"])
    elif Path("/app/secrets").exists():
        key_path = Path("/app/secrets") / "encryption.key"
    else:
        key_path = Path("secrets") / "encryption.key"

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
    encrypted_names = []

    for line in lines:
        stripped = line.strip()

        # Skip comments and empty lines
        if not stripped or stripped.startswith("#"):
            new_lines.append(line)
            continue

        # Parse VAR=value
        if "=" not in stripped:
            new_lines.append(line)
            continue

        var_name, value = stripped.split("=", 1)

        # Skip vars that are already encrypted
        if var_name.endswith("_ENCRYPTED"):
            new_lines.append(line)
            continue

        # Skip non-sensitive vars (ports, hosts, booleans, URLs, etc.)
        if not _is_sensitive(var_name):
            new_lines.append(line)
            continue

        # Skip empty or placeholder values
        if not value or value in PLACEHOLDER_VALUES:
            new_lines.append(line)
            continue

        # Encrypt
        encrypted_name = f"{var_name}_ENCRYPTED"
        enc = encrypt_value(value, key)
        new_lines.append(f"{encrypted_name}={enc}")
        new_lines.append(f"# {var_name} removed — encrypted above")
        encrypted_names.append(var_name)

    if encrypted_names:
        env_path.write_text("\n".join(new_lines) + "\n")
        print(f"\nEncrypted {len(encrypted_names)} value(s) in {env_path}:")
        for name in encrypted_names:
            print(f"  {name} → {name}_ENCRYPTED")
        print(f"\nEncryption key: {key_path}")
        print("IMPORTANT: Keep secrets/encryption.key safe — do NOT commit it.")
    else:
        print("No plaintext secrets found (already encrypted or placeholder).")


if __name__ == "__main__":
    main()
