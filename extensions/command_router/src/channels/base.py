"""Base contract for channel confirm-button renderers."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

CONFIRM = "confirm"
CANCEL = "cancel"

# Interactive button payloads embed the decision + intent id in callback data so
# the next inbound turn can be matched back to the exact pending confirmation.
_CALLBACK_RE = re.compile(r"^\s*(confirm|cancel)\s*[:|]\s*(\S+)\s*$", re.IGNORECASE)

# Plain typed replies (no button) — decision only, matched against the single
# pending confirmation for the session.
_CONFIRM_WORDS = {"confirm", "yes", "y", "ok", "okay", "approve", "1"}
_CANCEL_WORDS = {"cancel", "no", "n", "nope", "deny", "stop", "2"}


@dataclass(frozen=True)
class ConfirmCallback:
    """A parsed confirmation decision.

    ``intent_id`` is empty for plain typed replies that carry no button payload;
    callers match those against the session's single pending confirmation.
    """

    decision: str
    intent_id: str = ""


def callback_data(decision: str, intent_id: str) -> str:
    """Build the button callback payload string for a decision."""
    return f"{decision}:{intent_id}"


def parse_callback_data(text: str) -> ConfirmCallback | None:
    """Parse a ``confirm:<id>`` / ``cancel:<id>`` button payload."""
    if not text:
        return None
    match = _CALLBACK_RE.match(text)
    if not match:
        return None
    decision = match.group(1).lower()
    return ConfirmCallback(decision=decision, intent_id=match.group(2))


def parse_text_reply(text: str) -> ConfirmCallback | None:
    """Parse a button payload or a plain typed confirm/cancel reply."""
    callback = parse_callback_data(text)
    if callback is not None:
        return callback
    if not text:
        return None
    word = text.strip().lower()
    if word in _CONFIRM_WORDS:
        return ConfirmCallback(decision=CONFIRM)
    if word in _CANCEL_WORDS:
        return ConfirmCallback(decision=CANCEL)
    return None


def numbered_confirm_text(action_label: str, vehicle_label: str) -> str:
    """Universal numbered-text confirmation prompt (works on every channel)."""
    return (
        f"Confirm {action_label} for {vehicle_label}?\n"
        "  1. Confirm\n"
        "  2. Cancel\n"
        "Reply 1 to confirm or 2 to cancel."
    )


class ConfirmRenderer(ABC):
    """Render a channel-native Confirm/Cancel surface for a pending write."""

    #: Channel slug this adapter renders for (matches ``CONFIRM_CHANNEL``).
    channel: str = ""

    @abstractmethod
    def render(self, intent_id: str, action_label: str, vehicle_label: str) -> dict:
        """Return a channel-native interactive payload for the confirmation."""

    def parse(self, text: str) -> ConfirmCallback | None:
        """Parse an inbound reply (button payload or typed) into a decision."""
        return parse_text_reply(text)
