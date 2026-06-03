"""Telegram channel readiness check.

Validates that the Telegram bot token is valid by calling the Telegram Bot API.
"""

import requests

from uniclaw.endpoints import channel_api_base
from uniclaw.validators.base import CheckResult, ReadinessCheck


class TelegramChannelReadinessCheck(ReadinessCheck):
    """Validate Telegram bot connectivity via Bot API getMe."""

    @property
    def name(self) -> str:
        return "Telegram"

    def is_applicable(self, env: dict[str, str]) -> bool:
        """Applicable when Telegram is enabled and token is set."""
        return env.get("ENABLE_TELEGRAM", "").lower() == "true" and bool(
            env.get("TELEGRAM_BOT_TOKEN")
        )

    def check(self, env: dict[str, str]) -> CheckResult:
        """Validate Telegram bot token by calling getMe API."""
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return CheckResult(
                name=self.name,
                passed=False,
                error="TELEGRAM_BOT_TOKEN not set",
            )

        try:
            response = requests.get(
                f"{channel_api_base('telegram')}/bot{token}/getMe",
                timeout=5,
            )

            if response.status_code == 200:
                data = response.json()
                if data.get("ok"):
                    bot_name = data.get("result", {}).get("first_name", "Bot")
                    return CheckResult(
                        name=self.name,
                        passed=True,
                        details=f"Bot '{bot_name}' verified",
                    )
                else:
                    error_msg = data.get("description", "Unknown error")
                    return CheckResult(
                        name=self.name,
                        passed=False,
                        error=error_msg,
                    )

            return CheckResult(
                name=self.name,
                passed=False,
                error=f"Bot API returned {response.status_code}",
            )

        except requests.RequestException as e:
            return CheckResult(
                name=self.name,
                passed=False,
                error=f"Network error: {str(e)[:40]}",
            )
