"""Append-only hash-chained audit log for write actions."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path


class AuditLog:
    """Maintains an append-only JSONL audit log with hash chaining."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    @staticmethod
    def _hash_entry(prev_hash: str, payload: dict[str, object]) -> str:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(f"{prev_hash}\n{serialized}".encode()).hexdigest()

    def _ensure_parent(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load_last_hash_locked(self) -> str:
        if not self.path.exists():
            return ""
        last_line = ""
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last_line = line
        if not last_line:
            return ""
        try:
            rec = json.loads(last_line)
            return str(rec.get("entry_hash", ""))
        except Exception:
            return ""

    def append_event(
        self,
        *,
        actor: str,
        scope: str,
        method: str,
        path: str,
        token_type: str,
    ) -> str:
        """Append a write audit event and return its entry hash."""
        payload = {
            "ts": int(time.time()),
            "actor": actor,
            "scope": scope,
            "method": method,
            "path": path,
            "token_type": token_type,
        }

        with self._lock:
            self._ensure_parent()
            prev_hash = self._load_last_hash_locked()
            entry_hash = self._hash_entry(prev_hash, payload)
            record = {
                "prev_hash": prev_hash,
                "entry_hash": entry_hash,
                "event": payload,
            }
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, sort_keys=True) + "\n")
            self.path.chmod(0o600)
            return entry_hash

    def verify_chain(self) -> tuple[bool, str | None, int]:
        """Verify chain integrity. Returns (ok, error, record_count)."""
        if not self.path.exists():
            return True, None, 0

        expected_prev = ""
        count = 0
        try:
            with self.path.open("r", encoding="utf-8") as f:
                for idx, line in enumerate(f, start=1):
                    stripped = line.strip()
                    if not stripped:
                        continue
                    count += 1
                    rec = json.loads(stripped)
                    prev_hash = str(rec.get("prev_hash", ""))
                    entry_hash = str(rec.get("entry_hash", ""))
                    payload = rec.get("event", {})
                    if prev_hash != expected_prev:
                        return False, f"broken previous-hash link at line {idx}", count
                    computed = self._hash_entry(prev_hash, payload)
                    if entry_hash != computed:
                        return False, f"invalid entry hash at line {idx}", count
                    expected_prev = entry_hash
        except Exception as e:
            return False, f"unreadable audit log: {e}", count
        return True, None, count
