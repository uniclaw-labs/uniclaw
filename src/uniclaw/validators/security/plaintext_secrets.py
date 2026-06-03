"""Strict plaintext-secret readiness check.

Fails readiness when any known secret is present in the environment as
plaintext (i.e. via its bare env var rather than the keyring or a
``<NAME>_ENCRYPTED`` Fernet value). This enforces the "no plaintext secrets at
rest" guarantee: secrets must live in the OS keyring or be Fernet-encrypted.

Only the *names* of offending variables are ever reported — never their values.
"""

from uniclaw.secret_resolver import known_secret_env_names
from uniclaw.validators.base import CheckResult, ReadinessCheck


class PlaintextSecretsCheck(ReadinessCheck):
    """Fail readiness if any secret is stored as plaintext in the environment."""

    @property
    def name(self) -> str:
        return "Secret hygiene"

    def _offending(self, env: dict[str, str]) -> list[str]:
        """Return sorted names of secret env vars that hold a plaintext value."""
        names = known_secret_env_names()
        return sorted(name for name in names if env.get(name, "").strip())

    def is_applicable(self, env: dict[str, str]) -> bool:
        """Applicable only when at least one plaintext secret is present.

        Returning False for clean environments keeps the check inert (and thus
        passing) until there is an actual plaintext secret to flag.
        """
        return bool(self._offending(env))

    def check(self, env: dict[str, str]) -> CheckResult:
        """Fail if plaintext secrets are present; report names only."""
        offending = self._offending(env)
        if not offending:
            return CheckResult(
                name=self.name,
                passed=True,
                details="No plaintext secrets at rest",
            )
        return CheckResult(
            name=self.name,
            passed=False,
            error=(
                f"{len(offending)} plaintext secret(s) at rest; "
                "store them in the OS keyring or use the *_ENCRYPTED form"
            ),
            details="Plaintext env vars: " + ", ".join(offending),
        )
