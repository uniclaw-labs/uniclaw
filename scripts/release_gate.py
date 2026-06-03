#!/usr/bin/env python3
"""Release gate: secret max-age + audit-chain integrity.

Run before tagging a production release. The gate fails (exit 1) when either:

* a tracked secret is older than ``SECRET_MAX_AGE_DAYS`` (per the rotation
  state written by ``uniclaw.rotate_key``), or
* the hash-chained audit log fails integrity verification.

When the rotation-state file or audit log is absent — for example in a clean
CI checkout that carries no deployment state — the corresponding check is
skipped rather than failed, so the gate stays green where there is nothing to
verify while still enforcing in environments that do carry state.

Usage:
  python scripts/release_gate.py
  python scripts/release_gate.py --max-age-days 30 \
      --secret-state secrets/secret_rotation_state.json \
      --audit-log secrets/audit.log
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

# Allow importing the uniclaw package when run from the repo root.
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from uniclaw.audit import AuditLog
from uniclaw.secret_rotation import load_rotation_state

DEFAULT_MAX_AGE_DAYS = 90
DEFAULT_SECRET_STATE = "secrets/secret_rotation_state.json"
DEFAULT_AUDIT_LOG = "secrets/audit.log"


def check_secret_age(
    state_path: str | Path,
    max_age_days: int,
    now: int | None = None,
) -> tuple[bool, list[str]]:
    """Return (ok, problems) for secrets older than ``max_age_days``.

    A missing state file is not a failure — it means no rotation history is
    available to evaluate (skipped).
    """
    state = load_rotation_state(state_path)
    if not state:
        return True, []
    now = int(now if now is not None else time.time())
    max_age_seconds = max_age_days * 86400
    problems: list[str] = []
    for var_name, last_rotated in sorted(state.items()):
        age_days = (now - int(last_rotated)) // 86400
        if now - int(last_rotated) > max_age_seconds:
            problems.append(f"{var_name} last rotated {age_days}d ago (max {max_age_days}d)")
    return (not problems), problems


def check_audit_chain(audit_log_path: str | Path) -> tuple[bool, list[str]]:
    """Return (ok, problems) for audit-chain integrity.

    A missing log verifies as an empty (valid) chain.
    """
    ok, error, _count = AuditLog(audit_log_path).verify_chain()
    if ok:
        return True, []
    return False, [f"audit chain broken: {error}"]


def run_release_gate(
    *,
    secret_state_path: str | Path,
    audit_log_path: str | Path,
    max_age_days: int,
    now: int | None = None,
) -> tuple[bool, list[str]]:
    """Run all gate checks. Returns (passed, list_of_problems)."""
    problems: list[str] = []
    _, age_problems = check_secret_age(secret_state_path, max_age_days, now=now)
    problems.extend(age_problems)
    _, chain_problems = check_audit_chain(audit_log_path)
    problems.extend(chain_problems)
    return (not problems), problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="release_gate.py",
        description="Fail the release on stale secrets or a broken audit chain.",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=int(os.environ.get("SECRET_MAX_AGE_DAYS", DEFAULT_MAX_AGE_DAYS)),
        help="Maximum allowed secret age in days (default 90 or SECRET_MAX_AGE_DAYS).",
    )
    parser.add_argument(
        "--secret-state",
        default=os.environ.get("SECRET_STATE_PATH", DEFAULT_SECRET_STATE),
        help="Path to the rotation-state JSON file.",
    )
    parser.add_argument(
        "--audit-log",
        default=os.environ.get("AUDIT_LOG_PATH", DEFAULT_AUDIT_LOG),
        help="Path to the hash-chained audit log.",
    )
    args = parser.parse_args(argv)

    passed, problems = run_release_gate(
        secret_state_path=args.secret_state,
        audit_log_path=args.audit_log,
        max_age_days=args.max_age_days,
    )

    print("\n=== Release Gate: secret age + audit chain ===\n")
    if passed:
        print("✓ Release gate passed")
        return 0

    print(f"✗ Release gate failed ({len(problems)} problem(s)):")
    for problem in problems:
        print(f"  • {problem}")
    print()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
