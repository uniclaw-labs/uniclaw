#!/usr/bin/env python3
"""Primary Telegram handler for local deploy mode.

Polls Telegram getUpdates directly and handles all vehicle commands.
ZeroClaw's built-in Telegram channel is disabled so this script owns
the conversation.  Complex free-text queries are forwarded to ZeroClaw
via its webhook REST endpoint and the response is relayed back.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

INSTALL_DIR = Path(os.environ.get("INSTALL_DIR", "."))
RUN_DIR = INSTALL_DIR / "run"
DATA_DIR = INSTALL_DIR / "data"
STATE_FILE = RUN_DIR / "telegram-fallback.offset"
SESSION_DIR = DATA_DIR / "zeroclaw" / "workspace" / "sessions"
VEHICLE_ID_CACHE = RUN_DIR / "telegram-fallback.vehicle-id"
ACTIVE_SELECTION_FILE = RUN_DIR / "telegram-fallback.active-selection.json"

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_ALLOWED_USER", "")
VEHICLE_API_BASE = os.environ.get("VEHICLE_SERVICE_URL", "http://127.0.0.1:8100")
ZEROCLAW_API_BASE = os.environ.get("ZEROCLAW_API_BASE", "http://127.0.0.1:3000")
ENV_FILE = Path(os.environ.get("ENV_FILE", str(INSTALL_DIR / ".env")))
SECRETS_KEY_PATH = Path(
    os.environ.get("SECRETS_KEY_PATH", str(INSTALL_DIR / "secrets" / "encryption.key"))
)
DEPLOY_MODE = os.environ.get("UNICLAW_DEPLOY_MODE", "local").strip().lower()

_OAUTH_TOKEN = ""
_OAUTH_TOKEN_EXPIRES_AT = 0
_HAS_ACTIVE_SELECTION = False

_GREETING = "Hi, this is UniClaw, connecting Auto Assistant to ZeroClaw."


def _http_json(url: str, headers: dict[str, str], method: str = "GET", body: dict | None = None):
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = Request(url=url, headers=headers, method=method, data=data)
    with urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _http_post_form(url: str, form: dict[str, str]):
    payload = urlencode(form).encode("utf-8")
    req = Request(
        url=url,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _load_env_vars() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_FILE.exists():
        return values
    try:
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    except Exception:
        return {}
    return values


def _decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        from cryptography.fernet import Fernet
    except Exception:
        return ""
    try:
        key = SECRETS_KEY_PATH.read_bytes().strip()
        return Fernet(key).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except Exception:
        return ""


def _resolve_secret(name: str, env_data: dict[str, str]) -> str:
    file_plain = env_data.get(name, "")
    if file_plain:
        return file_plain
    file_encrypted = env_data.get(f"{name}_ENCRYPTED", "")
    if file_encrypted:
        decrypted = _decrypt_secret(file_encrypted)
        if decrypted:
            return decrypted
    plain = os.environ.get(name, "")
    if plain:
        return plain
    encrypted = os.environ.get(f"{name}_ENCRYPTED", "")
    if encrypted:
        decrypted = _decrypt_secret(encrypted)
        if decrypted:
            return decrypted
    return ""


def _oauth_client_pairs(env_data: dict[str, str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for prefix in ("OAUTH_ZEROCLAW", "OAUTH_DESKTOP", "OAUTH_COMMAND_ROUTER"):
        client_id = _resolve_secret(f"{prefix}_CLIENT_ID", env_data)
        client_secret = _resolve_secret(f"{prefix}_CLIENT_SECRET", env_data)
        if client_id and client_secret:
            pairs.append((client_id, client_secret))
    return pairs


def _get_oauth_token(env_data: dict[str, str], scopes: str) -> str:
    global _OAUTH_TOKEN, _OAUTH_TOKEN_EXPIRES_AT

    now = int(time.time())
    if _OAUTH_TOKEN and now < _OAUTH_TOKEN_EXPIRES_AT - 30:
        return _OAUTH_TOKEN

    for client_id, client_secret in _oauth_client_pairs(env_data):
        try:
            payload = _http_post_form(
                f"{VEHICLE_API_BASE}/oauth/token",
                {
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "scope": scopes,
                },
            )
            token = str(payload.get("access_token") or "")
            if token:
                expires_in = int(payload.get("expires_in") or 3600)
                _OAUTH_TOKEN = token
                _OAUTH_TOKEN_EXPIRES_AT = now + max(60, expires_in)
                return token
        except Exception:
            continue
    return ""


def _candidate_bearer_tokens(prefer_oauth: bool = False) -> Iterable[str]:
    env_data = _load_env_vars()
    seen: set[str] = set()
    oauth = _get_oauth_token(
        env_data,
        "vehicles:read providers:read vehicles:write providers:write",
    )
    ordered = (oauth,)
    for token in ordered:
        token = (token or "").strip()
        if not token or token in seen:
            continue
        seen.add(token)
        yield token


def _api_request_json(path: str, method: str = "GET", body: dict | None = None):
    auth_failed = False
    for token in _candidate_bearer_tokens(prefer_oauth=(method != "GET")):
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            return _http_json(f"{VEHICLE_API_BASE}{path}", headers, method=method, body=body)
        except HTTPError as exc:
            if exc.code in (401, 403):
                auth_failed = True
                continue
            raise

    if auth_failed:
        raise PermissionError("All auth methods were rejected")
    raise PermissionError("No API credentials available")


def _send_telegram(text: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    payload = urlencode(
        {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = Request(
        url=f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(req, timeout=15):
        pass


def _vehicle_id(row: dict) -> str | None:
    return row.get("id") or row.get("vehicle_id") or row.get("vehicleIdentifier") or row.get("vin")


def _vehicle_rows(payload):
    if isinstance(payload, list):
        if payload and isinstance(payload[0], dict):
            return payload
        if payload and isinstance(payload[0], str):
            return [{"id": v} for v in payload]
    if isinstance(payload, dict):
        for key in ("vehicles", "items", "data"):
            rows = payload.get(key)
            if isinstance(rows, list):
                if rows and isinstance(rows[0], dict):
                    return rows
                if rows and isinstance(rows[0], str):
                    return [{"id": v} for v in rows]
    return []


def _session_file() -> Path | None:
    candidates = sorted(
        SESSION_DIR.glob("telegram_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    if not candidates:
        return None
    if TELEGRAM_CHAT_ID:
        for c in candidates:
            if f"telegram_{TELEGRAM_CHAT_ID}_" in c.name:
                return c
    return candidates[0]


def _pick(payload, keys):
    if isinstance(payload, dict):
        for key in keys:
            if payload.get(key) is not None:
                return payload.get(key)
        for wrapper in ("status", "ev", "battery", "data", "vehicle_status"):
            nested = payload.get(wrapper)
            if isinstance(nested, dict):
                for key in keys:
                    if nested.get(key) is not None:
                        return nested.get(key)
    return None


def _load_offset() -> int:
    try:
        return int(STATE_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def _save_offset(offset: int) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(str(offset), encoding="utf-8")


def _load_cached_vehicle_id() -> str | None:
    try:
        vid = VEHICLE_ID_CACHE.read_text(encoding="utf-8").strip()
        return vid or None
    except Exception:
        return None


def _save_cached_vehicle_id(vid: str) -> None:
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        VEHICLE_ID_CACHE.write_text(vid, encoding="utf-8")
    except Exception:
        pass


def _load_active_selection() -> dict[str, str] | None:
    try:
        payload = json.loads(ACTIVE_SELECTION_FILE.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            vid = str(payload.get("vehicle_id") or "").strip()
            if vid:
                return {
                    "vehicle_id": vid,
                    "provider": str(payload.get("provider") or ""),
                    "name": str(payload.get("name") or ""),
                    "model": str(payload.get("model") or ""),
                }
    except Exception:
        return None
    return None


def _save_active_selection(row: dict) -> None:
    vid = str(_vehicle_id(row) or "").strip()
    if not vid:
        return
    payload = {
        "vehicle_id": vid,
        "provider": str(row.get("provider") or ""),
        "name": str(row.get("name") or ""),
        "model": str(row.get("model") or ""),
    }
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        ACTIVE_SELECTION_FILE.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass


def _clear_active_selection() -> None:
    try:
        ACTIVE_SELECTION_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def _vehicle_label(row: dict) -> str:
    name = str(row.get("name") or "").strip()
    model = str(row.get("model") or "").strip()
    provider = str(row.get("provider") or "").strip()
    parts = [name] if name else []
    if model and model.lower() not in name.lower():
        parts.append(f"({model})")
    if provider and provider.lower() not in name.lower():
        parts.append(f"— {provider}")
    return " ".join(parts) if parts else str(_vehicle_id(row) or "vehicle")


def _is_powerwall_row(row: dict) -> bool:
    model = str(row.get("model") or "").lower()
    rid = str(_vehicle_id(row) or "").lower()
    return (
        "powerwall" in model
        or "battery" in model
        or rid.startswith("tesla_pw_")
        or rid.startswith("energy_")
    )


def _fmt_num(value, digits: int = 2) -> str:
    if value is None:
        return "0.00"
    try:
        return f"{float(value):.{digits}f}"
    except Exception:
        return "0.00"


def _fmt_miles(value) -> str:
    try:
        return f"{round(float(value)):,}"
    except Exception:
        return "0"


def _fmt_last_synced_utc(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "unknown"
    dt = None
    try:
        if raw.isdigit() and len(raw) == 14:
            dt = datetime.strptime(raw, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        else:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            dt = dt.astimezone(UTC)
    except Exception:
        return raw
    hour = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return f"{hour}:{dt.minute:02d} {ampm} UTC"


def _fmt_charge_eta(minutes) -> str:
    try:
        mins = round(float(minutes))
    except Exception:
        return ""
    if mins <= 0:
        return ""
    hours = mins / 60.0
    if hours >= 1:
        return f"~{round(hours)} hrs remaining to full"
    return f"~{mins} min remaining to full"


def _vehicles_help(rows: list[dict], header: str = "I found multiple vehicles.") -> str:
    lines = [
        header,
        "Reply with a number or name to select your active vehicle:",
    ]
    for i, row in enumerate(rows, start=1):
        lines.append(f"{i}. {_vehicle_label(row)}")
    lines.extend(
        [
            "",
            "After selecting, you can send plain commands:",
            "status, lock, unlock, refresh, start charging, stop charging",
        ]
    )
    return "\n".join(lines)


def _match_row(rows: list[dict], selector: str) -> dict | None:
    selector = (selector or "").strip().lower()
    if not selector:
        return None
    if selector.isdigit():
        idx = int(selector) - 1
        if 0 <= idx < len(rows):
            return rows[idx]
    for row in rows:
        candidates = {
            str(_vehicle_id(row) or "").lower(),
            str(row.get("provider") or "").lower(),
            str(row.get("name") or "").lower(),
            str(row.get("model") or "").lower(),
        }
        # Add each word from name/model separately so e.g. "home" matches "Home (battery)"
        for field in ("name", "model", "provider"):
            candidates.update(w.lower() for w in str(row.get(field) or "").split())
        if selector in candidates:
            return row
        # Prefix match: "tesla" matches "tesla_fleet" / "tesla_personal"
        if any(c.startswith(selector) or selector.startswith(c) for c in candidates if c):
            return row
    return None


def _get_target_vehicle(rows: list[dict], message: str) -> tuple[dict | None, str | None]:
    if not rows:
        vid = _load_cached_vehicle_id()
        if vid:
            return ({"id": vid, "name": "", "model": "", "provider": ""}, None)
        return None, "I could not find your vehicle right now. Please try again in a moment."

    text = (message or "").strip().lower()
    selection = None
    if text:
        tokens = text.split()
        if len(tokens) >= 2 and tokens[0] in {"status", "vehicle", "select", "use"}:
            selection = " ".join(tokens[1:]).strip()
        elif len(tokens) == 1:
            selection = tokens[0]

    if selection:
        picked = _match_row(rows, selection)
        if picked:
            _save_active_selection(picked)
            _save_cached_vehicle_id(str(_vehicle_id(picked)))
            return picked, f"Active vehicle set to {_vehicle_label(picked)}"

    active = _load_active_selection()
    if active:
        picked = _match_row(rows, active.get("vehicle_id", ""))
        if picked:
            return picked, None

    if len(rows) == 1:
        _save_active_selection(rows[0])
        _save_cached_vehicle_id(str(_vehicle_id(rows[0])))
        return rows[0], None

    return None, _vehicles_help(rows)


def _status_text_for_row(row: dict) -> str:
    vid = _vehicle_id(row)
    if not vid:
        return "I could not find your vehicle right now. Please try again in a moment."
    status = _api_request_json(f"/vehicles/{vid}/status")

    if _is_powerwall_row(row):
        return _format_powerwall_status(row, status, include_menu=True)

    provider = str(row.get("provider") or "").lower()
    if provider == "kia":
        return _format_kia_status(row, status)

    return _format_generic_status(row, status)


def _format_kia_status(row: dict, status: dict) -> str:
    battery = _pick(status, ["battery_percent", "battery"])
    ev_range = _pick(status, ["ev_range_miles", "range_miles", "range"])
    is_charging = bool(_pick(status, ["is_charging", "charging"]))
    charge_eta = _fmt_charge_eta(
        _pick(status, ["charge_remaining_minutes", "remaining_charge_minutes"])
    )
    charge_limits = status.get("charge_limits") if isinstance(status, dict) else None
    doors_locked = bool(_pick(status, ["doors_locked", "locked", "is_locked"]))
    doors = status.get("doors") if isinstance(status, dict) else None
    climate_on = bool(_pick(status, ["climate_on", "hvac_on"]))
    battery_12v = _pick(status, ["battery_12v_percent", "battery_12v"])
    location = status.get("location") if isinstance(status, dict) else None
    odometer = _pick(status, ["odometer", "odometer_miles", "mileage"])
    last_synced = _pick(status, ["last_synced", "last_updated", "updated_at"])

    name = str(row.get("name") or "Your Vehicle")
    model = str(row.get("model") or "Vehicle")
    year = row.get("year")
    model_year = f"{model} {year}" if year else model

    lines = [f"Here's your {name} ({model_year}) status:", ""]

    if battery is not None:
        if ev_range is not None:
            lines.append(
                f"🔋 Battery: {round(float(battery))}% — {_fmt_miles(ev_range)} miles of range"
            )
        else:
            lines.append(f"🔋 Battery: {round(float(battery))}%")

    charging_text = "Yes" if is_charging else "No"
    if is_charging and charge_eta:
        lines.append(f"⚡ Charging: {charging_text} — {charge_eta}")
    else:
        lines.append(f"⚡ Charging: {charging_text}")

    if isinstance(charge_limits, dict):
        lines.append(
            f"🎯 Charge limits: AC {charge_limits.get('ac') if charge_limits.get('ac') is not None else '?'}% / "
            f"DC {charge_limits.get('dc') if charge_limits.get('dc') is not None else '?'}%"
        )

    doors_text = "Locked" if doors_locked else "Unlocked"
    all_closed = True
    if isinstance(doors, dict):
        all_closed = not any(bool(v) for v in doors.values())
    lines.append(f"🔒 Doors: {doors_text}, {'all closed' if all_closed else 'check doors'}")

    lines.append(f"❄️ Climate: {'On' if climate_on else 'Off'}")

    if battery_12v is not None:
        lines.append(f"🌡️ 12V Battery: {round(float(battery_12v))}%")

    maps_line = "📍 Location: unavailable"
    if isinstance(location, dict):
        lat = location.get("lat")
        lon = location.get("lon")
        if lat is not None and lon is not None:
            maps_line = f'📍 Location: <a href="https://maps.google.com/?q={lat},{lon}">Maps</a>'
    lines.append(maps_line)

    if odometer is not None:
        lines.append(f"🛣️ Odometer: {_fmt_miles(odometer)} miles")

    lines.append("")
    lines.append(f"Last synced: {_fmt_last_synced_utc(last_synced)}")
    return "\n".join(lines)


def _format_powerwall_status(row: dict, status: dict, include_menu: bool) -> str:
    power = status.get("power") if isinstance(status, dict) else {}
    impact = status.get("impact") if isinstance(status, dict) else {}
    energy = status.get("energy") if isinstance(status, dict) else {}
    site_meta = status.get("site") if isinstance(status, dict) else {}
    periods = (energy or {}).get("periods") or {}
    today = periods.get("today") or {}

    # site_name: prefer backend site.name, fall back to vehicle row name
    site_name = str((site_meta or {}).get("name") or row.get("name") or "My Home")
    battery_percent = _pick(status, ["battery_percent", "battery"])
    home_load = (power or {}).get("home_load_kw")
    solar_kw = (power or {}).get("solar_kw")
    battery_kw = (power or {}).get("battery_kw")
    battery_flow = str((power or {}).get("battery_flow") or "")
    grid_kw = (power or {}).get("grid_kw")
    grid_flow = str((power or {}).get("grid_flow") or "")
    self_powered = (impact or {}).get("self_powered_percent_estimate")
    generated_today = today.get("generated_kwh")
    grid_import_today = today.get("grid_imported_kwh")

    # Show signed kW values so direction is clear in text
    def _signed_kw(value, flow: str, neg_label: str) -> str:
        if value is None:
            return "0.00 kW"
        v = float(value)
        signed = -v if flow == neg_label else v
        return f"{signed:+.2f} kW"

    # battery: negative = charging, positive = discharging
    battery_kw_signed = _signed_kw(battery_kw, battery_flow, "charging")
    # grid: negative = exporting, positive = importing
    grid_kw_signed = _signed_kw(grid_kw, grid_flow, "exporting")

    lines = [
        f"⚡ {site_name} — Powerwall Status",
        "",
        f"🔋 Current battery: {_fmt_num(battery_percent)}%",
        f"🏠 Home load: {_fmt_num(home_load)} kW",
        f"☀️ Solar generation: {_fmt_num(solar_kw)} kW",
        f"🔋 Battery power: {battery_kw_signed}",
        f"🔌 Grid power: {grid_kw_signed}",
        f"🌱 Self-powered (est.): {_fmt_num(self_powered, 1)}%",
        f"📈 Generated today: {_fmt_num(generated_today)} kWh",
        f"⬇️ Grid import (today): {_fmt_num(grid_import_today)} kWh",
    ]

    if include_menu:
        lines.extend(
            [
                "",
                "Powerwall Commands:",
                "1. Current power status",
                "2. Energy generated today",
                "3. Energy generated this week",
                "4. Energy generated this month",
                "5. Impact summary",
                "6. Refresh data",
                "0. Main menu",
                "",
                "Reply with a number or keyword.",
                "Reply 0 to return to the main menu",
            ]
        )

    return "\n".join(lines)


def _format_generic_status(row: dict, status: dict) -> str:
    battery = _pick(
        status,
        [
            "battery_percent",
            "battery",
            "battery_level",
            "soc",
            "state_of_charge",
            "battery_percentage",
        ],
    )
    ev_range = _pick(status, ["ev_range_miles", "range_miles", "range", "distance_to_empty"])
    total_range = _pick(status, ["total_range_miles", "total_range"])
    fuel_range = _pick(status, ["fuel_range_miles", "fuel_range"])
    plugged = _pick(status, ["is_plugged_in", "plugged_in"])
    charging = _pick(status, ["is_charging", "charging"])
    doors_locked = _pick(status, ["doors_locked", "locked", "is_locked"])
    climate_on = _pick(status, ["climate_on", "hvac_on"])
    engine_on = _pick(status, ["engine_on", "ignition_on"])
    last_synced = _pick(status, ["last_synced", "last_updated", "updated_at"])

    provider = row.get("provider") or "vehicle"
    model = row.get("model") or row.get("name") or "Vehicle"
    vid = _vehicle_id(row)
    lines = [f"{model} ({provider}, {vid})", ""]
    if battery is not None:
        if ev_range is not None:
            lines.append(f"Battery: {battery}% (~{ev_range} miles)")
        else:
            lines.append(f"Battery: {battery}%")
    if total_range is not None:
        lines.append(f"Total range: {total_range} miles")
    if fuel_range is not None:
        lines.append(f"Fuel range: {fuel_range} miles")
    if plugged is not None or charging is not None:
        if bool(plugged) and bool(charging):
            lines.append("Charging: plugged in and charging")
        elif bool(plugged):
            lines.append("Charging: plugged in (not charging)")
        else:
            lines.append("Charging: not plugged in")
    if doors_locked is not None:
        lines.append(f"Doors: {'locked' if bool(doors_locked) else 'unlocked'}")
    if climate_on is not None:
        lines.append(f"Climate: {'on' if bool(climate_on) else 'off'}")
    if engine_on is not None:
        lines.append(f"Engine: {'on' if bool(engine_on) else 'off'}")
    if last_synced is not None:
        lines.append(f"Last synced: {last_synced}")

    return "\n".join(lines)


def _powerwall_menu_response(row: dict, status: dict, text: str) -> str | None:
    energy = status.get("energy") if isinstance(status, dict) else {}
    impact = status.get("impact") if isinstance(status, dict) else {}
    periods = (energy or {}).get("periods") or {}

    if text in {"1", "current", "current power", "power"}:
        return _format_powerwall_status(row, status, include_menu=True)
    if text in {"2", "today", "generated today"}:
        p = periods.get("today") or {}
        return (
            "📈 Powerwall — Today\n\n"
            f"Generated: {_fmt_num(p.get('generated_kwh'))} kWh\n"
            f"Grid import: {_fmt_num(p.get('grid_imported_kwh'))} kWh\n"
            f"Battery discharged: {_fmt_num(p.get('battery_discharged_kwh'))} kWh"
        )
    if text in {"3", "week", "this week"}:
        p = periods.get("week") or {}
        return (
            "📈 Powerwall — This Week\n\n"
            f"Generated: {_fmt_num(p.get('generated_kwh'))} kWh\n"
            f"Grid import: {_fmt_num(p.get('grid_imported_kwh'))} kWh\n"
            f"Battery discharged: {_fmt_num(p.get('battery_discharged_kwh'))} kWh"
        )
    if text in {"4", "month", "this month"}:
        p = periods.get("month") or {}
        return (
            "📈 Powerwall — This Month\n\n"
            f"Generated: {_fmt_num(p.get('generated_kwh'))} kWh\n"
            f"Grid import: {_fmt_num(p.get('grid_imported_kwh'))} kWh\n"
            f"Battery discharged: {_fmt_num(p.get('battery_discharged_kwh'))} kWh"
        )
    if text in {"5", "impact", "impact summary"}:
        return (
            "🌱 Powerwall — Impact Summary\n\n"
            f"Self-powered (est.): {_fmt_num(impact.get('self_powered_percent_estimate'), 1)}%\n"
            f"Storm mode active: {'Yes' if bool(impact.get('storm_mode_active')) else 'No'}"
        )
    if text in {"6", "refresh", "refresh data"}:
        vid = _vehicle_id(row)
        if not vid:
            return "I could not resolve the selected vehicle."
        result = _api_request_json(f"/vehicles/{vid}/refresh", method="POST", body=None)
        message = (
            str(result.get("message") or "Refresh requested")
            if isinstance(result, dict)
            else "Refresh requested"
        )
        return f"{message}\n\n{_format_powerwall_status(row, _api_request_json(f'/vehicles/{vid}/status'), include_menu=True)}"
    return None


def _is_status_command(text: str) -> bool:
    return text in {"status", "detail", "details", "info", "state"} or text.startswith("status ")


def _action_from_message(text: str) -> tuple[str, str, dict | None] | None:
    if text in {"lock", "lock car", "secure"}:
        return ("POST", "/lock", None)
    if text in {"unlock", "unlock car"}:
        return ("POST", "/unlock", None)
    if text in {"refresh", "sync", "update", "refresh status"}:
        return ("POST", "/refresh", None)
    if text in {"start charging", "charge start", "start charge", "charge on"}:
        return ("POST", "/charge/start", None)
    if text in {"stop charging", "charge stop", "stop charge", "charge off"}:
        return ("POST", "/charge/stop", None)
    if text in {"start climate", "climate on", "climate start"}:
        return ("POST", "/climate/start", {"temp": 72, "defrost": False, "heating": False})
    if text in {"stop climate", "climate off", "climate stop"}:
        return ("POST", "/climate/stop", None)
    return None


def _main_menu(rows: list[dict]) -> str:
    """Top-level menu: vehicle chooser for multi-vehicle, command list for single."""
    if len(rows) > 1:
        return _vehicles_help(rows, header="Choose a vehicle:")
    return _help_text(rows)


def _help_text(rows: list[dict] | None = None) -> str:
    # Build the vehicle selector hint from actual registered vehicles
    if rows:
        selectors = []
        for i, row in enumerate(rows, start=1):
            selectors.append(str(i))
            # Prefer model name, fall back to provider for a recognisable keyword
            label = (str(row.get("model") or "") or str(row.get("provider") or "")).lower()
            if label:
                selectors.append(label)
        selector_hint = ", ".join(selectors)
    else:
        selector_hint = "1, 2, ..."

    lines = [
        "Commands:",
        f"- select vehicle: {selector_hint}",
        "- status",
        "- lock / unlock",
        "- refresh",
        "- start charging / stop charging",
        "- start climate / stop climate",
    ]
    if rows and len(rows) > 1:
        lines.append("")
        lines.append("Available vehicles:")
        for i, row in enumerate(rows, start=1):
            lines.append(f"{i}. {_vehicle_label(row)}")
    return "\n".join(lines)


def _kia_commands_menu() -> str:
    return "\n".join(
        [
            "Kia Commands:",
            "1. status",
            "2. lock",
            "3. unlock",
            "4. refresh",
            "5. start charging",
            "6. stop charging",
            "7. start climate",
            "8. stop climate",
            "0. Main menu",
            "",
            "Reply with a command or keyword.",
            "Reply 0 to return to the main menu",
        ]
    )


def _selection_response(select_notice: str | None, row: dict) -> str:
    status_text = _status_text_for_row(row)
    if _is_powerwall_row(row):
        # Powerwall status already includes its submenu.
        return f"{select_notice or 'Vehicle selected.'}\n\n{status_text}"
    if str(row.get("provider") or "").lower() == "kia":
        return f"{select_notice or 'Vehicle selected.'}\n\n{status_text}\n\n{_kia_commands_menu()}"
    return f"{select_notice or 'Vehicle selected.'}\n\n{status_text}"


def _handle_message(user_message: str) -> str:
    global _HAS_ACTIVE_SELECTION
    try:
        vehicles = _api_request_json("/vehicles")
        rows = _vehicle_rows(vehicles)
        text = (user_message or "").strip().lower()

        if not text:
            return _help_text(rows)

        # Greetings always return the vehicle chooser so the user can select
        # their vehicle immediately.
        if text in {"hi", "hello", "hey", "howdy", "hiya", "yo", "sup"} or (
            len(rows) > 1 and _is_status_command(text) and len(text.split()) == 1
        ):
            return _vehicles_help(rows, header="UniClaw — choose a vehicle:")

        target, select_notice = _get_target_vehicle(rows, text)
        if target is None:
            return select_notice or _help_text(rows)

        # If a vehicle was just matched by name/provider/model word → show its selection menu
        if select_notice:
            _HAS_ACTIVE_SELECTION = True
            return _selection_response(select_notice, target)

        if text in {"0", "main", "main menu", "menu"}:
            _clear_active_selection()
            _HAS_ACTIVE_SELECTION = False
            if len(rows) > 1:
                return _vehicles_help(rows, header="Main menu — choose a vehicle:")
            # Single vehicle: re-show its status + command menu
            if rows:
                _HAS_ACTIVE_SELECTION = True
                return _selection_response(None, rows[0])
            return _help_text(rows)

        # Powerwall submenu (1-6/keywords) after explicit selection.
        if _is_powerwall_row(target) and _HAS_ACTIVE_SELECTION and not select_notice:
            if text in {
                "1",
                "2",
                "3",
                "4",
                "5",
                "6",
                "current",
                "current power",
                "power",
                "today",
                "week",
                "month",
                "impact",
                "impact summary",
                "refresh",
                "refresh data",
            }:
                pw_status = _api_request_json(f"/vehicles/{_vehicle_id(target)}/status")
                pw_reply = _powerwall_menu_response(target, pw_status, text)
                if pw_reply:
                    return pw_reply

        if text in {"1", "2", "3"} or text in {
            str(target.get("provider", "")).lower(),
            str(target.get("name", "")).lower(),
            str(target.get("model", "")).lower(),
            str(_vehicle_id(target) or "").lower(),
            f"select {str(target.get('provider', '')).lower()}".strip(),
            f"use {str(target.get('provider', '')).lower()}".strip(),
        }:
            _HAS_ACTIVE_SELECTION = True
            return _selection_response(select_notice, target)

        if text in {"help", "commands"}:
            return _help_text(rows)

        if _is_status_command(text):
            status_text = _status_text_for_row(target)
            return f"{select_notice}\n\n{status_text}" if select_notice else status_text

        action = _action_from_message(text)
        if action:
            method, suffix, body = action
            vid = _vehicle_id(target)
            if not vid:
                return "I could not resolve the selected vehicle."
            result = _api_request_json(f"/vehicles/{vid}{suffix}", method=method, body=body)
            message = (
                str(result.get("message") or result.get("status") or "Command sent")
                if isinstance(result, dict)
                else "Command sent"
            )
            if select_notice:
                return f"{select_notice}\n{message}"
            return message

        return f"I did not recognize that command.\n{_help_text(rows)}"
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError, PermissionError):
        return "Trouble reaching your vehicle right now. Please try again shortly."


def _poll_telegram(offset: int) -> tuple[list[dict], int]:
    """Call getUpdates and return (updates, new_offset)."""
    url = (
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
        f"?timeout=20&offset={offset}&allowed_updates=%5B%22message%22%5D"
    )
    try:
        req = Request(url=url, method="GET")
        with urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        updates = data.get("result", [])
        if updates:
            offset = updates[-1]["update_id"] + 1
        return updates, offset
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        return [], offset


def _is_vehicle_command(text: str) -> bool:
    """Return True for messages the fallback handles directly (not forwarded to ZeroClaw)."""
    t = text.strip().lower()
    if not t:
        return True
    # Greetings
    if t in {"hi", "hello", "hey", "howdy", "hiya", "yo", "sup"}:
        return True
    # Numeric selection
    if t.isdigit():
        return True
    # Known single-word commands
    if t in {
        "status",
        "lock",
        "unlock",
        "refresh",
        "menu",
        "help",
        "commands",
        "0",
        "main",
        "current",
        "power",
        "today",
        "week",
        "month",
        "impact",
    }:
        return True
    # Multi-word commands
    if any(
        t.startswith(p)
        for p in (
            "start charg",
            "stop charg",
            "start clim",
            "stop clim",
            "select ",
            "use ",
            "vehicle ",
            "status ",
            "refresh data",
            "current power",
            "impact summary",
        )
    ):
        return True
    # Single-word inputs: always handle locally — ZeroClaw NLP is useless for bare words.
    # _handle_message will either match a vehicle name/provider or show help.
    return len(t.split()) == 1


def _vehicle_bearer_token() -> str:
    """Return a bearer token for authenticating requests to the vehicle service."""
    env_data = _load_env_vars()
    return _get_oauth_token(
        env_data,
        "vehicles:read providers:read vehicles:write providers:write",
    )


def _forward_to_zeroclaw(message: str) -> str:
    """POST to ZeroClaw webhook and return its text response."""
    token = _vehicle_bearer_token()
    body = json.dumps({"message": message}).encode("utf-8")
    req = Request(
        url=f"{ZEROCLAW_API_BASE}/webhook",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("reply") or data.get("response") or data.get("message") or "")
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return ""


def main() -> int:
    global _HAS_ACTIVE_SELECTION, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
    if DEPLOY_MODE != "local":
        return 0

    env_data = _load_env_vars()
    TELEGRAM_BOT_TOKEN = _resolve_secret("TELEGRAM_BOT_TOKEN", env_data) or TELEGRAM_BOT_TOKEN
    TELEGRAM_CHAT_ID = _resolve_secret("TELEGRAM_ALLOWED_USER", env_data) or TELEGRAM_CHAT_ID
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return 0

    offset = _load_offset()
    _clear_active_selection()
    _HAS_ACTIVE_SELECTION = False

    while True:
        try:
            updates, offset = _poll_telegram(offset)
            _save_offset(offset)

            for upd in updates:
                msg = upd.get("message", {})
                msg_chat_id = str(msg.get("chat", {}).get("id", ""))
                text = str(msg.get("text") or "").strip()

                # Only respond to the allowed user
                if msg_chat_id != TELEGRAM_CHAT_ID:
                    continue
                if not text:
                    continue

                if _is_vehicle_command(text):
                    reply = _handle_message(text)
                else:
                    # Forward to ZeroClaw for NLP
                    reply = _forward_to_zeroclaw(text)
                    if not reply:
                        reply = _handle_message(text)

                if reply:
                    _send_telegram(reply)

        except Exception:
            traceback.print_exc(file=sys.stderr)
            print("telegram-fallback: loop error", file=sys.stderr)
        time.sleep(0)  # getUpdates timeout=20 provides the rate-limiting


if __name__ == "__main__":
    raise SystemExit(main())
