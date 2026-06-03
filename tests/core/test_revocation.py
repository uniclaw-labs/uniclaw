"""Unit tests for the in-memory JWT revocation store."""

import time

from uniclaw.revocation import RevocationStore


class TestRevokeJti:
    def test_unknown_jti_is_not_revoked(self):
        store = RevocationStore()
        assert store.is_revoked(jti="abc", client_id=None, iat=None) is False

    def test_revoked_jti_is_revoked(self):
        store = RevocationStore()
        store.revoke_jti("abc", int(time.time()) + 3600)
        assert store.is_revoked(jti="abc", client_id=None, iat=None) is True

    def test_other_jti_unaffected(self):
        store = RevocationStore()
        store.revoke_jti("abc", int(time.time()) + 3600)
        assert store.is_revoked(jti="xyz", client_id=None, iat=None) is False

    def test_empty_jti_is_noop(self):
        store = RevocationStore()
        store.revoke_jti("", int(time.time()) + 3600)
        assert store.is_revoked(jti="", client_id=None, iat=None) is False

    def test_expired_jti_entry_is_pruned_and_not_revoked(self):
        store = RevocationStore()
        store.revoke_jti("abc", int(time.time()) - 10)  # already expired
        assert store.is_revoked(jti="abc", client_id=None, iat=None) is False


class TestRevokeClient:
    def test_token_issued_before_cutoff_is_revoked(self):
        store = RevocationStore()
        now = int(time.time())
        cutoff = store.revoke_client("zeroclaw", now)
        # A token issued at or before the cutoff is revoked.
        assert store.is_revoked(jti="j1", client_id="zeroclaw", iat=cutoff) is True
        assert store.is_revoked(jti="j2", client_id="zeroclaw", iat=cutoff - 5) is True

    def test_token_issued_after_cutoff_is_valid(self):
        store = RevocationStore()
        now = int(time.time())
        store.revoke_client("zeroclaw", now)
        assert store.is_revoked(jti="j3", client_id="zeroclaw", iat=now + 5) is False

    def test_other_client_unaffected(self):
        store = RevocationStore()
        now = int(time.time())
        store.revoke_client("zeroclaw", now)
        assert store.is_revoked(jti="j4", client_id="alexa", iat=now - 100) is False

    def test_default_cutoff_is_now(self):
        store = RevocationStore()
        cutoff = store.revoke_client("zeroclaw")
        assert abs(cutoff - int(time.time())) <= 1

    def test_cutoff_is_monotonic(self):
        store = RevocationStore()
        store.revoke_client("zeroclaw", 1000)
        # A lower cutoff must not move the bar backwards.
        store.revoke_client("zeroclaw", 500)
        assert store.is_revoked(jti="j", client_id="zeroclaw", iat=800) is True
        assert store.is_revoked(jti="j", client_id="zeroclaw", iat=1500) is False
