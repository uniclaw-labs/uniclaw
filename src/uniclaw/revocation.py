"""In-memory JWT revocation store.

Short-lived access tokens (15-minute expiry) limit the damage of a leaked
token, but expiry alone cannot kill a token *now*. The revocation store
provides an immediate kill switch — the real "expire this token now" control
described in the Layer 2 design (docs/security-design.md).

Two revocation modes:
  - Per-token: revoke a single ``jti`` (e.g. a token observed in a log leak).
  - Per-client: revoke every token issued before a cutoff for one client
    (e.g. after rotating a client secret). Implemented as a monotonically
    increasing cutoff timestamp — any token with ``iat`` <= cutoff is rejected.

The store is in-memory and therefore scoped to the running service process.
This matches the deployment model: a single FastAPI process owns the auth
boundary, and the revoke admin endpoint mutates that same process's store.
Expired ``jti`` entries are pruned lazily so the set cannot grow unbounded.
"""

from __future__ import annotations

import threading
import time


class RevocationStore:
    """Thread-safe registry of revoked JWT ids and per-client cutoffs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # jti -> expiry epoch seconds (kept until expiry, then pruned)
        self._revoked_jti: dict[str, int] = {}
        # client_id -> cutoff epoch seconds; tokens with iat <= cutoff are revoked
        self._client_cutoff: dict[str, int] = {}

    def revoke_jti(self, jti: str, exp: int) -> None:
        """Revoke a single token by its ``jti``.

        ``exp`` is the token's expiry so the entry can be pruned once the token
        would have expired anyway.
        """
        if not jti:
            return
        with self._lock:
            self._revoked_jti[jti] = int(exp)

    def revoke_client(self, client_id: str, cutoff: int | None = None) -> int:
        """Revoke all tokens for a client issued at or before ``cutoff``.

        Defaults to the current time, invalidating every currently-live token
        for that client. Returns the cutoff applied.
        """
        if cutoff is None:
            cutoff = int(time.time())
        with self._lock:
            existing = self._client_cutoff.get(client_id, 0)
            self._client_cutoff[client_id] = max(existing, int(cutoff))
        return int(cutoff)

    def is_revoked(self, *, jti: str | None, client_id: str | None, iat: int | None) -> bool:
        """Return True if a token is revoked by jti or by a client cutoff."""
        now = int(time.time())
        with self._lock:
            self._prune_locked(now)
            if jti and jti in self._revoked_jti:
                return True
            if client_id is not None and iat is not None:
                cutoff = self._client_cutoff.get(client_id)
                if cutoff is not None and int(iat) <= cutoff:
                    return True
        return False

    def _prune_locked(self, now: int) -> None:
        """Drop jti entries whose tokens have already expired. Caller holds lock."""
        expired = [j for j, exp in self._revoked_jti.items() if exp <= now]
        for j in expired:
            del self._revoked_jti[j]
