"""Tests for hash-chained audit log."""

import json

from uniclaw.audit import AuditLog


class TestAuditLog:
    def test_append_event_creates_chain_and_600_permissions(self, tmp_path):
        path = tmp_path / "audit.log"
        audit = AuditLog(path)

        h1 = audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/lock",
            token_type="oauth",
        )
        h2 = audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/unlock",
            token_type="oauth",
        )

        assert h1
        assert h2
        assert h1 != h2

        ok, err, count = audit.verify_chain()
        assert ok is True
        assert err is None
        assert count == 2

        mode = path.stat().st_mode & 0o777
        assert mode == 0o600

    def test_verify_chain_detects_tampering(self, tmp_path):
        path = tmp_path / "audit.log"
        audit = AuditLog(path)
        audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/lock",
            token_type="oauth",
        )

        lines = path.read_text().splitlines()
        rec = json.loads(lines[0])
        rec["event"]["path"] = "/vehicles/v1/unlock"
        path.write_text(json.dumps(rec) + "\n")

        ok, err, count = audit.verify_chain()
        assert ok is False
        assert "invalid entry hash" in (err or "")
        assert count == 1

    def test_verify_chain_detects_broken_link(self, tmp_path):
        path = tmp_path / "audit.log"
        audit = AuditLog(path)
        audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/lock",
            token_type="oauth",
        )
        audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/unlock",
            token_type="oauth",
        )

        lines = path.read_text().splitlines()
        second = json.loads(lines[1])
        second["prev_hash"] = "broken-link"
        lines[1] = json.dumps(second)
        path.write_text("\n".join(lines) + "\n")

        ok, err, count = audit.verify_chain()
        assert ok is False
        assert "broken previous-hash link" in (err or "")
        assert count == 2
