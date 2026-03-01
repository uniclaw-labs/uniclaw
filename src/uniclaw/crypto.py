"""Encrypt/decrypt secrets using Fernet (AES-128-CBC with HMAC)."""

from pathlib import Path

from cryptography.fernet import Fernet

from .logging import get_logger

logger = get_logger(__name__)


def generate_key(path: str | Path) -> bytes:
    """Generate a new Fernet key and save to file."""
    key = Fernet.generate_key()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(key + b"\n")
    p.chmod(0o600)
    return key


def load_key(path: str | Path) -> bytes:
    """Load a Fernet key from file."""
    return Path(path).read_bytes().strip()


def encrypt_value(value: str, key: bytes) -> str:
    """Encrypt a string value, returning a URL-safe base64 token."""
    return Fernet(key).encrypt(value.encode()).decode()


def decrypt_value(encrypted: str, key: bytes) -> str:
    """Decrypt an encrypted token back to the original string."""
    return Fernet(key).decrypt(encrypted.encode()).decode()


def rotate_key(
    env_path: str | Path,
    key_path: str | Path,
    encrypted_suffix: str = "_ENCRYPTED",
) -> tuple[bytes, int]:
    """Rotate the encryption key: decrypt with old key, re-encrypt with new.

    Returns:
        Tuple of (new_key_bytes, count_of_re_encrypted_values).
    """
    env_p = Path(env_path)
    key_p = Path(key_path)

    if not env_p.exists():
        raise FileNotFoundError(f"Env file not found: {env_p}")
    if not key_p.exists():
        raise FileNotFoundError(f"Key file not found: {key_p}")

    old_key = load_key(key_p)
    new_key = Fernet.generate_key()

    lines = env_p.read_text().splitlines()
    new_lines = []
    count = 0

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue

        var_name, value = stripped.split("=", 1)
        if var_name.endswith(encrypted_suffix) and value:
            plaintext = decrypt_value(value, old_key)
            new_encrypted = encrypt_value(plaintext, new_key)
            new_lines.append(f"{var_name}={new_encrypted}")
            count += 1
        else:
            new_lines.append(line)

    # Write updated .env first, then new key
    env_p.write_text("\n".join(new_lines) + "\n")
    key_p.write_bytes(new_key + b"\n")
    key_p.chmod(0o600)

    logger.info("Key rotated: %d value(s) re-encrypted", count)
    return new_key, count
