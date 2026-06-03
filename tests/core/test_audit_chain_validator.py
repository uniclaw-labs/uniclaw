"""Tests for audit-chain readiness validator."""

from uniclaw.audit import AuditLog
from uniclaw.validators.security.audit_chain import AuditChainCheck


class TestAuditChainCheck:
    def test_not_applicable_when_default_path_missing(self):
        check = AuditChainCheck()
        assert check.is_applicable({}) is False

    def test_applicable_when_path_explicitly_set(self, tmp_path):
        check = AuditChainCheck()
        env = {"AUDIT_LOG_PATH": str(tmp_path / "audit.log")}
        assert check.is_applicable(env) is True

    def test_fails_when_explicit_path_missing(self, tmp_path):
        check = AuditChainCheck()
        env = {"AUDIT_LOG_PATH": str(tmp_path / "missing.log")}
        result = check.check(env)
        assert result.passed is False
        assert "not found" in (result.error or "")

    def test_passes_with_valid_chain(self, tmp_path):
        path = tmp_path / "audit.log"
        audit = AuditLog(path)
        audit.append_event(
            actor="desktop-test",
            scope="vehicles:write",
            method="POST",
            path="/vehicles/v1/lock",
            token_type="oauth",
        )

        check = AuditChainCheck()
        env = {"AUDIT_LOG_PATH": str(path)}
        result = check.check(env)
        assert result.passed is True
        assert "Hash chain verified" in (result.details or "")

    def test_fails_with_tampered_chain(self, tmp_path):
        path = tmp_path / "audit.log"
        path.write_text(
            '{"entry_hash":"x","event":{"actor":"a","method":"POST","path":"/x","scope":"vehicles:write","token_type":"oauth","ts":1},"prev_hash":""}\n'
        )

        check = AuditChainCheck()
        env = {"AUDIT_LOG_PATH": str(path)}
        result = check.check(env)
        assert result.passed is False
