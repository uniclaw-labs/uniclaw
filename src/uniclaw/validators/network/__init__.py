"""Auto-discovery of network readiness validators.

Convention: Any .py file in this directory that exports a ReadinessCheck
subclass is automatically loaded and included in readiness checks. Mirrors the
security/ and channels/ auto-discovery so network checks can be added by
dropping in a file.
"""

import importlib.util
import inspect
from pathlib import Path

from uniclaw.validators.base import ReadinessCheck


def _load_network_validators() -> list[type[ReadinessCheck]]:
    """Auto-discover all ReadinessCheck subclasses in this directory."""
    validators: list[type[ReadinessCheck]] = []
    network_dir = Path(__file__).parent

    for file_path in sorted(network_dir.glob("*.py")):
        if file_path.name.startswith("_"):
            continue

        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(
                f"uniclaw.validators.network.{module_name}",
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
_NETWORK_VALIDATORS = _load_network_validators()


def get_network_validators() -> list[ReadinessCheck]:
    """Get instances of all discovered network validators."""
    return [cls() for cls in _NETWORK_VALIDATORS]
