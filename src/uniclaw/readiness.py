"""Readiness validation orchestrator.

Runs all applicable validators and returns a comprehensive report.

Can be called as:
  python -m uniclaw.readiness
"""

from dataclasses import dataclass
from os import environ as env_dict

from uniclaw.validators.base import CheckResult, ReadinessCheck
from uniclaw.validators.channels import get_channel_validators
from uniclaw.validators.network import get_network_validators
from uniclaw.validators.security import get_security_validators
from uniclaw.validators.vehicles import VehicleProviderReadinessCheck


@dataclass
class ReadinessReport:
    """Overall readiness status and individual check results."""

    passed: bool
    checks: list[CheckResult]

    def to_dict(self) -> dict:
        """Convert to dict for JSON serialization."""
        return {
            "passed": self.passed,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "error": c.error,
                    "details": c.details,
                }
                for c in self.checks
            ],
        }


def get_all_validators() -> list[ReadinessCheck]:
    """Get all validators: vehicle + channel + security validators."""
    validators: list[ReadinessCheck] = [
        VehicleProviderReadinessCheck(),
    ]
    validators.extend(get_channel_validators())
    validators.extend(get_network_validators())
    validators.extend(get_security_validators())
    return validators


def run_readiness_checks(env: dict[str, str] | None = None) -> ReadinessReport:
    """Run all applicable readiness checks.

    Args:
        env: Environment dict. If None, uses os.environ.

    Returns:
        ReadinessReport with passed status and all check results.
    """
    if env is None:
        env = dict(env_dict)

    validators = get_all_validators()
    results: list[CheckResult] = []

    # Run checks sequentially for simplicity
    # (can be parallelized later if needed)
    for validator in validators:
        if validator.is_applicable(env):
            result = validator.check(env)
            results.append(result)

    # Report passes only if all applicable checks passed
    passed = all(result.passed for result in results)

    return ReadinessReport(passed=passed, checks=results)


if __name__ == "__main__":
    import sys

    report = run_readiness_checks()

    # Print results
    print("\n=== Readiness Check Results ===\n")
    for check in report.checks:
        print(f"  {check}")
    print()

    if report.passed:
        print("✓ All readiness checks passed")
        sys.exit(0)
    else:
        failed_checks = [c for c in report.checks if not c.passed]
        print(f"✗ {len(failed_checks)} check(s) failed")
        sys.exit(1)
