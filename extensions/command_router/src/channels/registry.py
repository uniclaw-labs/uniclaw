"""Auto-discovery + dispatch for channel confirm-button renderers.

Convention: any ``.py`` file in this package (other than ``base`` / ``registry``
and ``_``-prefixed files) that exports a ``ConfirmRenderer`` subclass is loaded
automatically and registered under its ``channel`` slug. Adding a channel later
means dropping in one file — no edits here.
"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

from .base import ConfirmCallback, ConfirmRenderer, numbered_confirm_text, parse_text_reply

_SKIP = {"base", "registry"}


def _load_renderers() -> dict[str, ConfirmRenderer]:
    """Discover ConfirmRenderer subclasses and index them by channel slug."""
    renderers: dict[str, ConfirmRenderer] = {}
    package_dir = Path(__file__).parent

    for file_path in sorted(package_dir.glob("*.py")):
        if file_path.name.startswith("_") or file_path.stem in _SKIP:
            continue

        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(
                f"{__package__}.{module_name}",
                file_path,
            )
            if not (spec and spec.loader):
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            for name, obj in inspect.getmembers(module):
                if (
                    inspect.isclass(obj)
                    and issubclass(obj, ConfirmRenderer)
                    and obj is not ConfirmRenderer
                    and not name.startswith("_")
                ):
                    instance = obj()
                    if instance.channel:
                        renderers[instance.channel] = instance
        except Exception:
            # Silently skip modules that fail to load
            pass

    return renderers


_RENDERERS = _load_renderers()


def get_confirm_renderers() -> dict[str, ConfirmRenderer]:
    """Return all discovered renderers keyed by channel slug."""
    return dict(_RENDERERS)


def get_confirm_renderer(channel: str) -> ConfirmRenderer | None:
    """Return the renderer for ``channel``, or ``None`` for the text fallback."""
    if not channel:
        return None
    return _RENDERERS.get(channel.strip().lower())


def render_confirm(
    channel: str,
    intent_id: str,
    action_label: str,
    vehicle_label: str,
) -> dict:
    """Render a confirmation surface for ``channel``.

    Returns the adapter's channel-native payload when one matches, otherwise a
    universal numbered-text payload that renders on any channel.
    """
    renderer = get_confirm_renderer(channel)
    if renderer is not None:
        return renderer.render(intent_id, action_label, vehicle_label)
    return {
        "channel": "text",
        "intent_id": intent_id,
        "text": numbered_confirm_text(action_label, vehicle_label),
    }


def parse_confirm_reply(text: str, channel: str = "") -> ConfirmCallback | None:
    """Parse an inbound reply into a confirm/cancel decision.

    Uses the channel adapter's parser when one matches, falling back to the
    universal button-payload + typed-keyword parser.
    """
    renderer = get_confirm_renderer(channel)
    if renderer is not None:
        return renderer.parse(text)
    return parse_text_reply(text)
