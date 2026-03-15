"""Format Vehicle API responses as human-readable text.

Ported from extensions/alexa/src/speech.py with adaptations for messaging
channels (includes emoji, maps links, etc.).
"""

from datetime import datetime, timezone

from . import router

# Battery thresholds for warnings
_BATTERY_CRITICAL = 15
_BATTERY_LOW = 30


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
            return datetime.strptime(raw, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    return None


def _relative_time(raw_timestamp: str) -> str:
    """Convert a timestamp string to a human-readable relative time."""
    dt = _parse_timestamp(raw_timestamp)
    if dt is None:
        return "unknown"
    now = datetime.now(timezone.utc)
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
    lines: list[str] = []
    warnings: list[str] = []

    # ── Header ────────────────────────────────────────────────────────
    battery = status.get("battery_percent")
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
        ev_range = status.get("ev_range_miles")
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
        fuel_range = status.get("fuel_range_miles")
        if fuel_range is not None:
            lines.append(f"\u26fd Fuel: ~{int(fuel_range)} miles of range")

    # ── Charging / Plug ───────────────────────────────────────────────
    if status.get("is_charging"):
        remaining = status.get("charge_remaining_minutes")
        if remaining:
            lines.append(f"\u26a1 Charging \u2014 {remaining} min remaining")
        else:
            lines.append("\u26a1 Charging")
    elif status.get("is_plugged_in"):
        lines.append("\U0001f50c Plugged in, not charging")
    else:
        lines.append("\U0001f50c Not plugged in")

    # ── Doors ─────────────────────────────────────────────────────────
    locked = status.get("doors_locked")
    if locked is True:
        lines.append("\U0001f512 Doors: Locked")
    elif locked is False:
        lines.append("\U0001f513 Doors: Unlocked")

    # ── Climate ───────────────────────────────────────────────────────
    if status.get("climate_on"):
        temp = status.get("climate_temp", "?")
        defrost = status.get("defrost_on", False)
        suffix = " (defrost)" if defrost else ""
        lines.append(f"\u2744\ufe0f Climate: {temp}\u00b0F{suffix}")
    else:
        lines.append("\u2744\ufe0f Climate: Off")

    # ── 12V Battery ───────────────────────────────────────────────────
    batt_12v = status.get("battery_12v_percent")
    if batt_12v is not None:
        lines.append(f"\U0001f321\ufe0f 12V Battery: {batt_12v}%")

    # ── Location ──────────────────────────────────────────────────────
    loc = status.get("location", {})
    lat = loc.get("lat")
    lon = loc.get("lon")
    if lat and lon:
        lines.append(
            f"\U0001f4cd https://maps.google.com/?q={round(lat, 4)},{round(lon, 4)}"
        )

    # ── Last Synced ───────────────────────────────────────────────────
    last_synced = status.get("last_synced")
    if last_synced:
        lines.append(f"\U0001f550 Last synced: {_relative_time(last_synced)}")

    # ── Warnings ──────────────────────────────────────────────────────
    if is_critical:
        if not status.get("is_plugged_in"):
            warnings.append(
                "Heads up \u2014 battery is critically low! You should plug in soon."
            )
        else:
            warnings.append("Heads up \u2014 battery is critically low!")
    elif is_low:
        warnings.append("Battery is getting low. Consider plugging in.")

    if status.get("tire_pressure_warning"):
        warnings.append("Tire pressure warning is on.")

    if warnings:
        lines.append("")
        lines.extend(warnings)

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
