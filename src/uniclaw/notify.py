"""Out-of-band write-action notifications."""

from __future__ import annotations

from dataclasses import dataclass

from .notify_backends import get_notification_backends


@dataclass
class WriteNotificationEvent:
    actor: str
    scope: str
    method: str
    path: str
    token_type: str
    ts: int


class WriteNotifier:
    """Dispatches write-action notifications to all applicable backends."""

    def __init__(self, backends: list[object]) -> None:
        self._backends = backends

    def notify(self, event: WriteNotificationEvent) -> int:
        sent = 0
        for backend in self._backends:
            try:
                backend.send(event)
                sent += 1
            except Exception:
                # Best-effort only; write operations must never be blocked.
                continue
        return sent


def build_write_notifier(env: dict[str, str]) -> WriteNotifier:
    """Build notifier using auto-discovered backends applicable to env."""
    return WriteNotifier(get_notification_backends(env))
