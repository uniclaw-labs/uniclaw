"""Auto-discovery for write-notification backends."""

import importlib.util
import inspect
from pathlib import Path


def _load_backend_classes() -> list[type]:
    classes: list[type] = []
    backends_dir = Path(__file__).parent

    for file_path in sorted(backends_dir.glob("*.py")):
        if file_path.name.startswith("_"):
            continue

        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(
                f"uniclaw.notify_backends.{module_name}",
                file_path,
            )
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                for _name, obj in inspect.getmembers(module):
                    if (
                        inspect.isclass(obj)
                        and obj.__module__ == module.__name__
                        and hasattr(obj, "is_applicable")
                        and hasattr(obj, "send")
                    ):
                        if not _name.startswith("_"):
                            classes.append(obj)
        except Exception:
            pass

    return classes


_BACKEND_CLASSES = _load_backend_classes()


def get_notification_backends(env: dict[str, str]) -> list[object]:
    backends: list[object] = []
    for cls in _BACKEND_CLASSES:
        try:
            backend = cls()
            if backend.is_applicable(env):
                backends.append(backend)
        except Exception:
            continue
    return backends
