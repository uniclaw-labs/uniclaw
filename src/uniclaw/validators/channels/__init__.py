"""Auto-discovery of channel readiness validators.

Convention: Any .py file in this directory that exports a ReadinessCheck subclass
is automatically loaded and included in readiness checks.
"""

import importlib
import inspect
import os
from pathlib import Path

from uniclaw.validators.base import ReadinessCheck


def _load_channel_validators() -> list[type[ReadinessCheck]]:
    """Auto-discover all ReadinessCheck subclasses in this directory.
    
    Loads all .py files in channels/ directory and extracts ReadinessCheck subclasses.
    """
    validators: list[type[ReadinessCheck]] = []
    channels_dir = Path(__file__).parent

    for file_path in sorted(channels_dir.glob("*.py")):
        if file_path.name.startswith("_"):
            continue

        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(
                f"uniclaw.validators.channels.{module_name}",
                file_path,
            )
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                # Extract all ReadinessCheck subclasses from the module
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
_CHANNEL_VALIDATORS = _load_channel_validators()


def get_channel_validators() -> list[ReadinessCheck]:
    """Get instances of all discovered channel validators."""
    return [cls() for cls in _CHANNEL_VALIDATORS]
