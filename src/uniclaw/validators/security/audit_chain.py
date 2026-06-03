"""Audit log hash-chain integrity readiness validator."""

from pathlib import Path

from uniclaw.audit import AuditLog
from uniclaw.validators.base import CheckResult, ReadinessCheck


class AuditChainCheck(ReadinessCheck):
    """Validate the append-only audit log chain when a log file is present."""

    @property
    def name(self) -> str:
        return "Audit chain"

    def _path(self, env: dict[str, str]) -> Path:
        return Path(env.get("AUDIT_LOG_PATH", "/app/secrets/audit.log"))

    def is_applicable(self, env: dict[str, str]) -> bool:
        audit_path = self._path(env)
        if "AUDIT_LOG_PATH" in env:
            return True
        return audit_path.exists()

    def check(self, env: dict[str, str]) -> CheckResult:
        audit_path = self._path(env)
        if not audit_path.exists():
            return CheckResult(
                name=self.name,
                passed=False,
                error=f"Audit log not found at {audit_path}",
            )

        ok, error, count = AuditLog(audit_path).verify_chain()
        if not ok:
            return CheckResult(name=self.name, passed=False, error=error)

        return CheckResult(
            name=self.name,
            passed=True,
            details=f"Hash chain verified ({count} record(s))",
        )
