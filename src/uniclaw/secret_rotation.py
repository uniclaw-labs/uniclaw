"""Rotate OAuth secrets (the JWT signing key and per-client secrets) in ``.env``.

These are offline rotations: each one rewrites the relevant variable in the
``.env`` file, preserving whatever at-rest form it already uses — Fernet
``*_ENCRYPTED`` when an encryption key is available, plaintext otherwise.

Why this is the durable control:

* **JWT secret** — every issued access token is signed with ``OAUTH_JWT_SECRET``
  (HS256). Rotating it and restarting the service invalidates *every* live token
  by signature mismatch; clients transparently re-mint via client-credentials.
* **Client secret** — rotating a single client's secret and restarting loads the
  new bcrypt hash. The short 15-minute token TTL bounds the window in which a
  pre-rotation token stays valid; for an immediate cut-off an operator can also
  ``POST /oauth/revoke`` with that ``client_id`` (the revocation client-cutoff).

The orchestration layer (``uniclaw.rotate_key`` CLI, launchd/systemd timers)
only decides *what* to rotate and *when*; all the mutation logic lives here.
"""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
from pathlib import Path

from .crypto import encrypt_value, load_key
from .logging import get_logger

logger = get_logger(__name__)

# Friendly rotation name -> the .env variable that holds the client secret.
CLIENT_SECRET_VARS: dict[str, str] = {
    "zeroclaw": "OAUTH_ZEROCLAW_CLIENT_SECRET",
    "alexa": "OAUTH_ALEXA_CLIENT_SECRET",
    "google-home": "OAUTH_GOOGLE_HOME_CLIENT_SECRET",
    "command-router": "OAUTH_COMMAND_ROUTER_CLIENT_SECRET",
    "desktop": "OAUTH_DESKTOP_CLIENT_SECRET",
}

JWT_SECRET_VAR = "OAUTH_JWT_SECRET"
_ENCRYPTED_SUFFIX = "_ENCRYPTED"

# Records the epoch second each secret was last rotated. The release gate
# (scripts/release_gate.py) reads it to enforce a maximum secret age.
DEFAULT_STATE_FILENAME = "secret_rotation_state.json"


class RotationError(Exception):
    """Raised when a secret cannot be rotated (bad target, missing key, etc.)."""


def generate_secret(nbytes: int = 48) -> str:
    """Return a fresh URL-safe random secret.

    48 bytes yields a 64-character token, comfortably above the 32-character
    (256-bit) minimum the JWT secret validator enforces.
    """
    return secrets.token_urlsafe(nbytes)


def _value_of(lines: list[str], var_name: str) -> str | None:
    """Return the current value assigned to ``var_name`` in ``lines``.

    Returns ``None`` when the variable is absent; an empty string when it is
    present but unset.
    """
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        if name == var_name:
            return value
    return None


def _set_line(lines: list[str], var_name: str, value: str) -> list[str]:
    """Return ``lines`` with ``var_name`` set to ``value`` (appending if absent)."""
    new_value_line = f"{var_name}={value}"
    out: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("#") and "=" in stripped:
            name = stripped.split("=", 1)[0]
            if name == var_name:
                out.append(new_value_line)
                replaced = True
                continue
        out.append(line)
    if not replaced:
        out.append(new_value_line)
    return out


def _atomic_write(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` atomically (temp file + os.replace)."""
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".env_")
    try:
        os.write(fd, content.encode())
        os.close(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.replace(tmp, str(path))


def load_rotation_state(state_path: str | Path) -> dict[str, int]:
    """Return the recorded ``{var_name: last_rotated_epoch}`` map.

    Returns an empty dict when the state file is absent or unreadable.
    """
    p = Path(state_path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): int(v) for k, v in data.items() if isinstance(v, (int, float))}


def record_rotation(
    state_path: str | Path,
    var_name: str,
    ts: int | None = None,
) -> None:
    """Record that ``var_name`` was rotated at ``ts`` (default now)."""
    p = Path(state_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    state = load_rotation_state(p)
    state[var_name] = int(ts if ts is not None else time.time())
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".rot_")
    try:
        os.write(fd, (json.dumps(state, sort_keys=True, indent=2) + "\n").encode())
        os.fchmod(fd, 0o600)
        os.close(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.replace(tmp, str(p))


def set_env_secret(
    env_path: str | Path,
    var_name: str,
    value: str,
    key_path: str | Path | None = None,
) -> str:
    """Write ``value`` for ``var_name`` into ``env_path``, preserving its form.

    The at-rest form is chosen to match what the file already uses:

    * if ``<var_name>_ENCRYPTED`` currently holds a value → re-encrypt (an
      encryption key is then required);
    * elif the plaintext ``<var_name>`` currently holds a value → stay plaintext;
    * elif an encryption key is available → encrypt;
    * else → plaintext.

    Returns the variable name that was written (``var_name`` or its
    ``_ENCRYPTED`` companion).
    """
    env_p = Path(env_path)
    if not env_p.exists():
        raise RotationError(f"Env file not found: {env_p}")

    encrypted_var = f"{var_name}{_ENCRYPTED_SUFFIX}"
    lines = env_p.read_text().splitlines()

    plain_value = _value_of(lines, var_name)
    encrypted_value = _value_of(lines, encrypted_var)

    key_p = Path(key_path) if key_path else None
    key_available = key_p is not None and key_p.exists()

    use_encrypted = bool(encrypted_value) or (not plain_value and key_available)

    if use_encrypted:
        if not key_available:
            raise RotationError(
                f"{encrypted_var} is in use but no encryption key was found"
                f"{f' at {key_p}' if key_p else ''}"
            )
        key = load_key(key_p)  # type: ignore[arg-type]
        token = encrypt_value(value, key)
        lines = _set_line(lines, encrypted_var, token)
        # Clear any stale plaintext so it cannot shadow the encrypted value.
        if plain_value:
            lines = _set_line(lines, var_name, "")
        written = encrypted_var
    else:
        lines = _set_line(lines, var_name, value)
        if encrypted_value:
            lines = _set_line(lines, encrypted_var, "")
        written = var_name

    _atomic_write(env_p, "\n".join(lines) + "\n")
    logger.info("Rotated secret %s in %s", written, env_p)
    return written


def rotate_jwt_secret(
    env_path: str | Path,
    key_path: str | Path | None = None,
    state_path: str | Path | None = None,
) -> tuple[str, str]:
    """Rotate ``OAUTH_JWT_SECRET``. Returns ``(new_secret, written_var)``."""
    secret = generate_secret()
    written = set_env_secret(env_path, JWT_SECRET_VAR, secret, key_path)
    if state_path is not None:
        record_rotation(state_path, JWT_SECRET_VAR)
    return secret, written


def rotate_client_secret(
    env_path: str | Path,
    client: str,
    key_path: str | Path | None = None,
    state_path: str | Path | None = None,
) -> tuple[str, str, str]:
    """Rotate one client's secret. Returns ``(new_secret, env_var, written_var)``."""
    var_name = CLIENT_SECRET_VARS.get(client)
    if var_name is None:
        known = ", ".join(sorted(CLIENT_SECRET_VARS))
        raise RotationError(f"Unknown client '{client}'. Choose one of: {known}")
    secret = generate_secret()
    written = set_env_secret(env_path, var_name, secret, key_path)
    if state_path is not None:
        record_rotation(state_path, var_name)
    return secret, var_name, written
