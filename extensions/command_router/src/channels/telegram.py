"""Telegram inline-keyboard confirm renderer."""

from __future__ import annotations

from .base import CANCEL, CONFIRM, ConfirmRenderer, callback_data


class TelegramConfirmRenderer(ConfirmRenderer):
    """Render an inline keyboard with Confirm / Cancel callback buttons."""

    channel = "telegram"

    def render(self, intent_id: str, action_label: str, vehicle_label: str) -> dict:
        return {
            "channel": self.channel,
            "intent_id": intent_id,
            "text": f"Confirm {action_label} for {vehicle_label}?",
            "reply_markup": {
                "inline_keyboard": [
                    [
                        {
                            "text": "✅ Confirm",
                            "callback_data": callback_data(CONFIRM, intent_id),
                        },
                        {
                            "text": "✖ Cancel",
                            "callback_data": callback_data(CANCEL, intent_id),
                        },
                    ]
                ]
            },
        }
