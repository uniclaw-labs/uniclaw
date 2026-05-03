"""Base classes for readiness validators."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from os import environ as env_dict
from typing import Optional


@dataclass
class CheckResult:
    """Result of a single readiness check."""

    name: str
    passed: bool
    error: Optional[str] = None
    details: Optional[str] = None

    def __repr__(self) -> str:
        status = "✓" if self.passed else "✗"
        msg = f"{status} {self.name}"
        if self.error:
            msg += f" ({self.error})"
        elif self.details:
            msg += f" ({self.details})"
        return msg


class ReadinessCheck(ABC):
    """Abstract base for readiness validators.
    
    Each check declares:
    - name: human-readable identifier
    - is_applicable(env): returns True only when relevant env vars are present
    - check(env) -> CheckResult: performs the actual validation
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name of this check."""
        pass

    @abstractmethod
    def is_applicable(self, env: dict[str, str]) -> bool:
        """Return True if this check should run given the environment."""
        pass

    @abstractmethod
    def check(self, env: dict[str, str]) -> CheckResult:
        """Execute the readiness check. Must return CheckResult."""
        pass
