"""Format Vehicle API responses as human-readable text.

Ported from extensions/alexa/src/speech.py with adaptations for messaging
channels (includes emoji, maps links, etc.).
"""

from datetime import UTC, datetime

from . import router

# Battery thresholds for warnings
_BATTERY_CRITICAL = 15
_BATTERY_LOW = 30


def _pick(payload: dict, keys: list[str], wrappers: tuple[str, ...] = ()):
    """Pick the first non-None value from known top-level or nested keys."""
    if not isinstance(payload, dict):
        return None

    for key in keys:
        value = payload.get(key)
        if value is not None:
            return value

    for wrapper in wrappers:
        nested = payload.get(wrapper)
        if not isinstance(nested, dict):
            continue
        for key in keys:
            value = nested.get(key)
            if value is not None:
                return value

    return None


def _parse_timestamp(raw: str) -> datetime | None:
    """Parse various timestamp formats into a timezone-aware datetime.

    Supports:
    - ISO 8601: "2026-02-27T18:12:18Z", "2026-02-27T18:12:18+00:00"
    - Compact:  "20260227181218" (YYYYMMDDHHmmSS, from Kia/Hyundai APIs)
    """
    # ISO 8601
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        pass

    # Compact format: YYYYMMDDHHmmSS (14 digits)
    if raw.isdigit() and len(raw) == 14:
        try:
            return datetime.strptime(raw, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        except ValueError:
            pass

    return None


def _relative_time(raw_timestamp: str) -> str:
    """Convert a timestamp string to a human-readable relative time."""
    dt = _parse_timestamp(raw_timestamp)
    if dt is None:
        return "unknown"
    now = datetime.now(UTC)
    delta = now - dt
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return "just now"
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        mins = seconds // 60
        return f"{mins}m ago"
    if seconds < 86400:
        hours = seconds // 3600
        return f"{hours}h ago"
    days = seconds // 86400
    return f"{days}d ago"


def format_status(
    status: dict,
    vehicle_name: str = "Your car",
    vehicle_year: str | None = None,
    vehicle_model: str | None = None,
) -> str:
    """Format a vehicle status response as a rich emoji-formatted message."""
    wrappers = ("status", "vehicle_status", "data", "ev", "battery")

    battery = _pick(
        status,
        ["battery_percent", "battery", "soc", "state_of_charge", "battery_percentage"],
        wrappers,
    )
    ev_range = _pick(status, ["ev_range_miles", "range_miles", "range"], wrappers)
    fuel_range = _pick(status, ["fuel_range_miles", "fuel_range"], wrappers)
    is_charging = _pick(status, ["is_charging", "charging"], wrappers)
    is_plugged_in = _pick(status, ["is_plugged_in", "plugged_in"], wrappers)
    charge_remaining = _pick(
        status,
        ["charge_remaining_minutes", "remaining_charge_minutes"],
        wrappers,
    )
    doors_locked = _pick(status, ["doors_locked", "locked", "is_locked"], wrappers)
    climate_on = _pick(status, ["climate_on", "hvac_on"], wrappers)
    climate_temp = _pick(status, ["climate_temp", "temperature"], wrappers)
    defrost_on = _pick(status, ["defrost_on", "defrost"], wrappers)
    battery_12v = _pick(status, ["battery_12v_percent", "battery_12v"], wrappers)
    odometer = _pick(status, ["odometer", "odometer_miles", "mileage"], wrappers)
    last_synced = _pick(status, ["last_synced", "last_updated", "updated_at"], wrappers)

    raw_location = status.get("location")
    if not isinstance(raw_location, dict):
        raw_location = _pick(status, ["location"], wrappers)
    loc = raw_location if isinstance(raw_location, dict) else {}

    charge_limits = status.get("charge_limits")
    if not isinstance(charge_limits, dict):
        nested_status = status.get("status")
        if isinstance(nested_status, dict) and isinstance(nested_status.get("charge_limits"), dict):
            charge_limits = nested_status.get("charge_limits")

    lines: list[str] = []
    warnings: list[str] = []

    # ── Header ────────────────────────────────────────────────────────
    header_parts = [vehicle_name]
    if vehicle_year or vehicle_model:
        tag = " ".join(filter(None, [vehicle_year, vehicle_model]))
        header_parts.append(tag)
    header = " \u2014 ".join(header_parts)

    is_critical = battery is not None and battery <= _BATTERY_CRITICAL
    is_low = battery is not None and battery <= _BATTERY_LOW
    header_emoji = "\u26a0\ufe0f" if is_critical else ""
    lines.append(f"{header_emoji} {header}".strip())
    lines.append("")

    # ── Battery / Range ───────────────────────────────────────────────
    if battery is not None:
        if ev_range is not None:
            range_int = int(ev_range)
            if is_low:
                range_text = f"only {range_int} miles of range"
            else:
                range_text = f"{range_int} miles of range"
            lines.append(f"\U0001f50b Battery: {battery}% \u2014 {range_text}")
        else:
            lines.append(f"\U0001f50b Battery: {battery}%")
    else:
        if fuel_range is not None:
            lines.append(f"\u26fd Fuel: ~{int(fuel_range)} miles of range")

    # ── Charging / Plug ───────────────────────────────────────────────
    if is_charging is True:
        remaining = charge_remaining
        if remaining:
            lines.append(f"\u26a1 Charging \u2014 {remaining} min remaining")
        else:
            lines.append("\u26a1 Charging")
    elif is_plugged_in is True:
        lines.append("\U0001f50c Plugged in, not charging")
    else:
        lines.append("\U0001f50c Not plugged in")

    if isinstance(charge_limits, dict):
        ac_limit = charge_limits.get("ac")
        dc_limit = charge_limits.get("dc")
        if ac_limit is not None or dc_limit is not None:
            lines.append(
                f"\U0001f3af Charge limits: AC {ac_limit if ac_limit is not None else '?'}% / "
                f"DC {dc_limit if dc_limit is not None else '?'}%"
            )

    # ── Doors ─────────────────────────────────────────────────────────
    if doors_locked is True:
        lines.append("\U0001f512 Doors: Locked")
    elif doors_locked is False:
        lines.append("\U0001f513 Doors: Unlocked")

    # ── Climate ───────────────────────────────────────────────────────
    if climate_on is True:
        temp = climate_temp if climate_temp is not None else "?"
        defrost = bool(defrost_on)
        suffix = " (defrost)" if defrost else ""
        lines.append(f"\u2744\ufe0f Climate: {temp}\u00b0F{suffix}")
    else:
        lines.append("\u2744\ufe0f Climate: Off")

    # ── 12V Battery ───────────────────────────────────────────────────
    if battery_12v is not None:
        lines.append(f"\U0001f321\ufe0f 12V Battery: {battery_12v}%")

    # ── Odometer ──────────────────────────────────────────────────────
    if odometer is not None:
        try:
            lines.append(f"\U0001f6e3\ufe0f Odometer: {int(float(odometer)):,} miles")
        except (TypeError, ValueError):
            lines.append(f"\U0001f6e3\ufe0f Odometer: {odometer}")

    # ── Location ──────────────────────────────────────────────────────
    lat = loc.get("lat")
    lon = loc.get("lon")
    if lat and lon:
        lines.append(
            f"\U0001f4cd https://maps.google.com/?q={round(lat, 4)},{round(lon, 4)}"
        )

    # ── Last Synced ───────────────────────────────────────────────────
    if last_synced:
        lines.append(f"\U0001f550 Last synced: {_relative_time(last_synced)}")

    # ── Warnings ──────────────────────────────────────────────────────
    if is_critical:
        if not is_plugged_in:
            warnings.append(
                "Heads up \u2014 battery is critically low! You should plug in soon."
            )
        else:
            warnings.append("Heads up \u2014 battery is critically low!")
    elif is_low:
        warnings.append("Battery is getting low. Consider plugging in.")

    if _pick(status, ["tire_pressure_warning"], wrappers):
        warnings.append("Tire pressure warning is on.")

    if warnings:
        lines.append("")
        lines.extend(warnings)

    return "\n".join(lines)


def format_powerwall_energy_period(status: dict, period: str) -> str:
    """Format Powerwall energy summary for a selected period."""
    energy = status.get("energy") or {}
    periods = energy.get("periods") or {}
    period_data = periods.get(period) or {}

    label = {
        "today": "Today",
        "week": "This Week",
        "month": "This Month",
    }.get(period, period.title())

    generated = period_data.get("generated_kwh")
    home_used = period_data.get("home_used_kwh")
    battery_charged = period_data.get("battery_charged_kwh")
    battery_discharged = period_data.get("battery_discharged_kwh")
    grid_imported = period_data.get("grid_imported_kwh")
    grid_exported = period_data.get("grid_exported_kwh")

    def _fmt(value: float | int | None) -> str:
        if value is None:
            return "n/a"
        return f"{float(value):.2f} kWh"

    lines = [f"⚡ Powerwall Energy — {label}", ""]
    lines.append(f"☀️ Generated: {_fmt(generated)}")
    lines.append(f"🏠 Home used: {_fmt(home_used)}")
    lines.append(f"🔋 Battery charged: {_fmt(battery_charged)}")
    lines.append(f"🔋 Battery discharged: {_fmt(battery_discharged)}")
    lines.append(f"⬇️ Grid import: {_fmt(grid_imported)}")
    lines.append(f"⬆️ Grid export: {_fmt(grid_exported)}")
    return "\n".join(lines)


def format_powerwall_impact(status: dict) -> str:
    """Format Powerwall impact summary."""
    impact = status.get("impact") or {}
    operation_mode = impact.get("operation_mode") or "unknown"
    storm_mode_active = bool(impact.get("storm_mode_active"))
    self_powered = impact.get("self_powered_percent_estimate")

    lines = ["🌱 Powerwall Impact", ""]
    lines.append(f"Mode: {operation_mode}")
    lines.append(f"Storm Watch: {'active' if storm_mode_active else 'off'}")
    if self_powered is None:
        lines.append("Self-powered (est.): n/a")
    else:
        lines.append(f"Self-powered (est.): {float(self_powered):.1f}%")
    return "\n".join(lines)


def format_powerwall_status(status: dict, vehicle_name: str = "Your home") -> str:
    """Format a concise Powerwall status summary for chat channels."""
    power = status.get("power") or {}
    impact = status.get("impact") or {}
    today = ((status.get("energy") or {}).get("periods") or {}).get("today") or {}

    battery_percent = status.get("battery_percent")
    home_load_kw = power.get("home_load_kw")
    solar_kw = power.get("solar_kw")
    battery_kw = power.get("battery_kw")
    grid_kw = power.get("grid_kw")
    self_powered = impact.get("self_powered_percent_estimate")
    generated_today = today.get("generated_kwh")
    grid_import_today = today.get("grid_imported_kwh")

    def _fmt_pct(value: float | int | None, decimals: int = 1) -> str:
        if value is None:
            return "n/a"
        return f"{float(value):.{decimals}f}%"

    def _fmt_kw(value: float | int | None) -> str:
        if value is None:
            return "n/a"
        return f"{float(value):.2f} kW"

    def _fmt_kwh(value: float | int | None) -> str:
        if value is None:
            return "n/a"
        return f"{float(value):.2f} kWh"

    lines = [f"⚡ {vehicle_name} — Powerwall Status", ""]
    lines.append(f"🔋 Current battery: {_fmt_pct(battery_percent, 2)}")
    lines.append(f"🏠 Home load: {_fmt_kw(home_load_kw)}")
    lines.append(f"☀️ Solar generation: {_fmt_kw(solar_kw)}")
    lines.append(f"🔋 Battery power: {_fmt_kw(battery_kw)}")
    lines.append(f"🔌 Grid power: {_fmt_kw(grid_kw)}")
    lines.append(f"🌱 Self-powered (est.): {_fmt_pct(self_powered, 1)}")
    lines.append(f"📈 Generated today: {_fmt_kwh(generated_today)}")
    lines.append(f"⬇️ Grid import (today): {_fmt_kwh(grid_import_today)}")
    return "\n".join(lines)


def format_location(status: dict) -> str:
    """Extract location from status and format as a maps link."""
    loc = status.get("location", {})
    lat = loc.get("lat")
    lon = loc.get("lon")
    if lat and lon:
        return (
            f"\U0001f4cd Your car is at:\n"
            f"https://maps.google.com/?q={round(lat, 4)},{round(lon, 4)}"
        )
    return "Couldn't determine your car's location right now."


def format_command_result(command: str, success: bool) -> str:
    """Format the result of a write command (lock, unlock, climate, charge, refresh)."""
    labels: dict[str, tuple[str, str]] = {
        router.LOCK: ("\U0001f512 Car locked.", "Failed to lock the car."),
        router.UNLOCK: ("\U0001f513 Car unlocked.", "Failed to unlock the car."),
        router.CLIMATE_START: (
            "\u2744\ufe0f Climate started (72\u00b0F, 10 min).",
            "Failed to start climate.",
        ),
        router.CLIMATE_STOP: ("\u2744\ufe0f Climate stopped.", "Failed to stop climate."),
        router.CHARGE_START: ("\u26a1 Charging started.", "Failed to start charging."),
        router.CHARGE_STOP: ("\u26a1 Charging stopped.", "Failed to stop charging."),
        router.REFRESH: (
            "\U0001f504 Refresh requested. Data will update shortly.",
            "Failed to refresh.",
        ),
    }
    ok_msg, err_msg = labels.get(command, ("Done.", "Command failed."))
    return ok_msg if success else err_msg


def format_vehicle_menu(vehicles: list[dict]) -> str:
    """Present a numbered list of vehicles for selection."""
    lines = ["Which vehicle?\n"]
    for i, v in enumerate(vehicles, 1):
        name = v.get("name") or v.get("model") or "Unknown"
        provider = v.get("provider", "")
        lines.append(f"{i}. {name}" + (f" ({provider})" if provider else ""))
    lines.append("\nReply with a number.")
    return "\n".join(lines)
