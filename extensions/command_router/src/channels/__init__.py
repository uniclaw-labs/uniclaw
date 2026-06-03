"""Channel confirm-button rendering for owner_confirm / step_up writes.

Command Router owns vehicle writes, so it also owns the human-in-the-loop
confirmation surface. For actions the policy engine escalates beyond ``auto``,
the router renders a channel-native interactive Confirm/Cancel message and
captures the decision on the next user turn (the button tap is forwarded by
ZeroClaw as ``callback_data`` text, or the user types a reply).

Per-channel rendering is provided by auto-discovered ``ConfirmRenderer``
adapters — adding a channel later means dropping one file in this package,
mirroring the readiness-validator auto-discovery pattern. When no adapter
matches the active channel, a universal numbered-text prompt is used so every
channel degrades gracefully.
"""

from .base import (
    CANCEL,
    CONFIRM,
    ConfirmCallback,
    ConfirmRenderer,
    numbered_confirm_text,
    parse_text_reply,
)
from .registry import (
    get_confirm_renderer,
    get_confirm_renderers,
    parse_confirm_reply,
    render_confirm,
)

__all__ = [
    "CANCEL",
    "CONFIRM",
    "ConfirmCallback",
    "ConfirmRenderer",
    "get_confirm_renderer",
    "get_confirm_renderers",
    "numbered_confirm_text",
    "parse_confirm_reply",
    "parse_text_reply",
    "render_confirm",
]
