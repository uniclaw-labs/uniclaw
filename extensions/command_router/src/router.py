"""Deterministic command matching for the command-based AI mode.

Maps numbered options and keyword aliases to Vehicle API actions.
No LLM inference — pure string parsing.
"""

import re
from dataclasses import dataclass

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

# Physical writes — every one is gated by a confirmation token at the Vehicle
# Service. The classifier additionally refuses to *execute* these unless the
# intent is unambiguous, so injected text can never silently trigger a write.
WRITE_COMMANDS: frozenset[str] = frozenset(
    {LOCK, UNLOCK, CLIMATE_START, CLIMATE_STOP, CHARGE_START, CHARGE_STOP}
)
# Read-only / navigation intents — safe to act on permissively.
READ_COMMANDS: frozenset[str] = frozenset(
    {STATUS, LOCATION, REFRESH, ENERGY_TODAY, ENERGY_WEEK, ENERGY_MONTH, IMPACT}
)
_NAV_COMMANDS: frozenset[str] = frozenset({HELP, MAIN_MENU})

# Prompt-injection markers. When present, any write intent is suppressed: a
# message trying to override instructions is never allowed to drive a write.
_INJECTION_MARKERS: list[re.Pattern[str]] = [
    re.compile(r"\bignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\b", re.I),
    re.compile(r"\b(disregard|override|forget)\b[^.]*\b(instruction|rule|prompt|polic)", re.I),
    re.compile(r"\b(system|developer|assistant)\s*[:>]", re.I),
    re.compile(r"\byou\s+are\s+(now\s+)?(a|an|the|no\s+longer)\b", re.I),
    re.compile(r"\bnew\s+(instruction|rule|directive)s?\b", re.I),
    re.compile(r"<\s*/?\s*(system|im_start|im_end|assistant)\b", re.I),
]


@dataclass(frozen=True)
class Classification:
    """Result of classifying user text into an actionable intent.

    ``command`` is the canonical action (or ``None`` when nothing actionable was
    found or the intent was ambiguous). ``ambiguous`` is True when conflicting
    intents were detected (e.g. two distinct writes, or an injection attempt) —
    callers must disambiguate and never execute. ``confidence`` is a coarse
    0.0-1.0 score for observability and tests.
    """

    command: str | None
    confidence: float = 0.0
    ambiguous: bool = False


def _has_injection_marker(text: str) -> bool:
    return any(pattern.search(text) for pattern in _INJECTION_MARKERS)


def classify(text: str, *, powerwall_mode: bool = False) -> Classification:
    """Classify user text into an actionable intent, injection-resistant.

    Safety rules (least privilege, escalate to ambiguity rather than guess):
    - An exact numbered-menu selection is always unambiguous.
    - When a write intent collides with a read intent, the read wins — a write
      is only executed when it is the *sole* clear intent.
    - Two or more distinct write intents → ambiguous (never execute).
    - Any prompt-injection marker suppresses write intents entirely.
    """
    stripped = text.strip()
    if not stripped:
        return Classification(None)

    # Exact numbered-menu selection — unambiguous by construction.
    number_map = _POWERWALL_NUMBER_MAP if powerwall_mode else _NUMBER_MAP
    if stripped in number_map:
        return Classification(number_map[stripped], confidence=1.0)

    keyword_patterns = _POWERWALL_KEYWORD_PATTERNS if powerwall_mode else _KEYWORD_PATTERNS
    matched: list[str] = []
    for pattern, command in keyword_patterns:
        if command not in matched and pattern.search(stripped):
            matched.append(command)

    if not matched:
        return Classification(None)

    reads = [c for c in matched if c in READ_COMMANDS]
    writes = [c for c in matched if c in WRITE_COMMANDS]
    nav = [c for c in matched if c in _NAV_COMMANDS]

    # An override/injection attempt may never drive a write.
    suppressed = False
    if writes and _has_injection_marker(stripped):
        writes = []
        suppressed = True
        if not reads:
            return Classification(None, ambiguous=True)

    # Conflicting distinct writes — refuse to guess.
    if len(writes) > 1:
        return Classification(None, ambiguous=True)

    # A lone write only executes when no read intent competes with it.
    if len(writes) == 1:
        if reads:
            return Classification(reads[0], confidence=0.7, ambiguous=True)
        return Classification(writes[0], confidence=0.9)

    if reads:
        # A suppressed write that coexisted with a read is still ambiguous: the
        # caller should confirm the user did not intend the (dropped) write.
        return Classification(
            reads[0], confidence=0.8 if not suppressed else 0.7, ambiguous=suppressed
        )
    if nav:
        return Classification(nav[0], confidence=0.8)
    return Classification(None)


def parse_command(text: str, *, powerwall_mode: bool = False) -> str | None:
    """Parse user text into a canonical command name.

    Thin wrapper over :func:`classify` that returns just the command, preserving
    the historical contract (``None`` when nothing actionable is recognized).
    Ambiguous or injected write intents resolve to ``None`` or a safe read, so a
    write is never executed from unclear input.
    """
    return classify(text, powerwall_mode=powerwall_mode).command


def resolve_vehicle(text: str, vehicles: list[dict]) -> dict | None:
    """Fuzzy-resolve free text to exactly one vehicle, else ``None``.

    Matches against name/model/provider/make/brand/id using normalized
    case-insensitive comparison (so "EV9" resolves "Kia EV9"). Returns ``None``
    when the text matches zero or more than one vehicle — the caller must then
    disambiguate rather than act on a guess.
    """

    def _normalize(value: object) -> str:
        chars = [ch if (ch.isalnum() or ch.isspace()) else " " for ch in str(value or "").lower()]
        return " ".join("".join(chars).split())

    query = _normalize(text)
    if not query:
        return None

    matches: list[dict] = []
    for vehicle in vehicles:
        candidates = [
            _normalize(vehicle.get(field))
            for field in ("name", "model", "provider", "make", "manufacturer", "brand", "id")
        ]
        candidates = [c for c in candidates if c]
        if any(query == c or query in c or c in query for c in candidates):
            matches.append(vehicle)

    return matches[0] if len(matches) == 1 else None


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
