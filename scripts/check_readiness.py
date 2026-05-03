#!/usr/bin/env python3
"""Readiness check CLI script.

Usage:
  python check_readiness.py [VEHICLE_API_URL] [--setup]

  VEHICLE_API_URL   Override VEHICLE_API_URL env var.
  --setup           Setup mode: print results but always exit 0.
                    Use during install — authentication is a user action,
                    not a fatal install error. Strict exit codes are for
                    runtime health (GET /readiness, bin/status --deep).
"""

import os
import sys
from pathlib import Path

# Add src to path so we can import uniclaw
src_path = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(src_path))

from uniclaw.readiness import run_readiness_checks


def main():
    """Run readiness checks and exit with appropriate code."""
    args = sys.argv[1:]
    setup_mode = "--setup" in args
    url_args = [a for a in args if not a.startswith("--")]

    env = dict(os.environ)
    if url_args:
        env["VEHICLE_API_URL"] = url_args[0]

    report = run_readiness_checks(env)

    print("\n=== Readiness Check Results ===\n")
    for check in report.checks:
        print(f"  {check}")
    print()

    if report.passed:
        print("✓ All readiness checks passed")
        return 0

    failed_checks = [c for c in report.checks if not c.passed]

    if setup_mode:
        # In setup mode, failures are next-step instructions, not fatal errors.
        # Authentication and channel configuration happen after install.
        print(f"  {len(failed_checks)} check(s) need attention — complete these after setup:")
        for check in failed_checks:
            print(f"    • {check.name}: {check.error}")
        print()
        return 0
    else:
        print(f"✗ {len(failed_checks)} check(s) failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())

