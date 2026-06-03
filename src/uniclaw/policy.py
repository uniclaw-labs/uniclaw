"""Policy engine: the single decision point for vehicle-write confirmation gating.

Given an action and request context, the engine decides the *effective* confirmation
policy (``auto`` / ``owner_confirm`` / ``step_up``) and whether a repeat falls inside
an auto-approve window, and it enforces rate limits and a failed-confirmation cooldown.

Every feature is OFF by default (D2): with no configuration the engine returns the
static baseline policy for an action and never rejects. Configured rules only ever
*escalate* (never loosen) the baseline — quiet hours and geofence push toward
``step_up``; auto-approve windows only short-circuit ``owner_confirm`` repeats and
never ``step_up``.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as dtime
from zoneinfo import ZoneInfo

# ── Policy levels, ordered by strictness ──────────────────────────────
POLICY_AUTO = "auto"
POLICY_OWNER_CONFIRM = "owner_confirm"
POLICY_STEP_UP = "step_up"

_POLICY_RANK = {POLICY_AUTO: 0, POLICY_OWNER_CONFIRM: 1, POLICY_STEP_UP: 2}

# ── Baseline policy table (defaults; the engine escalates from here) ──
OWNER_CONFIRM_ACTIONS = {
    "lock": "lock",
    "climate_start": "climate",
    "climate_stop": "climate",
    "charge_start": "charge",
    "charge_stop": "charge",
}
STEP_UP_ACTIONS = {
    "unlock": "unlock",
    "charge_limits": "charge_limits",
}
CONFIRM_ACTIONS = OWNER_CONFIRM_ACTIONS | STEP_UP_ACTIONS


def baseline_policy(action: str) -> str:
    """Return the static baseline policy for an action.

    Raises ``KeyError`` for an action that is not confirm-gated.
    """
    if action in OWNER_CONFIRM_ACTIONS:
        return POLICY_OWNER_CONFIRM
    if action in STEP_UP_ACTIONS:
        return POLICY_STEP_UP
    raise KeyError(action)


def policy_satisfies(provided: str, required: str) -> bool:
    """True when ``provided`` is at least as strict as ``required``.

    A ``step_up`` token satisfies an ``owner_confirm`` requirement (escalation), but
    not the other way around.
    """
    return _POLICY_RANK.get(provided, -1) >= _POLICY_RANK.get(required, 99)


def _escalate(current: str, target: str) -> str:
    return target if _POLICY_RANK[target] > _POLICY_RANK[current] else current


class PolicyRejection(Exception):
    """Raised when the engine refuses an action (rate limit or cooldown)."""

    def __init__(self, detail: str, retry_after: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retry_after = retry_after


@dataclass(frozen=True)
class PolicyDecision:
    """Outcome of evaluating an action against the policy engine."""

    base_policy: str
    effective_policy: str
    auto_approved: bool


def _parse_int(value: str | None, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_float(value: str | None) -> float | None:
    try:
        text = str(value).strip()
        return float(text) if text else None
    except (TypeError, ValueError):
        return None


def _parse_time(value: str | None) -> dtime | None:
    """Parse ``HH:MM`` (24h). Returns None on empty/invalid input (feature off)."""
    if not value or not str(value).strip():
        return None
    try:
        hh, mm = str(value).strip().split(":", 1)
        return dtime(hour=int(hh), minute=int(mm))
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True)
class PolicyConfig:
    """Engine configuration resolved from the environment (all features off by default)."""

    auto_approve_window_seconds: int = 0
    # action -> (max_count, window_seconds)
    rate_limits: dict[str, tuple[int, int]] = field(default_factory=dict)
    quiet_hours_start: dtime | None = None
    quiet_hours_end: dtime | None = None
    quiet_hours_tz: str = "UTC"
    geofence_home_lat: float | None = None
    geofence_home_lon: float | None = None
    geofence_radius_m: float | None = None
    failed_cooldown_threshold: int = 0
    failed_cooldown_window_seconds: int = 0
    failed_cooldown_duration_seconds: int = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> PolicyConfig:
        e = env if env is not None else os.environ
        tz = (e.get("QUIET_HOURS_TZ") or "UTC").strip() or "UTC"
        try:
            ZoneInfo(tz)
        except Exception:
            tz = "UTC"
        return cls(
            auto_approve_window_seconds=max(
                0, _parse_int(e.get("CONFIRM_AUTO_APPROVE_WINDOW_SECONDS"))
            ),
            rate_limits=_parse_rate_limits(e.get("POLICY_RATE_LIMITS_JSON")),
            quiet_hours_start=_parse_time(e.get("QUIET_HOURS_START")),
            quiet_hours_end=_parse_time(e.get("QUIET_HOURS_END")),
            quiet_hours_tz=tz,
            geofence_home_lat=_parse_float(e.get("GEOFENCE_HOME_LAT")),
            geofence_home_lon=_parse_float(e.get("GEOFENCE_HOME_LON")),
            geofence_radius_m=_parse_float(e.get("GEOFENCE_RADIUS_M")),
            failed_cooldown_threshold=max(0, _parse_int(e.get("POLICY_FAILED_COOLDOWN_THRESHOLD"))),
            failed_cooldown_window_seconds=max(
                0, _parse_int(e.get("POLICY_FAILED_COOLDOWN_WINDOW_SECONDS"))
            ),
            failed_cooldown_duration_seconds=max(
                0, _parse_int(e.get("POLICY_FAILED_COOLDOWN_DURATION_SECONDS"))
            ),
        )


def _parse_rate_limits(raw: str | None) -> dict[str, tuple[int, int]]:
    """Parse ``POLICY_RATE_LIMITS_JSON`` into ``{action: (max, window_seconds)}``.

    Expected shape: ``{"unlock": {"max": 3, "window_seconds": 3600}}``. Malformed
    input is ignored so a bad value disables limits rather than breaking startup.
    """
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    limits: dict[str, tuple[int, int]] = {}
    if not isinstance(data, dict):
        return {}
    for action, spec in data.items():
        if not isinstance(spec, dict):
            continue
        max_count = _parse_int(spec.get("max"))
        window = _parse_int(spec.get("window_seconds"))
        if max_count > 0 and window > 0:
            limits[str(action)] = (max_count, window)
    return limits


_Key = tuple[str, str, str]  # (client_id, vehicle_id, action)


@dataclass
class PolicyState:
    """In-memory per-(client, vehicle, action) counters. Process-local, not shared."""

    last_approval: dict[_Key, int] = field(default_factory=dict)
    rate_events: dict[_Key, deque[int]] = field(default_factory=dict)
    failed_events: dict[_Key, deque[int]] = field(default_factory=dict)
    cooldown_until: dict[_Key, int] = field(default_factory=dict)


@dataclass
class PolicyEngine:
    """Evaluates actions against configured policy rules and tracks per-key state."""

    config: PolicyConfig
    state: PolicyState = field(default_factory=PolicyState)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> PolicyEngine:
        return cls(PolicyConfig.from_env(env))

    def evaluate(
        self,
        *,
        client_id: str,
        vehicle_id: str,
        action: str,
        now: int | float | None = None,
        location: tuple[float, float] | None = None,
    ) -> PolicyDecision:
        """Decide the effective policy for an action, enforcing limits and cooldowns.

        Raises ``PolicyRejection`` if the action is rate-limited or in cooldown, and
        ``KeyError`` if the action is not confirm-gated.
        """
        now_i = int(now if now is not None else time.time())
        base = baseline_policy(action)
        key: _Key = (client_id, vehicle_id, action)

        self._enforce_cooldown(key, now_i)
        self._enforce_rate_limit(key, action, now_i)

        effective = base
        if self._in_quiet_hours(now_i):
            effective = _escalate(effective, POLICY_STEP_UP)
        if action == "unlock" and self._outside_geofence(location):
            effective = _escalate(effective, POLICY_STEP_UP)

        auto_approved = False
        if self.config.auto_approve_window_seconds > 0 and effective == POLICY_OWNER_CONFIRM:
            last = self.state.last_approval.get(key, 0)
            if 0 < now_i - last <= self.config.auto_approve_window_seconds:
                auto_approved = True

        return PolicyDecision(
            base_policy=base, effective_policy=effective, auto_approved=auto_approved
        )

    def record_approval(
        self,
        *,
        client_id: str,
        vehicle_id: str,
        action: str,
        now: int | float | None = None,
    ) -> None:
        """Remember a successful approval to seed the auto-approve window."""
        now_i = int(now if now is not None else time.time())
        self.state.last_approval[(client_id, vehicle_id, action)] = now_i

    def record_failed_confirm(
        self,
        *,
        client_id: str,
        vehicle_id: str,
        action: str,
        now: int | float | None = None,
    ) -> None:
        """Count a failed confirmation; lock the action once the threshold is hit."""
        if self.config.failed_cooldown_threshold <= 0:
            return
        now_i = int(now if now is not None else time.time())
        key: _Key = (client_id, vehicle_id, action)
        events = self.state.failed_events.setdefault(key, deque())
        window = self.config.failed_cooldown_window_seconds
        if window > 0:
            _prune_deque(events, now_i - window)
        events.append(now_i)
        if len(events) >= self.config.failed_cooldown_threshold:
            self.state.cooldown_until[key] = now_i + self.config.failed_cooldown_duration_seconds
            events.clear()

    def _enforce_cooldown(self, key: _Key, now: int) -> None:
        until = self.state.cooldown_until.get(key, 0)
        if until > now:
            raise PolicyRejection(
                "Action temporarily locked after repeated failed confirmations",
                retry_after=until - now,
            )
        if until and until <= now:
            self.state.cooldown_until.pop(key, None)

    def _enforce_rate_limit(self, key: _Key, action: str, now: int) -> None:
        limit = self.config.rate_limits.get(action)
        if not limit:
            return
        max_count, window = limit
        events = self.state.rate_events.setdefault(key, deque())
        _prune_deque(events, now - window)
        if len(events) >= max_count:
            retry = int(events[0] + window - now)
            raise PolicyRejection("Rate limit exceeded for action", retry_after=max(1, retry))
        events.append(now)

    def _in_quiet_hours(self, now: int) -> bool:
        start, end = self.config.quiet_hours_start, self.config.quiet_hours_end
        if start is None or end is None:
            return False
        local = datetime.fromtimestamp(now, ZoneInfo(self.config.quiet_hours_tz)).time()
        if start <= end:
            return start <= local < end
        # Window wraps past midnight (e.g. 22:00 → 06:00).
        return local >= start or local < end

    def _outside_geofence(self, location: tuple[float, float] | None) -> bool:
        if location is None:
            return False  # graceful no-op when provider exposes no location
        if (
            self.config.geofence_home_lat is None
            or self.config.geofence_home_lon is None
            or self.config.geofence_radius_m is None
        ):
            return False
        distance = _haversine_m(
            location[0],
            location[1],
            self.config.geofence_home_lat,
            self.config.geofence_home_lon,
        )
        return distance > self.config.geofence_radius_m


def _prune_deque(events: deque[int], cutoff: int) -> None:
    while events and events[0] <= cutoff:
        events.popleft()


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS-84 points in metres."""
    radius = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))
