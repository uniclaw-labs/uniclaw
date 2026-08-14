"""Centralized resolution and enforcement of mutual TLS (mTLS) for internal
service-to-service traffic.

Single source of truth for the mTLS contract shared by the vehicle service
(server side) and the Python extensions that call it (client side). All settings
resolve from the environment so the runtime service, the Docker entrypoint, and
the tests share one implementation.

Deployment policy (decision D3 in the security plan):

* **Docker mode** (``UNICLAW_DEPLOY_MODE=docker``): mTLS is **enabled by
  default**. The vehicle service requires a client certificate for every
  inbound connection. Operators can disable it with ``UNICLAW_MTLS=0``.
* **Local / bare-metal mode** (the default): mTLS is **off by default** so
  existing single-host installs keep working. Operators opt in with
  ``UNICLAW_MTLS=1``.

The certificate material is generated and mounted by ``docker compose`` (see
``scripts/gen_mtls_certs.sh`` and the ``mtls-init`` service). This module never
creates certificates; it only resolves their paths and fails fast when mTLS is
enabled but the expected files are absent.
"""

from __future__ import annotations

import os
import ssl
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEPLOY_MODE_VAR = "UNICLAW_DEPLOY_MODE"
ENABLE_VAR = "UNICLAW_MTLS"
DIR_VAR = "UNICLAW_MTLS_DIR"

SERVER_CERT_VAR = "UNICLAW_MTLS_SERVER_CERT"
SERVER_KEY_VAR = "UNICLAW_MTLS_SERVER_KEY"
CA_CERT_VAR = "UNICLAW_MTLS_CA_CERT"
CLIENT_CERT_VAR = "UNICLAW_MTLS_CLIENT_CERT"
CLIENT_KEY_VAR = "UNICLAW_MTLS_CLIENT_KEY"

_DOCKER_DEFAULT_DIR = "/app/secrets/mtls"
_LOCAL_DEFAULT_DIR = "secrets/mtls"

_SERVER_CERT_NAME = "server.crt"
_SERVER_KEY_NAME = "server.key"
_CA_CERT_NAME = "ca.crt"
_CLIENT_CERT_NAME = "client.crt"
_CLIENT_KEY_NAME = "client.key"

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


class MTLSError(Exception):
    """Raised when mTLS is enabled but its certificate material is missing."""


@dataclass(frozen=True)
class MTLSConfig:
    """Resolved mTLS settings for one process.

    ``enabled`` reflects the deployment policy and any explicit override. The
    path attributes are always populated (so callers can report what they
    expected) but are only required to exist when ``enabled`` is true.
    """

    enabled: bool
    deploy_mode: str
    server_cert: Path
    server_key: Path
    ca_cert: Path
    client_cert: Path
    client_key: Path


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return env if env is not None else os.environ


def _resolve_enabled(deploy_mode: str, raw: str) -> bool:
    """Apply the deploy-mode default and any explicit ``UNICLAW_MTLS`` override."""
    value = raw.strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    # Unset / unrecognised: fall back to the deploy-mode default.
    return deploy_mode == "docker"


def resolve_mtls_config(env: Mapping[str, str] | None = None) -> MTLSConfig:
    """Resolve the mTLS configuration from the environment.

    Honours ``UNICLAW_DEPLOY_MODE`` for the default (Docker on, local off),
    ``UNICLAW_MTLS`` for an explicit override, ``UNICLAW_MTLS_DIR`` for the
    certificate directory, and per-file overrides for non-standard layouts.
    """
    e = _env(env)
    deploy_mode = (e.get(DEPLOY_MODE_VAR) or "local").strip().lower()
    enabled = _resolve_enabled(deploy_mode, e.get(ENABLE_VAR, ""))

    default_dir = _DOCKER_DEFAULT_DIR if deploy_mode == "docker" else _LOCAL_DEFAULT_DIR
    base = Path((e.get(DIR_VAR) or default_dir).strip())

    def _path(var: str, name: str) -> Path:
        override = (e.get(var) or "").strip()
        return Path(override) if override else base / name

    return MTLSConfig(
        enabled=enabled,
        deploy_mode=deploy_mode,
        server_cert=_path(SERVER_CERT_VAR, _SERVER_CERT_NAME),
        server_key=_path(SERVER_KEY_VAR, _SERVER_KEY_NAME),
        ca_cert=_path(CA_CERT_VAR, _CA_CERT_NAME),
        client_cert=_path(CLIENT_CERT_VAR, _CLIENT_CERT_NAME),
        client_key=_path(CLIENT_KEY_VAR, _CLIENT_KEY_NAME),
    )


def _require(paths: list[tuple[str, Path]]) -> None:
    missing = [f"{label} ({path})" for label, path in paths if not path.is_file()]
    if missing:
        raise MTLSError(
            "mTLS is enabled but required certificate files are missing: "
            + ", ".join(missing)
            + ". Run scripts/gen_mtls_certs.sh (the compose 'mtls-init' service does "
            "this automatically) or set UNICLAW_MTLS=0 to disable."
        )


def verify_server_ready(config: MTLSConfig) -> None:
    """Fail fast if the server cannot present its identity / verify clients."""
    if not config.enabled:
        return
    _require(
        [
            ("server certificate", config.server_cert),
            ("server key", config.server_key),
            ("CA certificate", config.ca_cert),
        ]
    )


def verify_client_ready(config: MTLSConfig) -> None:
    """Fail fast if a client cannot present its certificate / trust the server."""
    if not config.enabled:
        return
    _require(
        [
            ("client certificate", config.client_cert),
            ("client key", config.client_key),
            ("CA certificate", config.ca_cert),
        ]
    )


def uvicorn_ssl_args(config: MTLSConfig) -> list[str]:
    """Build the uvicorn CLI flags that enable mTLS on the listening socket.

    Returns an empty list when mTLS is disabled so the caller can splice the
    result straight into the ``uvicorn`` argv unconditionally.
    """
    if not config.enabled:
        return []
    return [
        "--ssl-certfile",
        str(config.server_cert),
        "--ssl-keyfile",
        str(config.server_key),
        "--ssl-ca-certs",
        str(config.ca_cert),
        "--ssl-cert-reqs",
        str(int(ssl.CERT_REQUIRED)),
    ]


def httpx_client_kwargs(config: MTLSConfig) -> dict[str, object]:
    """Build the ``httpx.Client`` keyword arguments for presenting a client cert.

    Returns an empty mapping when mTLS is disabled so callers can pass
    ``**httpx_client_kwargs(cfg)`` unconditionally.

    Uses an explicit ``ssl.SSLContext`` rather than passing ``cert=tuple`` and
    ``verify=str`` separately.  On Python 3.12+ / OpenSSL 3.x the tuple+string
    path triggers ``UNEXPECTED_EOF_WHILE_READING`` because httpx builds the
    context internally without loading the client cert before the TLS handshake
    initiates.  Building the context ourselves guarantees the client cert is
    present before the first record is sent.
    """
    if not config.enabled:
        return {}
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(str(config.ca_cert))
    ctx.load_cert_chain(str(config.client_cert), str(config.client_key))
    ctx.check_hostname = False
    return {"verify": ctx}
