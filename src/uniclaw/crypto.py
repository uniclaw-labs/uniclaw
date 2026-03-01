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
