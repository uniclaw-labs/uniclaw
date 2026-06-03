"""Telegram out-of-band notification backend for write actions."""

import requests

from uniclaw.endpoints import channel_api_base


class TelegramNotificationBackend:
    """Send write-action notifications to configured Telegram user/chat."""

    def is_applicable(self, env: dict[str, str]) -> bool:
        return (
            env.get("ENABLE_TELEGRAM", "").lower() == "true"
            and bool(env.get("TELEGRAM_BOT_TOKEN", "").strip())
            and bool(env.get("TELEGRAM_ALLOWED_USER", "").strip())
        )

    def send(self, event) -> None:
        env = __import__("os").environ
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = env.get("TELEGRAM_ALLOWED_USER", "").strip()
        if not token or not chat_id:
            return

        text = (
            "UniClaw write action\n"
            f"actor: {event.actor}\n"
            f"scope: {event.scope}\n"
            f"route: {event.method} {event.path}\n"
            f"token: {event.token_type}"
        )
        requests.post(
            f"{channel_api_base('telegram')}/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=3,
        )
