"""Tests for owner-confirm confirm-button flow (commit 2.5).

Covers:
- channels/: ConfirmRenderer auto-discovery + per-channel native payloads
- channels.base: callback-data + typed-reply parsing
- main.py: confirm-button gate (begin → render → confirm/cancel → approve+execute)
"""

import json

import pytest

# =========================================================================
# Channel adapter auto-discovery + rendering
# =========================================================================


class TestConfirmRendererDiscovery:
    def test_telegram_slack_discord_discovered(self):
        from extensions.command_router.src import channels

        renderers = channels.get_confirm_renderers()
        assert set(renderers) >= {"telegram", "slack", "discord"}

    def test_get_renderer_is_case_insensitive(self):
        from extensions.command_router.src import channels

        assert channels.get_confirm_renderer("TELEGRAM").channel == "telegram"

    def test_unknown_channel_returns_none(self):
        from extensions.command_router.src import channels

        assert channels.get_confirm_renderer("irc") is None
        assert channels.get_confirm_renderer("") is None


class TestNativeRendering:
    def test_telegram_inline_keyboard(self):
        from extensions.command_router.src import channels

        payload = channels.render_confirm("telegram", "intent-9", "lock", "My EV9")
        buttons = payload["reply_markup"]["inline_keyboard"][0]
        assert payload["intent_id"] == "intent-9"
        assert buttons[0]["callback_data"] == "confirm:intent-9"
        assert buttons[1]["callback_data"] == "cancel:intent-9"

    def test_slack_block_kit(self):
        from extensions.command_router.src import channels

        payload = channels.render_confirm("slack", "intent-9", "unlock", "My EV9")
        actions = payload["blocks"][1]["elements"]
        assert {e["value"] for e in actions} == {"confirm:intent-9", "cancel:intent-9"}

    def test_discord_components(self):
        from extensions.command_router.src import channels

        payload = channels.render_confirm("discord", "intent-9", "lock", "My EV9")
        buttons = payload["components"][0]["components"]
        assert {b["custom_id"] for b in buttons} == {"confirm:intent-9", "cancel:intent-9"}

    def test_unknown_channel_falls_back_to_numbered_text(self):
        from extensions.command_router.src import channels

        payload = channels.render_confirm("", "intent-9", "lock", "My EV9")
        assert payload["channel"] == "text"
        assert "1. Confirm" in payload["text"]
        assert "2. Cancel" in payload["text"]


# =========================================================================
# Reply parsing
# =========================================================================


class TestParseConfirmReply:
    def test_callback_data_confirm(self):
        from extensions.command_router.src import channels

        cb = channels.parse_confirm_reply("confirm:intent-9")
        assert cb.decision == channels.CONFIRM
        assert cb.intent_id == "intent-9"

    def test_callback_data_cancel(self):
        from extensions.command_router.src import channels

        cb = channels.parse_confirm_reply("cancel:intent-9")
        assert cb.decision == channels.CANCEL
        assert cb.intent_id == "intent-9"

    @pytest.mark.parametrize("text", ["confirm", "yes", "ok", "1"])
    def test_typed_confirm_words(self, text):
        from extensions.command_router.src import channels

        cb = channels.parse_confirm_reply(text)
        assert cb.decision == channels.CONFIRM
        assert cb.intent_id == ""

    @pytest.mark.parametrize("text", ["cancel", "no", "stop", "2"])
    def test_typed_cancel_words(self, text):
        from extensions.command_router.src import channels

        cb = channels.parse_confirm_reply(text)
        assert cb.decision == channels.CANCEL

    @pytest.mark.parametrize("text", ["lock the car", "status", "", "maybe"])
    def test_non_decisions_return_none(self, text):
        from extensions.command_router.src import channels

        assert channels.parse_confirm_reply(text) is None


# =========================================================================
# main.py confirm-button gate
# =========================================================================


def _confirm_session():
    return {
        "vehicle_id": "v1",
        "vehicle_name": "My EV9",
        "vehicles": [{"id": "v1", "name": "My EV9", "model": "EV9", "provider": "kia"}],
    }


class _FakeResp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class _ConfirmFakeClient:
    """Fake httpx.Client recording intent/approve/execute for climate_start."""

    calls: list = []

    def __init__(self, timeout=None):
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def post(self, url, json=None, headers=None):
        self.calls.append((url, json, headers))
        if url.endswith("/intent"):
            return _FakeResp(200, {"intent_id": "intent-1", "policy": "owner_confirm"})
        if url.endswith("/intent/intent-1/approve"):
            return _FakeResp(200, {"confirm_token": "confirm-1"})
        if url.endswith("/climate/start"):
            assert headers["X-Confirm-Token"] == "confirm-1"
            return _FakeResp(200, {"status": "ok"})
        return _FakeResp(404, {"detail": "unexpected"})


@pytest.fixture
def confirm_main(monkeypatch):
    from extensions.command_router.src import main as main_mod

    _ConfirmFakeClient.calls = []
    monkeypatch.setattr(main_mod, "ENABLE_CONFIRM_BUTTONS", True)
    monkeypatch.setattr(main_mod, "CONFIRM_CHANNEL", "")
    monkeypatch.setattr(main_mod.httpx, "Client", _ConfirmFakeClient)
    monkeypatch.setattr(main_mod, "_get_oauth_access_token", lambda *, require_write: "write-token")
    return main_mod


class TestConfirmButtonGate:
    def test_begin_renders_and_stores_pending(self, confirm_main):
        session = _confirm_session()
        resp = confirm_main._handle_write_command("climate_start", session)

        assert session["pending_confirm"]["intent_id"] == "intent-1"
        assert session["pending_confirm"]["command"] == "climate_start"
        text = resp["choices"][0]["message"]["content"]
        assert "Confirm climate start for My EV9" in text
        # Only the intent was created; no approve/execute yet.
        assert [c[0].split("/")[-1] for c in _ConfirmFakeClient.calls] == ["intent"]

    def test_confirm_reply_approves_and_executes(self, confirm_main):
        session = _confirm_session()
        confirm_main._handle_write_command("climate_start", session)

        resp = confirm_main._handle_pending_confirm("confirm", session)

        assert "pending_confirm" not in session
        endpoints = [c[0].split("/")[-1] for c in _ConfirmFakeClient.calls]
        assert endpoints == ["intent", "approve", "start"]
        assert "climate" in resp["choices"][0]["message"]["content"].lower()

    def test_cancel_reply_drops_intent_without_executing(self, confirm_main):
        session = _confirm_session()
        confirm_main._handle_write_command("climate_start", session)

        resp = confirm_main._handle_pending_confirm("cancel", session)

        assert "pending_confirm" not in session
        assert "cancelled" in resp["choices"][0]["message"]["content"].lower()
        # No approve/execute after a cancel.
        assert [c[0].split("/")[-1] for c in _ConfirmFakeClient.calls] == ["intent"]

    def test_foreign_intent_callback_rejected(self, confirm_main):
        session = _confirm_session()
        confirm_main._handle_write_command("climate_start", session)

        resp = confirm_main._handle_pending_confirm("confirm:other-intent", session)

        assert "pending_confirm" not in session
        assert "no longer matches" in resp["choices"][0]["message"]["content"].lower()
        assert [c[0].split("/")[-1] for c in _ConfirmFakeClient.calls] == ["intent"]

    def test_unrelated_reply_does_not_resolve_confirm(self, confirm_main):
        session = _confirm_session()
        confirm_main._handle_write_command("climate_start", session)

        # A non-decision reply leaves the pending confirmation in place.
        assert confirm_main._handle_pending_confirm("status", session) is None
        assert session["pending_confirm"]["intent_id"] == "intent-1"

    def test_gate_off_uses_inline_path(self, monkeypatch):
        from extensions.command_router.src import main as main_mod

        _ConfirmFakeClient.calls = []
        monkeypatch.setattr(main_mod, "ENABLE_CONFIRM_BUTTONS", False)
        monkeypatch.setattr(main_mod.httpx, "Client", _ConfirmFakeClient)
        monkeypatch.setattr(
            main_mod, "_get_oauth_access_token", lambda *, require_write: "write-token"
        )
        session = _confirm_session()
        resp = main_mod._handle_write_command("climate_start", session)

        # Inline path executes immediately — no pending confirmation.
        assert "pending_confirm" not in session
        endpoints = [c[0].split("/")[-1] for c in _ConfirmFakeClient.calls]
        assert endpoints == ["intent", "approve", "start"]
        assert resp["choices"][0]["message"]["content"]
