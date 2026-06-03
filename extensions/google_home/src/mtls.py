"""Local mTLS client helper for the Google Home extension.

Mirrors the environment contract defined by ``uniclaw.mtls``. This extension
ships as a standalone image that does not vendor the ``uniclaw`` package, so the
small client-side reader is duplicated here intentionally rather than coupling
the build to the core service. Keep the variable names in sync with
``src/uniclaw/mtls.py``.
"""

from __future__ import annotations

import os
import ssl
from collections.abc import Mapping
from pathlib import Path

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


def _enabled(env: Mapping[str, str]) -> bool:
    raw = (env.get("UNICLAW_MTLS") or "").strip().lower()
    if raw in _TRUTHY:
        return True
    if raw in _FALSY:
        return False
    return (env.get("UNICLAW_DEPLOY_MODE") or "local").strip().lower() == "docker"


def ssl_context(env: Mapping[str, str] | None = None) -> ssl.SSLContext | None:
    """Return an SSLContext presenting the client cert for mTLS, or ``None``.

    ``None`` when mTLS is disabled so callers can pass ``ssl=ssl_context()`` to
    aiohttp requests unconditionally (aiohttp treats ``None`` as its default).
    """
    e = env if env is not None else os.environ
    if not _enabled(e):
        return None
    deploy_mode = (e.get("UNICLAW_DEPLOY_MODE") or "local").strip().lower()
    default_dir = "/app/secrets/mtls" if deploy_mode == "docker" else "secrets/mtls"
    base = Path(e.get("UNICLAW_MTLS_DIR") or default_dir)
    cert = e.get("UNICLAW_MTLS_CLIENT_CERT") or str(base / "client.crt")
    key = e.get("UNICLAW_MTLS_CLIENT_KEY") or str(base / "client.key")
    ca = e.get("UNICLAW_MTLS_CA_CERT") or str(base / "ca.crt")
    ctx = ssl.create_default_context(cafile=ca)
    ctx.load_cert_chain(certfile=cert, keyfile=key)
    return ctx
