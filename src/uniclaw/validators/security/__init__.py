"""Auto-discovery of security readiness validators.

Convention: Any .py file in this directory that exports a ReadinessCheck
subclass is automatically loaded and included in readiness checks. Mirrors the
channels/ auto-discovery so security checks can be added by dropping in a file.
"""

import importlib.util
import inspect
from pathlib import Path

from uniclaw.validators.base import ReadinessCheck


def _load_security_validators() -> list[type[ReadinessCheck]]:
    """Auto-discover all ReadinessCheck subclasses in this directory."""
    validators: list[type[ReadinessCheck]] = []
    security_dir = Path(__file__).parent

    for file_path in sorted(security_dir.glob("*.py")):
        if file_path.name.startswith("_"):
            continue

        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(
                f"uniclaw.validators.security.{module_name}",
                file_path,
            )
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                for name, obj in inspect.getmembers(module):
                    if (
                        inspect.isclass(obj)
                        and issubclass(obj, ReadinessCheck)
                        and obj is not ReadinessCheck
                        and not name.startswith("_")
                    ):
                        validators.append(obj)
        except Exception:
            # Silently skip modules that fail to load
            pass

    return validators


# Load validators once at import time
_SECURITY_VALIDATORS = _load_security_validators()


def get_security_validators() -> list[ReadinessCheck]:
    """Get instances of all discovered security validators."""
    return [cls() for cls in _SECURITY_VALIDATORS]
