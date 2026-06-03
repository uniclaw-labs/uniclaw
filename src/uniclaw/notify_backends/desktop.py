"""Desktop push backend via webhook callback."""

import requests


class DesktopWebhookNotificationBackend:
    """POST write-action notifications to a configured desktop webhook URL."""

    def is_applicable(self, env: dict[str, str]) -> bool:
        return bool(env.get("DESKTOP_NOTIFY_WEBHOOK_URL", "").strip())

    def send(self, event) -> None:
        url = __import__("os").environ.get("DESKTOP_NOTIFY_WEBHOOK_URL", "").strip()
        if not url:
            return
        requests.post(
            url,
            json={
                "actor": event.actor,
                "scope": event.scope,
                "method": event.method,
                "path": event.path,
                "token_type": event.token_type,
                "ts": event.ts,
            },
            timeout=2,
        )
