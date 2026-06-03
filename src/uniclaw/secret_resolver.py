"""Secret resolution chain: OS keyring (preferred) → Fernet-encrypted → plaintext.

This module centralises how UniClaw obtains the value of a secret for a given
environment-variable name. The lookup order is deliberate and security-ordered:

1. **OS keyring** (the ``keyring`` library) — the most secure at-rest store.
   Available in local deploy mode where a desktop keychain / Secret Service
   backend exists. Secrets are stored under the service name ``uniclaw`` keyed
   by the upper-case env var name (e.g. ``KIA_PASSWORD``).
2. **Fernet-encrypted** ``<NAME>_ENCRYPTED`` value, decrypted with the
   ``FERNET_KEY``/secrets key file. This is the portable at-rest store that
   works everywhere, including Docker containers that have no keyring backend.
3. **Plaintext** ``<NAME>`` — last-resort fallback retained for backwards
   compatibility. Plaintext secrets at rest are flagged by the readiness
   validator and should be migrated to keyring or Fernet.

In Docker and any headless environment the keyring backend resolves to the
no-op ``fail.Keyring``; this module detects that once and then skips keyring
entirely, so the same code path works unchanged in both deploy modes without
per-call exception overhead.
"""

from collections.abc import Callable

KEYRING_SERVICE = "uniclaw"

# Cached, lazily-probed keyring availability. Probed once because a missing
# backend (Docker, CI) otherwise raises on every secret lookup.
_keyring_state: dict[str, bool] = {"checked": False, "usable": False}


def reset_keyring_cache() -> None:
    """Reset the cached keyring-availability probe.

    Intended for tests that patch the keyring backend; production code never
    needs to call this.
    """
    _keyring_state["checked"] = False
    _keyring_state["usable"] = False


def keyring_available() -> bool:
    """Return True if a usable (non-fail) keyring backend is present.

    The result is cached after the first probe. Returns False when ``keyring``
    is not installed or only the no-op ``fail.Keyring`` backend is available
    (the typical case inside containers).
    """
    if not _keyring_state["checked"]:
        _keyring_state["checked"] = True
        try:
            import keyring
            from keyring.backends import fail

            backend = keyring.get_keyring()
            _keyring_state["usable"] = not isinstance(backend, fail.Keyring)
        except Exception:
            _keyring_state["usable"] = False
    return _keyring_state["usable"]


def _keyring_get(name: str) -> str | None:
    """Fetch ``name`` from the OS keyring, or None if absent/unavailable."""
    if not name or not keyring_available():
        return None
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, name) or None
    except Exception:
        return None


def store_secret(name: str, value: str) -> bool:
    """Store ``value`` under ``name`` in OS keyring. Returns False if unavailable."""
    if not name or not value or not keyring_available():
        return False
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, name, value)
        return True
    except Exception:
        return False


def known_secret_env_names() -> set[str]:
    """Return the upper-case env var names UniClaw treats as secrets.

    A field is considered a secret if the ``Settings`` model declares both
    ``<field>`` and ``<field>_encrypted`` — the presence of an encrypted twin
    is the model's own declaration that the value is sensitive. Deriving the
    set from the model (rather than a hand-maintained list) means new provider
    secrets are covered automatically with no second registry to update.
    """
    from .config import Settings

    fields = set(Settings.model_fields)
    suffix = "_encrypted"
    return {
        field[: -len(suffix)].upper()
        for field in fields
        if field.endswith(suffix) and field[: -len(suffix)] in fields
    }


def resolve_secret(
    name: str,
    *,
    encrypted: str = "",
    plain: str = "",
    decrypt: Callable[[str], str] | None = None,
) -> str:
    """Resolve the value of secret ``name`` using the keyring→Fernet→plaintext chain.

    Args:
        name: The env var name (e.g. ``KIA_PASSWORD``) used as the keyring key.
        encrypted: The Fernet ciphertext from ``<NAME>_ENCRYPTED``, if set.
        plain: The plaintext fallback from ``<NAME>``, if set.
        decrypt: Callable that decrypts ``encrypted``. Required only when
            ``encrypted`` is non-empty.

    Returns:
        The resolved secret value, or an empty string if no source has a value.
    """
    value = _keyring_get(name)
    if value:
        return value
    if encrypted:
        if decrypt is None:
            raise ValueError(f"{name}_ENCRYPTED is set but no decrypt function was provided")
        return decrypt(encrypted)
    return plain
