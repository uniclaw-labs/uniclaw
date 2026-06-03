"""Discord message-component confirm renderer."""

from __future__ import annotations

from .base import CANCEL, CONFIRM, ConfirmRenderer, callback_data

# Discord component constants: action-row container, button component,
# primary (blurple) and danger (red) button styles.
_ACTION_ROW = 1
_BUTTON = 2
_STYLE_PRIMARY = 1
_STYLE_DANGER = 4


class DiscordConfirmRenderer(ConfirmRenderer):
    """Render a message with Confirm / Cancel button components."""

    channel = "discord"

    def render(self, intent_id: str, action_label: str, vehicle_label: str) -> dict:
        return {
            "channel": self.channel,
            "intent_id": intent_id,
            "content": f"Confirm {action_label} for {vehicle_label}?",
            "components": [
                {
                    "type": _ACTION_ROW,
                    "components": [
                        {
                            "type": _BUTTON,
                            "style": _STYLE_PRIMARY,
                            "label": "Confirm",
                            "custom_id": callback_data(CONFIRM, intent_id),
                        },
                        {
                            "type": _BUTTON,
                            "style": _STYLE_DANGER,
                            "label": "Cancel",
                            "custom_id": callback_data(CANCEL, intent_id),
                        },
                    ],
                }
            ],
        }
