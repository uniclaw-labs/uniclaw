"""Tests for the release-gate script (secret age + audit-chain integrity)."""

import importlib.util
import time
from pathlib import Path

import pytest

from uniclaw.audit import AuditLog
from uniclaw.secret_rotation import record_rotation

_GATE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "release_gate.py"


def _load_gate():
    spec = importlib.util.spec_from_file_location("release_gate", _GATE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


gate = _load_gate()


class TestSecretAge:
    def test_missing_state_is_skipped(self, tmp_path):
        ok, problems = gate.check_secret_age(tmp_path / "absent.json", 90)
        assert ok is True
        assert problems == []

    def test_fresh_secret_passes(self, tmp_path):
        state = tmp_path / "state.json"
        record_rotation(state, "OAUTH_JWT_SECRET")
        ok, problems = gate.check_secret_age(state, 90)
        assert ok is True
        assert problems == []

    def test_stale_secret_fails(self, tmp_path):
        state = tmp_path / "state.json"
        old_ts = int(time.time()) - 100 * 86400
        record_rotation(state, "OAUTH_JWT_SECRET", ts=old_ts)
        ok, problems = gate.check_secret_age(state, 90)
        assert ok is False
        assert any("OAUTH_JWT_SECRET" in p for p in problems)


class TestAuditChain:
    def test_missing_log_passes(self, tmp_path):
        ok, problems = gate.check_audit_chain(tmp_path / "absent.log")
        assert ok is True
        assert problems == []

    def test_intact_chain_passes(self, tmp_path):
        log_path = tmp_path / "audit.log"
        audit = AuditLog(log_path)
        audit.append_event(
            actor="zeroclaw", scope="vehicles:write", method="POST", path="/x", token_type="oauth"
        )
        ok, problems = gate.check_audit_chain(log_path)
        assert ok is True
        assert problems == []

    def test_tampered_chain_fails(self, tmp_path):
        log_path = tmp_path / "audit.log"
        audit = AuditLog(log_path)
        audit.append_event(
            actor="zeroclaw", scope="vehicles:write", method="POST", path="/x", token_type="oauth"
        )
        # Corrupt the recorded event so its hash no longer matches.
        text = log_path.read_text().replace("/x", "/tampered")
        log_path.write_text(text)
        ok, problems = gate.check_audit_chain(log_path)
        assert ok is False
        assert problems


class TestRunReleaseGate:
    def test_all_clear_passes(self, tmp_path):
        passed, problems = gate.run_release_gate(
            secret_state_path=tmp_path / "absent.json",
            audit_log_path=tmp_path / "absent.log",
            max_age_days=90,
        )
        assert passed is True
        assert problems == []

    def test_aggregates_problems(self, tmp_path):
        state = tmp_path / "state.json"
        record_rotation(state, "OAUTH_JWT_SECRET", ts=int(time.time()) - 100 * 86400)
        log_path = tmp_path / "audit.log"
        AuditLog(log_path).append_event(
            actor="a", scope="vehicles:write", method="POST", path="/x", token_type="oauth"
        )
        log_path.write_text(log_path.read_text().replace("/x", "/tampered"))

        passed, problems = gate.run_release_gate(
            secret_state_path=state,
            audit_log_path=log_path,
            max_age_days=90,
        )
        assert passed is False
        assert len(problems) == 2


class TestMain:
    def test_main_passes_with_no_state(self, tmp_path, capsys):
        code = gate.main(
            [
                "--secret-state",
                str(tmp_path / "absent.json"),
                "--audit-log",
                str(tmp_path / "absent.log"),
            ]
        )
        assert code == 0
        assert "passed" in capsys.readouterr().out

    def test_main_fails_on_stale_secret(self, tmp_path, capsys):
        state = tmp_path / "state.json"
        record_rotation(state, "OAUTH_JWT_SECRET", ts=int(time.time()) - 200 * 86400)
        code = gate.main(
            [
                "--secret-state",
                str(state),
                "--audit-log",
                str(tmp_path / "absent.log"),
                "--max-age-days",
                "30",
            ]
        )
        assert code == 1
        assert "failed" in capsys.readouterr().out


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
