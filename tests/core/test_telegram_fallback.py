"""Tests for scripts/telegram_fallback.py — message routing, formatting, and API integration.

All network I/O is mocked. No real Telegram bot token or vehicle API is needed.
Tests cover _handle_message() end-to-end from raw user text to expected reply.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Module loading
# ---------------------------------------------------------------------------

SCRIPT = Path(__file__).resolve().parent.parent.parent / "scripts" / "telegram_fallback.py"


def _load_module(env: dict | None = None):
    """Import telegram_fallback with controlled env vars and no real I/O."""
    env = env or {}
    env.setdefault("TELEGRAM_BOT_TOKEN", "fake-bot-token")
    env.setdefault("TELEGRAM_ALLOWED_USER", "12345")
    env.setdefault("VEHICLE_API_TOKEN", "fake-vehicle-token")
    env.setdefault("UNICLAW_DEPLOY_MODE", "local")
    env.setdefault("INSTALL_DIR", "/tmp/test-uniclaw")

    # Remove any cached version
    for key in list(sys.modules):
        if "telegram_fallback" in key:
            del sys.modules[key]

    spec = importlib.util.spec_from_file_location("telegram_fallback", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    with patch.dict("os.environ", env, clear=False):
        spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Shared vehicle fixtures
# ---------------------------------------------------------------------------

ONE_EV_VEHICLE = {
    "vehicles": [
        {"id": "kia-001", "name": "My EV9", "model": "EV9", "year": "2024", "provider": "kia"}
    ]
}

TWO_VEHICLES = {
    "vehicles": [
        {"id": "kia-001", "name": "My EV9", "model": "EV9", "year": "2024", "provider": "kia"},
        {
            "id": "tesla_pw_001",
            "name": "My Home",
            "model": "Powerwall",
            "year": "",
            "provider": "tesla_personal",
        },
    ]
}

ONE_POWERWALL = {
    "vehicles": [
        {
            "id": "tesla_pw_001",
            "name": "My Home",
            "model": "Powerwall",
            "year": "",
            "provider": "tesla_personal",
        }
    ]
}

KIA_STATUS = {
    "battery_percent": 78,
    "ev_range_miles": 210,
    "is_charging": False,
    "is_plugged_in": False,
    "doors_locked": True,
    "doors": {"front_left": False, "front_right": False, "rear_left": False, "rear_right": False},
    "climate_on": False,
    "battery_12v_percent": 92,
    "location": {"lat": 37.7749, "lon": -122.4194},
    "odometer": 4821,
    "last_synced": "20240410120000",
}

POWERWALL_STATUS = {
    "battery_percent": 62,
    "power": {"home_load_kw": 1.2, "solar_kw": 3.4, "battery_kw": -0.8, "grid_kw": -0.6},
    "impact": {"self_powered_percent_estimate": 94, "storm_mode_active": False},
    "energy": {
        "periods": {
            "today": {
                "generated_kwh": 8.2,
                "grid_imported_kwh": 0.3,
                "battery_discharged_kwh": 1.1,
            },
            "week": {
                "generated_kwh": 48.0,
                "grid_imported_kwh": 2.1,
                "battery_discharged_kwh": 7.5,
            },
            "month": {
                "generated_kwh": 190.0,
                "grid_imported_kwh": 8.4,
                "battery_discharged_kwh": 30.0,
            },
        }
    },
    "raw_energy": {"site_name": "My Home"},
}


def _fake_api_factory(vehicles_payload, status_payload):
    """Return a _api_request_json replacement that serves canned data."""

    def _fake_api(path, method="GET", body=None):
        if path == "/vehicles":
            return vehicles_payload
        if "/status" in path:
            return status_payload
        if path.endswith("/lock"):
            return {"message": "Vehicle locked"}
        if path.endswith("/unlock"):
            return {"message": "Vehicle unlocked"}
        if path.endswith("/refresh"):
            return {"message": "Refresh requested"}
        if path.endswith("/charge/start"):
            return {"message": "Charging started"}
        if path.endswith("/charge/stop"):
            return {"message": "Charging stopped"}
        if path.endswith("/climate/start"):
            return {"message": "Climate started"}
        if path.endswith("/climate/stop"):
            return {"message": "Climate stopped"}
        if path.endswith("/charge/limits"):
            return {"message": "Charge limits updated"}
        return {}

    return _fake_api


def _handle(
    user_text: str,
    vehicles_payload=ONE_EV_VEHICLE,
    status_payload=KIA_STATUS,
    active_selection=None,
):
    """Call _handle_message with mocked API and persistent state cleared."""
    mod = _load_module()

    # Reset module state
    mod._OAUTH_TOKEN = ""
    mod._OAUTH_TOKEN_EXPIRES_AT = 0
    mod._HAS_ACTIVE_SELECTION = False

    # If a pre-existing selection is supplied, mirror the in-memory flag that
    # would have been set when the user explicitly selected that vehicle in an
    # earlier turn.  The Powerwall submenu gate checks this flag.
    mod._HAS_ACTIVE_SELECTION = bool(active_selection)

    with (
        patch.object(
            mod,
            "_api_request_json",
            side_effect=_fake_api_factory(vehicles_payload, status_payload),
        ),
        patch.object(mod, "_load_active_selection", return_value=active_selection),
        patch.object(mod, "_save_active_selection"),
        patch.object(mod, "_save_cached_vehicle_id"),
        patch.object(mod, "_load_cached_vehicle_id", return_value=None),
    ):
        return mod._handle_message(user_text)


class Session:
    """
    Stateful multi-turn conversation session for integration testing.

    Loads the module once, redirects file-system state to a temp dir, and
    patches only _api_request_json — so _save_active_selection and
    _load_active_selection run for real against the temp dir.  This lets
    vehicle selection persist naturally from one send() call to the next,
    exactly as it does in production.

    Usage::
        sess = Session(tmp_path, TWO_VEHICLES, status_fn)
        chooser = sess.send("status")
        detail  = sess.send("1")
        locked  = sess.send("lock")
    """

    def __init__(self, tmp_path: Path, vehicles_payload: dict, status_payload: dict | None = None):
        self.mod = _load_module()
        self.vehicles_payload = vehicles_payload
        self.status_payload = status_payload or KIA_STATUS
        self._patch = None

        # Redirect all state files to the temp dir
        run_dir = tmp_path / "run"
        run_dir.mkdir(parents=True, exist_ok=True)
        self.mod.RUN_DIR = run_dir
        self.mod.ACTIVE_SELECTION_FILE = run_dir / "telegram-fallback.active-selection.json"
        self.mod.STATE_FILE = run_dir / "telegram-fallback.offset"
        self.mod.VEHICLE_ID_CACHE = run_dir / "telegram-fallback.vehicle-id"

        # Clear in-memory selection flag
        self.mod._HAS_ACTIVE_SELECTION = False
        self.mod._OAUTH_TOKEN = ""
        self.mod._OAUTH_TOKEN_EXPIRES_AT = 0

        # Start persistent API patch
        self._patcher = patch.object(
            self.mod,
            "_api_request_json",
            side_effect=_fake_api_factory(vehicles_payload, status_payload or KIA_STATUS),
        )
        self._patcher.start()

    def send(self, text: str) -> str:
        return self.mod._handle_message(text)

    def close(self):
        self._patcher.stop()

    # context-manager support
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# ===========================================================================
# 1. Single-vehicle setup — EV (Kia)
# ===========================================================================


class TestSingleVehicleEV:
    """One vehicle EV setup. No active selection needed — auto-selected."""

    def test_status_returns_battery(self):
        reply = _handle("status")
        assert "78%" in reply
        assert "210" in reply

    def test_status_returns_doors_locked(self):
        reply = _handle("status")
        assert "Locked" in reply or "locked" in reply

    def test_status_returns_climate_off(self):
        reply = _handle("status")
        assert "Off" in reply or "off" in reply

    def test_status_returns_location_link(self):
        reply = _handle("status")
        assert "maps.google.com" in reply

    def test_status_aliases(self):
        for cmd in ("info", "details", "state"):
            reply = _handle(cmd)
            assert "78" in reply, f"Alias '{cmd}' did not return status"

    def test_lock_command(self):
        reply = _handle("lock")
        assert "locked" in reply.lower()

    def test_unlock_command(self):
        reply = _handle("unlock")
        assert "unlock" in reply.lower()

    def test_refresh_command(self):
        reply = _handle("refresh")
        assert "refresh" in reply.lower() or "requested" in reply.lower()

    def test_charge_start(self):
        reply = _handle("start charging")
        assert "charging" in reply.lower()

    def test_charge_stop(self):
        reply = _handle("stop charging")
        assert "charging" in reply.lower()

    def test_climate_start(self):
        reply = _handle("start climate")
        assert "climate" in reply.lower()

    def test_climate_stop(self):
        reply = _handle("stop climate")
        assert "climate" in reply.lower()

    def test_unknown_command_returns_help(self):
        reply = _handle("do a backflip")
        # Must not be a generic AI response — must mention commands
        assert any(word in reply.lower() for word in ("command", "status", "lock", "unlock"))
        assert "backflip" not in reply.lower()

    def test_hi_returns_greeting_and_menu(self):
        reply = _handle("hi")
        assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
        assert "status" in reply.lower() or "command" in reply.lower()

    def test_hello_returns_greeting_and_menu(self):
        reply = _handle("hello")
        assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
        assert "status" in reply.lower() or "command" in reply.lower()

    def test_hey_returns_greeting_and_menu(self):
        reply = _handle("hey")
        assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
        assert "status" in reply.lower() or "command" in reply.lower()

    def test_empty_message_returns_help(self):
        reply = _handle("")
        assert reply  # must not be empty

    def test_zero_returns_vehicle_status_or_menu_not_literal_string(self):
        """Replying '0' must not return the bare string 'Main menu'."""
        reply = _handle("0")
        assert reply.strip().lower() != "main menu"
        assert reply.strip() != ""

    def test_menu_command_returns_useful_content(self):
        for cmd in ("0", "menu", "main menu"):
            reply = _handle(cmd)
            assert len(reply) > 15, f"'{cmd}' returned too-short response: {reply!r}"


# ===========================================================================
# 2. Multi-vehicle setup — EV + Powerwall
# ===========================================================================


class TestMultiVehicleChooser:
    """Two vehicles registered. User must select before commands work."""

    def test_bare_status_shows_greeting_and_chooser(self):
        """Bare 'status' on multi-vehicle must show greeting + chooser."""
        kia_row = TWO_VEHICLES["vehicles"][0]
        reply = _handle("status", vehicles_payload=TWO_VEHICLES, active_selection=kia_row)
        assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
        assert "1" in reply and "2" in reply

    def test_chooser_lists_both_vehicles(self):
        reply = _handle("status", vehicles_payload=TWO_VEHICLES)
        assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
        assert "EV9" in reply or "My EV9" in reply
        assert "Powerwall" in reply or "My Home" in reply

    def test_select_by_number(self):
        reply = _handle("1", vehicles_payload=TWO_VEHICLES)
        # Should either show status or acknowledge selection
        assert reply

    def test_select_by_name_kia(self):
        reply = _handle("kia", vehicles_payload=TWO_VEHICLES)
        assert reply

    def test_select_by_provider_name(self):
        reply = _handle("2", vehicles_payload=TWO_VEHICLES, status_payload=POWERWALL_STATUS)
        assert reply

    def test_zero_shows_chooser_not_literal_string(self):
        reply = _handle("0", vehicles_payload=TWO_VEHICLES)
        assert reply.strip().lower() != "main menu"
        assert "1" in reply or "2" in reply

    def test_unknown_command_shows_chooser(self):
        reply = _handle("do a backflip", vehicles_payload=TWO_VEHICLES)
        assert "1" in reply or "2" in reply or "command" in reply.lower()


# ===========================================================================
# 3. Single Powerwall
# ===========================================================================


class TestSinglePowerwall:
    def test_status_includes_battery(self):
        reply = _handle("status", vehicles_payload=ONE_POWERWALL, status_payload=POWERWALL_STATUS)
        assert "62" in reply  # battery percent

    def test_status_includes_solar(self):
        reply = _handle("status", vehicles_payload=ONE_POWERWALL, status_payload=POWERWALL_STATUS)
        assert "3.4" in reply or "solar" in reply.lower()

    def test_status_includes_home_load(self):
        reply = _handle("status", vehicles_payload=ONE_POWERWALL, status_payload=POWERWALL_STATUS)
        assert "1.2" in reply or "home" in reply.lower()

    def test_powerwall_submenu_option_1(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "1",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert "62" in reply or "battery" in reply.lower()

    def test_powerwall_submenu_today(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "today",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert "8.2" in reply or "today" in reply.lower() or "generated" in reply.lower()

    def test_powerwall_submenu_week(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "week",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert "48" in reply or "week" in reply.lower()

    def test_powerwall_submenu_month(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "month",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert "190" in reply or "month" in reply.lower()

    def test_powerwall_submenu_impact(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "impact",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert "94" in reply or "self" in reply.lower() or "impact" in reply.lower()

    def test_powerwall_refresh(self):
        pw_row = ONE_POWERWALL["vehicles"][0]
        reply = _handle(
            "6",
            vehicles_payload=ONE_POWERWALL,
            status_payload=POWERWALL_STATUS,
            active_selection=pw_row,
        )
        assert reply


# ===========================================================================
# 4. Formatting helpers
# ===========================================================================


class TestFormatters:
    def _mod(self):
        return _load_module()

    def test_fmt_miles_integer(self):
        mod = self._mod()
        assert mod._fmt_miles(210) == "210"
        assert mod._fmt_miles(1000) == "1,000"

    def test_fmt_miles_float(self):
        mod = self._mod()
        assert mod._fmt_miles(210.7) == "211"

    def test_fmt_miles_invalid(self):
        mod = self._mod()
        assert mod._fmt_miles(None) == "0"
        assert mod._fmt_miles("bad") == "0"

    def test_fmt_num(self):
        mod = self._mod()
        assert mod._fmt_num(3.449, 2) == "3.45"
        assert mod._fmt_num(None) == "0.00"

    def test_fmt_charge_eta_minutes(self):
        mod = self._mod()
        result = mod._fmt_charge_eta(45)
        assert "45 min" in result

    def test_fmt_charge_eta_hours(self):
        mod = self._mod()
        result = mod._fmt_charge_eta(90)
        assert "hrs" in result or "1" in result

    def test_fmt_charge_eta_invalid(self):
        mod = self._mod()
        assert mod._fmt_charge_eta(None) == ""
        assert mod._fmt_charge_eta("bad") == ""

    def test_vehicle_label_full(self):
        mod = self._mod()
        row = {"name": "My EV9", "model": "EV9", "year": "2024", "provider": "kia", "id": "kia-001"}
        label = mod._vehicle_label(row)
        assert "EV9" in label
        assert "kia" in label.lower() or "2024" in label

    def test_vehicle_label_minimal(self):
        mod = self._mod()
        row = {"id": "some-id"}
        label = mod._vehicle_label(row)
        assert label  # must not be empty

    def test_is_powerwall_row_positive(self):
        mod = self._mod()
        assert mod._is_powerwall_row({"model": "Powerwall", "id": "pw-1"})
        assert mod._is_powerwall_row({"id": "tesla_pw_001", "model": ""})

    def test_is_powerwall_row_negative(self):
        mod = self._mod()
        assert not mod._is_powerwall_row({"model": "EV9", "id": "kia-001"})


# ===========================================================================
# 5. Vehicle matching
# ===========================================================================


class TestVehicleMatching:
    def _mod(self):
        return _load_module()

    def test_match_by_index_1(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        assert mod._match_row(rows, "1") == rows[0]

    def test_match_by_index_2(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        assert mod._match_row(rows, "2") == rows[1]

    def test_match_by_provider(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        assert mod._match_row(rows, "kia") == rows[0]

    def test_match_by_name_lower(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        result = mod._match_row(rows, "my ev9")
        assert result == rows[0]

    def test_match_by_model(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        result = mod._match_row(rows, "ev9")
        assert result == rows[0]

    def test_match_powerwall_by_provider(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        result = mod._match_row(rows, "tesla_personal")
        assert result == rows[1]

    def test_match_out_of_range_returns_none(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        assert mod._match_row(rows, "99") is None

    def test_match_unknown_returns_none(self):
        mod = self._mod()
        rows = TWO_VEHICLES["vehicles"]
        assert mod._match_row(rows, "honda") is None


# ===========================================================================
# 6. API error handling
# ===========================================================================


class TestAPIErrorHandling:
    def test_api_down_returns_friendly_message(self):
        from urllib.error import URLError

        mod = _load_module()
        mod._HAS_ACTIVE_SELECTION = False
        mod._OAUTH_TOKEN = ""
        mod._OAUTH_TOKEN_EXPIRES_AT = 0

        with (
            patch.object(mod, "_api_request_json", side_effect=URLError("connection refused")),
            patch.object(mod, "_load_active_selection", return_value=None),
            patch.object(mod, "_load_cached_vehicle_id", return_value=None),
        ):
            reply = mod._handle_message("status")
        assert "trouble" in reply.lower() or "try again" in reply.lower()

    def test_permission_error_returns_friendly_message(self):
        mod = _load_module()
        mod._HAS_ACTIVE_SELECTION = False
        mod._OAUTH_TOKEN = ""
        mod._OAUTH_TOKEN_EXPIRES_AT = 0

        with (
            patch.object(mod, "_api_request_json", side_effect=PermissionError("token rejected")),
            patch.object(mod, "_load_active_selection", return_value=None),
            patch.object(mod, "_load_cached_vehicle_id", return_value=None),
        ):
            reply = mod._handle_message("lock")
        assert "trouble" in reply.lower() or "try again" in reply.lower()

    def test_no_vehicles_gives_graceful_response(self):
        reply = _handle("status", vehicles_payload={"vehicles": []})
        assert reply  # must not crash or be empty


# ===========================================================================
# 7. Action dispatch mapping
# ===========================================================================


class TestActionDispatch:
    def _mod(self):
        return _load_module()

    @pytest.mark.parametrize(
        "text,expected_suffix",
        [
            ("lock", "/lock"),
            ("lock car", "/lock"),
            ("secure", "/lock"),
            ("unlock", "/unlock"),
            ("unlock car", "/unlock"),
            ("refresh", "/refresh"),
            ("sync", "/refresh"),
            ("update", "/refresh"),
            ("start charging", "/charge/start"),
            ("charge start", "/charge/start"),
            ("stop charging", "/charge/stop"),
            ("charge stop", "/charge/stop"),
            ("start climate", "/climate/start"),
            ("climate on", "/climate/start"),
            ("stop climate", "/climate/stop"),
            ("climate off", "/climate/stop"),
        ],
    )
    def test_action_mapping(self, text, expected_suffix):
        mod = self._mod()
        result = mod._action_from_message(text)
        assert result is not None, f"'{text}' returned None — not mapped"
        _, suffix, _ = result
        assert suffix == expected_suffix

    def test_unknown_text_returns_none(self):
        mod = self._mod()
        assert mod._action_from_message("do a backflip") is None
        assert mod._action_from_message("tell me a joke") is None


# ===========================================================================
# 8. is_status_command
# ===========================================================================


class TestIsStatusCommand:
    def _mod(self):
        return _load_module()

    @pytest.mark.parametrize("text", ["status", "info", "details", "detail", "state"])
    def test_positive(self, text):
        assert self._mod()._is_status_command(text)

    @pytest.mark.parametrize("text", ["lock", "unlock", "0", "menu", "hi", "hello", "1"])
    def test_negative(self, text):
        assert not self._mod()._is_status_command(text)


# ===========================================================================
# 9. KIA status formatting
# ===========================================================================


class TestKiaStatusFormat:
    def test_battery_and_range_in_output(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "78" in reply
        assert "210" in reply

    def test_charging_no(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "No" in reply or "no" in reply

    def test_doors_locked(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "Locked" in reply or "locked" in reply

    def test_location_is_maps_link(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "maps.google.com/?q=37.7749,-122.4194" in reply

    def test_odometer(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "4,821" in reply or "4821" in reply

    def test_12v_battery(self):
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=KIA_STATUS)
        assert "92" in reply

    def test_charging_with_eta(self):
        status = {**KIA_STATUS, "is_charging": True, "charge_remaining_minutes": 90}
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=status)
        assert "Yes" in reply or "yes" in reply
        assert "hrs" in reply or "min" in reply or "90" in reply

    def test_charge_limits_shown_when_present(self):
        status = {**KIA_STATUS, "charge_limits": {"ac": 80, "dc": 90}}
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=status)
        assert "80" in reply and "90" in reply

    def test_all_doors_open(self):
        status = {
            **KIA_STATUS,
            "doors_locked": False,
            "doors": {"front_left": True, "front_right": True},
        }
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=status)
        assert "Unlocked" in reply or "unlocked" in reply

    def test_climate_on(self):
        status = {**KIA_STATUS, "climate_on": True}
        reply = _handle("status", vehicles_payload=ONE_EV_VEHICLE, status_payload=status)
        assert "On" in reply or "on" in reply


# ===========================================================================
# 10. help_text content
# ===========================================================================


class TestHelpText:
    def _mod(self):
        return _load_module()

    def test_help_text_contains_core_commands(self):
        mod = self._mod()
        text = mod._help_text()
        for cmd in ("status", "lock", "unlock", "refresh"):
            assert cmd in text

    def test_help_text_with_vehicles_lists_them(self):
        mod = self._mod()
        text = mod._help_text(TWO_VEHICLES["vehicles"])
        assert "EV9" in text or "My EV9" in text
        assert "Powerwall" in text or "My Home" in text


# ===========================================================================
# 11. Stateful multi-turn flows — real selection state threads between calls
# ===========================================================================


class TestStatefulFlows:
    """
    End-to-end conversation flows where each send() call preserves the
    active-selection written by the previous call — exactly as production.

      status → chooser
      1 / 2 / "kia" / "powerwall" → vehicle selected, status shown
      lock / unlock / refresh / ... → operates on the selected vehicle
      0 / menu → clears selection, returns to chooser
    """

    # ------------------------------------------------------------------
    # Flow A: multi-vehicle, select Kia by number, then commands
    # ------------------------------------------------------------------

    def test_flow_status_then_select_kia_by_number(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            chooser = s.send("status")
            assert chooser.startswith(
                "Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw."
            )
            assert "1" in chooser and "2" in chooser  # numbered list in menu

            detail = s.send("1")  # select Kia (index 1)
            assert "78" in detail or "EV9" in detail or "Kia" in detail

    def test_flow_select_kia_then_lock(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")  # get chooser
            s.send("1")  # select Kia
            reply = s.send("lock")
            assert "locked" in reply.lower()

    def test_flow_select_kia_then_unlock(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("unlock")
            assert "unlock" in reply.lower()

    def test_flow_select_kia_then_refresh(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("refresh")
            assert "refresh" in reply.lower() or "requested" in reply.lower()

    def test_flow_select_kia_then_status_shows_kia(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("status")
            # After selecting Kia, bare "status" must show chooser again (multi-vehicle rule)
            assert "1" in reply and "2" in reply

    def test_flow_select_kia_then_charge_start(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("start charging")
            assert "charging" in reply.lower()

    def test_flow_select_kia_then_climate_start(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("start climate")
            assert "climate" in reply.lower()

    def test_flow_select_kia_by_name(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            detail = s.send("kia")
            # Named selection should show Kia info
            assert "EV9" in detail or "Kia" in detail or "78" in detail

    def test_flow_select_kia_by_name_then_lock(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("kia")
            reply = s.send("lock")
            assert "locked" in reply.lower()

    # ------------------------------------------------------------------
    # Flow B: multi-vehicle, select Powerwall by number, then submenus
    # ------------------------------------------------------------------

    def test_flow_select_powerwall_by_number(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            detail = s.send("2")  # Powerwall is vehicle 2
            assert "62" in detail or "Powerwall" in detail or "battery" in detail.lower()

    def test_flow_select_powerwall_by_name(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            detail = s.send("powerwall")
            assert "62" in detail or "Powerwall" in detail or "battery" in detail.lower()

    def test_flow_powerwall_submenu_today(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("today")
            assert "8.2" in reply or "today" in reply.lower() or "generated" in reply.lower()

    def test_flow_powerwall_submenu_week(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("week")
            assert "48" in reply or "week" in reply.lower()

    def test_flow_powerwall_submenu_month(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("month")
            assert "190" in reply or "month" in reply.lower()

    def test_flow_powerwall_submenu_impact(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("impact")
            assert "94" in reply or "self" in reply.lower() or "impact" in reply.lower()

    def test_flow_powerwall_numbered_submenu_1(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("1")
            # Submenu option 1 on Powerwall
            assert reply

    # ------------------------------------------------------------------
    # Flow C: back to chooser via "0" / "menu"
    # ------------------------------------------------------------------

    def test_flow_select_kia_then_zero_shows_chooser(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")  # select Kia
            reply = s.send("0")  # go back
            # Multi-vehicle: should see chooser again
            assert "1" in reply and "2" in reply
            assert reply.strip().lower() != "main menu"

    def test_flow_select_powerwall_then_menu(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, POWERWALL_STATUS) as s:
            s.send("status")
            s.send("2")
            reply = s.send("menu")
            assert "1" in reply and "2" in reply
            assert reply.strip().lower() != "main menu"

    # ------------------------------------------------------------------
    # Flow D: unknown input after selection falls back gracefully
    # ------------------------------------------------------------------

    def test_flow_kia_selected_unknown_input(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("do a barrel roll")
            assert "barrel" not in reply.lower()
            assert any(
                w in reply.lower()
                for w in ("command", "status", "lock", "unlock", "menu", "1", "2")
            )

    def test_flow_greeting_after_selection(self, tmp_path):
        with Session(tmp_path, TWO_VEHICLES, KIA_STATUS) as s:
            s.send("status")
            s.send("1")
            reply = s.send("hi")
            # Even mid-conversation, greeting always returns greeting + menu
            assert reply.startswith("Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw.")
            assert "status" in reply.lower() or "choose" in reply.lower()

    # ------------------------------------------------------------------
    # Flow E: full command sequence on a single vehicle (no chooser step)
    # ------------------------------------------------------------------

    def test_flow_single_ev_full_sequence(self, tmp_path):
        with Session(tmp_path, ONE_EV_VEHICLE, KIA_STATUS) as s:
            status_reply = s.send("status")
            assert "78" in status_reply

            lock_reply = s.send("lock")
            assert "locked" in lock_reply.lower()

            unlock_reply = s.send("unlock")
            assert "unlock" in unlock_reply.lower()

            refresh_reply = s.send("refresh")
            assert "refresh" in refresh_reply.lower() or "requested" in refresh_reply.lower()

            climate_reply = s.send("start climate")
            assert "climate" in climate_reply.lower()

            zero_reply = s.send("0")
            assert zero_reply.strip().lower() != "main menu"
            assert len(zero_reply) > 10

    def test_flow_single_powerwall_full_sequence(self, tmp_path):
        with Session(tmp_path, ONE_POWERWALL, POWERWALL_STATUS) as s:
            status_reply = s.send("status")
            assert "62" in status_reply
            assert "3.4" in status_reply  # solar

            # Explicitly select the vehicle to set _HAS_ACTIVE_SELECTION = True,
            # which is required before the Powerwall keyword submenu activates.
            s.send("1")

            today_reply = s.send("today")
            assert "8.2" in today_reply or "today" in today_reply.lower()

            week_reply = s.send("week")
            assert "48" in week_reply or "week" in week_reply.lower()

            impact_reply = s.send("impact")
            assert "94" in impact_reply or "self" in impact_reply.lower()

            back_reply = s.send("0")
            assert back_reply.strip().lower() != "main menu"
