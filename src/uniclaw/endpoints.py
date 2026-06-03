"""Centralized resolution of service and channel endpoint URLs.

Single source of truth for every URL the UniClaw service layer talks to. Values
resolve from the environment with safe defaults so the service, validators, and
setup-time tooling all share one implementation. Callers ask by name rather than
reading scattered environment variables or embedding literals.

The functions accept an optional ``env`` mapping (defaulting to ``os.environ``)
so they work identically at import time, request time, and inside readiness
checks that are handed an explicit environment snapshot.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

DEFAULT_VEHICLE_SERVICE_HOST = "127.0.0.1"
DEFAULT_VEHICLE_SERVICE_PORT = "8100"
DEFAULT_COMMAND_ROUTER_URL = "http://command-router:8200"
DEFAULT_PUBLIC_URL = "http://localhost:8100"

# Messaging API bases for channels the service layer calls directly. Overridable
# (per channel) for self-hosted gateways and for pointing tests at a local mock.
_CHANNEL_API_DEFAULTS: dict[str, str] = {
    "telegram": "https://api.telegram.org",
    "slack": "https://slack.com/api",
    "discord": "https://discord.com/api",
    "whatsapp": "https://graph.facebook.com/v18.0",
}


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return env if env is not None else os.environ


def vehicle_service_url(env: Mapping[str, str] | None = None) -> str:
    """Resolve the base URL of the core vehicle service.

    Honours an explicit ``VEHICLE_SERVICE_URL`` (or legacy ``VEHICLE_API_URL``);
    otherwise derives ``http://<host>:<port>`` from the host/port env vars.
    """
    e = _env(env)
    explicit = (e.get("VEHICLE_SERVICE_URL") or e.get("VEHICLE_API_URL") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    host = (e.get("VEHICLE_SERVICE_HOST") or DEFAULT_VEHICLE_SERVICE_HOST).strip()
    port = (e.get("VEHICLE_SERVICE_PORT") or DEFAULT_VEHICLE_SERVICE_PORT).strip()
    return f"http://{host}:{port}"


def command_router_url(env: Mapping[str, str] | None = None) -> str:
    """Resolve the base URL of the command-router extension."""
    e = _env(env)
    return (e.get("COMMAND_ROUTER_URL") or DEFAULT_COMMAND_ROUTER_URL).strip().rstrip("/")


def public_url(env: Mapping[str, str] | None = None) -> str:
    """Resolve the externally reachable base URL (OAuth redirects, WebAuthn RP)."""
    e = _env(env)
    return (e.get("UNICLAW_PUBLIC_URL") or DEFAULT_PUBLIC_URL).strip().rstrip("/")


def channel_api_base(channel: str, env: Mapping[str, str] | None = None) -> str:
    """Resolve the messaging API base for a channel.

    A ``<CHANNEL>_API_BASE`` env var overrides the built-in default. Raises
    ``ValueError`` for an unknown channel so typos fail loudly rather than
    silently hitting the wrong host.
    """
    key = channel.lower()
    if key not in _CHANNEL_API_DEFAULTS:
        raise ValueError(f"Unknown channel: {channel!r}")
    e = _env(env)
    override = (e.get(f"{channel.upper()}_API_BASE") or "").strip()
    return (override or _CHANNEL_API_DEFAULTS[key]).rstrip("/")
