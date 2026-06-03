"""Unit tests for the keyring-first secret resolver."""

import pytest

from uniclaw import secret_resolver
from uniclaw.secret_resolver import (
    KEYRING_SERVICE,
    keyring_available,
    reset_keyring_cache,
    resolve_secret,
    store_secret,
)


@pytest.fixture(autouse=True)
def _reset_cache():
    """Ensure each test starts with an un-probed keyring cache."""
    reset_keyring_cache()
    yield
    reset_keyring_cache()


class TestResolveSecret:
    def test_returns_plain_when_only_plain_set(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: None)
        assert resolve_secret("KIA_PASSWORD", plain="pw") == "pw"

    def test_returns_empty_when_nothing_set(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: None)
        assert resolve_secret("KIA_PASSWORD") == ""

    def test_decrypts_encrypted_when_no_plain(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: None)
        result = resolve_secret("KIA_PASSWORD", encrypted="cipher", decrypt=lambda c: f"plain:{c}")
        assert result == "plain:cipher"

    def test_encrypted_without_decrypt_raises(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: None)
        with pytest.raises(ValueError, match="no decrypt function"):
            resolve_secret("KIA_PASSWORD", encrypted="cipher")

    def test_keyring_takes_precedence_over_encrypted_and_plain(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: "from-keyring")
        result = resolve_secret(
            "KIA_PASSWORD",
            encrypted="cipher",
            plain="pw",
            decrypt=lambda c: "from-fernet",
        )
        assert result == "from-keyring"

    def test_encrypted_takes_precedence_over_plain(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "_keyring_get", lambda name: None)
        result = resolve_secret(
            "KIA_PASSWORD", encrypted="cipher", plain="pw", decrypt=lambda c: "from-fernet"
        )
        assert result == "from-fernet"


class TestKeyringAvailability:
    def test_unavailable_when_keyring_missing(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def _no_keyring(name, *args, **kwargs):
            if name == "keyring" or name.startswith("keyring."):
                raise ImportError("no keyring")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _no_keyring)
        assert keyring_available() is False
        assert secret_resolver._keyring_get("KIA_PASSWORD") is None

    def test_unavailable_with_fail_backend(self, monkeypatch):
        import keyring
        from keyring.backends import fail

        monkeypatch.setattr(keyring, "get_keyring", lambda: fail.Keyring())
        assert keyring_available() is False

    def test_available_with_real_backend(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        assert keyring_available() is True

    def test_probe_is_cached(self, monkeypatch):
        import keyring

        calls = {"n": 0}

        class _DummyBackend:
            pass

        def _get_keyring():
            calls["n"] += 1
            return _DummyBackend()

        monkeypatch.setattr(keyring, "get_keyring", _get_keyring)
        keyring_available()
        keyring_available()
        assert calls["n"] == 1


class TestKeyringGet:
    def test_returns_value_from_backend(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        seen = {}

        def _get_password(service, name):
            seen["service"] = service
            seen["name"] = name
            return "secret-value"

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        monkeypatch.setattr(keyring, "get_password", _get_password)
        assert secret_resolver._keyring_get("KIA_PASSWORD") == "secret-value"
        assert seen == {"service": KEYRING_SERVICE, "name": "KIA_PASSWORD"}

    def test_empty_string_treated_as_absent(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        monkeypatch.setattr(keyring, "get_password", lambda s, n: "")
        assert secret_resolver._keyring_get("KIA_PASSWORD") is None

    def test_backend_exception_returns_none(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        def _boom(service, name):
            raise RuntimeError("backend exploded")

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        monkeypatch.setattr(keyring, "get_password", _boom)
        assert secret_resolver._keyring_get("KIA_PASSWORD") is None

    def test_empty_name_returns_none(self):
        assert secret_resolver._keyring_get("") is None


class TestStoreSecret:
    def test_stores_when_backend_available(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        seen = {}

        def _set_password(service, name, value):
            seen["service"] = service
            seen["name"] = name
            seen["value"] = value

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        monkeypatch.setattr(keyring, "set_password", _set_password)
        assert store_secret("KIA_PASSWORD", "pw") is True
        assert seen == {"service": KEYRING_SERVICE, "name": "KIA_PASSWORD", "value": "pw"}

    def test_returns_false_when_backend_unavailable(self, monkeypatch):
        monkeypatch.setattr(secret_resolver, "keyring_available", lambda: False)
        assert store_secret("KIA_PASSWORD", "pw") is False

    def test_returns_false_on_backend_error(self, monkeypatch):
        import keyring

        class _DummyBackend:
            pass

        monkeypatch.setattr(keyring, "get_keyring", lambda: _DummyBackend())
        monkeypatch.setattr(
            keyring, "set_password", lambda *_args: (_ for _ in ()).throw(RuntimeError)
        )
        assert store_secret("KIA_PASSWORD", "pw") is False
