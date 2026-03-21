"""Deterministic command matching for the command-based AI mode.

Maps numbered options and keyword aliases to Vehicle API actions.
No LLM inference — pure string parsing.
"""

import re

MENU_TEXT = (
    "UniClaw Commands:\n"
    "1. Check status\n"
    "2. Lock car\n"
    "3. Unlock car\n"
    "4. Start climate (72\u00b0F)\n"
    "5. Stop climate\n"
    "6. Start charging\n"
    "7. Stop charging\n"
    "8. Find my car\n"
    "9. Refresh data\n"
    "0. Main menu\n"
    "\n"
    "Reply with a number or keyword.\n"
    "Reply 0 anytime to show this menu."
)

POWERWALL_MENU_TEXT = (
    "Powerwall Commands:\n"
    "1. Current power status\n"
    "2. Energy generated today\n"
    "3. Energy generated this week\n"
    "4. Energy generated this month\n"
    "5. Impact summary\n"
    "6. Refresh data\n"
    "0. Main menu\n"
    "\n"
    "Reply with a number or keyword.\n"
    "Reply 0 to return to the main menu."
)

# Canonical command names
STATUS = "status"
LOCK = "lock"
UNLOCK = "unlock"
CLIMATE_START = "climate_start"
CLIMATE_STOP = "climate_stop"
CHARGE_START = "charge_start"
CHARGE_STOP = "charge_stop"
LOCATION = "location"
REFRESH = "refresh"
HELP = "help"
MAIN_MENU = "main_menu"
ENERGY_TODAY = "energy_today"
ENERGY_WEEK = "energy_week"
ENERGY_MONTH = "energy_month"
IMPACT = "impact"

_START_OVER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^/start$", re.I),
    re.compile(r"\b(start over|restart|home|main menu|go back|back to start)\b", re.I),
]

_SWITCH_VEHICLE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(switch|change|select)\s+(car|vehicle)\b", re.I),
    re.compile(r"\b(other|different)\s+(car|vehicle)\b", re.I),
]

# Number → command mapping
_NUMBER_MAP: dict[str, str] = {
    "1": STATUS,
    "2": LOCK,
    "3": UNLOCK,
    "4": CLIMATE_START,
    "5": CLIMATE_STOP,
    "6": CHARGE_START,
    "7": CHARGE_STOP,
    "8": LOCATION,
    "9": REFRESH,
    "0": MAIN_MENU,
}

_POWERWALL_NUMBER_MAP: dict[str, str] = {
    "1": STATUS,
    "2": ENERGY_TODAY,
    "3": ENERGY_WEEK,
    "4": ENERGY_MONTH,
    "5": IMPACT,
    "6": REFRESH,
    "0": MAIN_MENU,
}

# Keyword patterns → command mapping (checked in order)
_KEYWORD_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(status|check|battery|how.s my car|range)\b", re.I), STATUS),
    (re.compile(r"\b(lock(?!\s*off)|lock up|secure)\b", re.I), LOCK),
    (re.compile(r"\b(unlock|open)\b", re.I), UNLOCK),
    (
        re.compile(r"\b(warm|heat|cool|climate on|start climate|preheat|defrost|ac on)\b", re.I),
        CLIMATE_START,
    ),
    (re.compile(r"\b(climate off|stop climate|ac off|turn off)\b", re.I), CLIMATE_STOP),
    (re.compile(r"\b(start charg|charge on|plug in|begin charg)\b", re.I), CHARGE_START),
    (re.compile(r"\b(stop charg|charge off|end charg)\b", re.I), CHARGE_STOP),
    (re.compile(r"\b(where|find|location|parked|locate)\b", re.I), LOCATION),
    (re.compile(r"\b(refresh|sync|wake|update)\b", re.I), REFRESH),
    (re.compile(r"\b(help|menu|commands|options|\?)\b", re.I), HELP),
]

_POWERWALL_KEYWORD_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(status|power|current power|battery)\b", re.I), STATUS),
    (
        re.compile(
            r"\b(energy|generated|solar generation)\b.*\b(today|daily)\b|\b(today|daily)\b.*\b(energy|generated)\b",
            re.I,
        ),
        ENERGY_TODAY,
    ),
    (
        re.compile(
            r"\b(energy|generated|solar generation)\b.*\b(week|weekly)\b|\b(week|weekly)\b.*\b(energy|generated)\b",
            re.I,
        ),
        ENERGY_WEEK,
    ),
    (
        re.compile(
            r"\b(energy|generated|solar generation)\b.*\b(month|monthly)\b|\b(month|monthly)\b.*\b(energy|generated)\b",
            re.I,
        ),
        ENERGY_MONTH,
    ),
    (re.compile(r"\b(impact|self[- ]powered|storm watch|mode)\b", re.I), IMPACT),
    (re.compile(r"\b(refresh|sync|update)\b", re.I), REFRESH),
    (re.compile(r"\b(help|menu|commands|options|\?)\b", re.I), HELP),
]


def parse_command(text: str, *, powerwall_mode: bool = False) -> str | None:
    """Parse user text into a canonical command name.

    Returns None if no command is recognized.
    """
    stripped = text.strip()
    if not stripped:
        return None

    # Try exact number match first
    number_map = _POWERWALL_NUMBER_MAP if powerwall_mode else _NUMBER_MAP
    if stripped in number_map:
        return number_map[stripped]

    # Try keyword patterns
    keyword_patterns = _POWERWALL_KEYWORD_PATTERNS if powerwall_mode else _KEYWORD_PATTERNS
    for pattern, command in keyword_patterns:
        if pattern.search(stripped):
            return command

    return None


def get_menu_text(*, powerwall_mode: bool = False) -> str:
    """Return menu text appropriate for the selected vehicle type."""
    return POWERWALL_MENU_TEXT if powerwall_mode else MENU_TEXT


def is_start_over_request(text: str) -> bool:
    """Legacy helper retained for compatibility; start-over phrases are disabled."""
    return False


def is_switch_vehicle_request(text: str) -> bool:
    """Legacy helper retained for compatibility; switch phrases are disabled."""
    return False


def build_api_call(
    command: str,
    vehicle_id: str,
    base_url: str = "http://vehicle-service:8100",
) -> tuple[str, str, dict | None]:
    """Return (method, url, body) for a given command.

    Raises ValueError if the command is not a valid API action.
    """
    prefix = f"{base_url}/vehicles/{vehicle_id}"
    calls: dict[str, tuple[str, str, dict | None]] = {
        STATUS: ("GET", f"{prefix}/status", None),
        LOCK: ("POST", f"{prefix}/lock", None),
        UNLOCK: ("POST", f"{prefix}/unlock", None),
        CLIMATE_START: (
            "POST",
            f"{prefix}/climate/start",
            {"temp": 72, "defrost": False, "heating": False, "duration": 10},
        ),
        CLIMATE_STOP: ("POST", f"{prefix}/climate/stop", None),
        CHARGE_START: ("POST", f"{prefix}/charge/start", None),
        CHARGE_STOP: ("POST", f"{prefix}/charge/stop", None),
        LOCATION: ("GET", f"{prefix}/status", None),
        REFRESH: ("POST", f"{prefix}/refresh", None),
        ENERGY_TODAY: ("GET", f"{prefix}/status", None),
        ENERGY_WEEK: ("GET", f"{prefix}/status", None),
        ENERGY_MONTH: ("GET", f"{prefix}/status", None),
        IMPACT: ("GET", f"{prefix}/status", None),
    }
    if command not in calls:
        raise ValueError(f"No API call for command: {command}")
    return calls[command]
