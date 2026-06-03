"""Slack Block Kit confirm renderer."""

from __future__ import annotations

from .base import CANCEL, CONFIRM, ConfirmRenderer, callback_data


class SlackConfirmRenderer(ConfirmRenderer):
    """Render a Block Kit actions block with Confirm / Cancel buttons."""

    channel = "slack"

    def render(self, intent_id: str, action_label: str, vehicle_label: str) -> dict:
        prompt = f"Confirm {action_label} for {vehicle_label}?"
        return {
            "channel": self.channel,
            "intent_id": intent_id,
            "text": prompt,
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": prompt},
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Confirm"},
                            "style": "primary",
                            "action_id": CONFIRM,
                            "value": callback_data(CONFIRM, intent_id),
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Cancel"},
                            "style": "danger",
                            "action_id": CANCEL,
                            "value": callback_data(CANCEL, intent_id),
                        },
                    ],
                },
            ],
        }
