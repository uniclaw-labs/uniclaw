"""Tests for the mutual-TLS (mTLS) configuration, guard, and helper layer.

Covers ``uniclaw.mtls`` (deploy-mode defaults, explicit overrides, path
resolution, the fail-fast readiness guard, and the uvicorn/httpx option
builders) plus a structural check that docker-compose.yml and the certificate
tooling are wired together correctly.
"""

from __future__ import annotations

import ssl
from pathlib import Path

import pytest

from uniclaw import mtls

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _write_cert_material(directory: Path) -> dict[str, Path]:
    """Create placeholder cert files so readiness checks see them as present."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name in ("server.crt", "server.key", "ca.crt", "client.crt", "client.key"):
        p = directory / name
        p.write_text("placeholder")
        paths[name] = p
    return paths


def _write_self_signed_material(directory: Path) -> None:
    """Create real self-signed cert material so an SSLContext can load it."""
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    directory.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    for crt_name in ("server.crt", "ca.crt", "client.crt"):
        (directory / crt_name).write_bytes(cert_pem)
    for key_name in ("server.key", "client.key"):
        (directory / key_name).write_bytes(key_pem)


class TestResolveEnabled:
    def test_local_mode_disabled_by_default(self):
        config = mtls.resolve_mtls_config({})
        assert config.enabled is False
        assert config.deploy_mode == "local"

    def test_docker_mode_enabled_by_default(self):
        config = mtls.resolve_mtls_config({"UNICLAW_DEPLOY_MODE": "docker"})
        assert config.enabled is True
        assert config.deploy_mode == "docker"

    def test_local_mode_opt_in(self):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1"})
        assert config.enabled is True

    def test_docker_mode_opt_out(self):
        config = mtls.resolve_mtls_config({"UNICLAW_DEPLOY_MODE": "docker", "UNICLAW_MTLS": "0"})
        assert config.enabled is False

    def test_truthy_and_falsy_words(self):
        assert mtls.resolve_mtls_config({"UNICLAW_MTLS": "true"}).enabled is True
        assert mtls.resolve_mtls_config({"UNICLAW_MTLS": "on"}).enabled is True
        assert mtls.resolve_mtls_config({"UNICLAW_MTLS": "no"}).enabled is False
        assert (
            mtls.resolve_mtls_config(
                {"UNICLAW_DEPLOY_MODE": "docker", "UNICLAW_MTLS": "off"}
            ).enabled
            is False
        )

    def test_unrecognised_value_falls_back_to_mode_default(self):
        assert mtls.resolve_mtls_config({"UNICLAW_MTLS": "maybe"}).enabled is False
        assert (
            mtls.resolve_mtls_config(
                {"UNICLAW_DEPLOY_MODE": "docker", "UNICLAW_MTLS": "maybe"}
            ).enabled
            is True
        )


class TestResolvePaths:
    def test_default_dir_docker(self):
        config = mtls.resolve_mtls_config({"UNICLAW_DEPLOY_MODE": "docker"})
        assert config.server_cert == Path("/app/secrets/mtls/server.crt")
        assert config.ca_cert == Path("/app/secrets/mtls/ca.crt")
        assert config.client_key == Path("/app/secrets/mtls/client.key")

    def test_default_dir_local(self):
        config = mtls.resolve_mtls_config({})
        assert config.server_cert == Path("secrets/mtls/server.crt")

    def test_dir_override(self):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS_DIR": "/custom/certs"})
        assert config.server_cert == Path("/custom/certs/server.crt")
        assert config.client_cert == Path("/custom/certs/client.crt")

    def test_per_file_override(self):
        config = mtls.resolve_mtls_config(
            {
                "UNICLAW_MTLS_SERVER_CERT": "/a/s.crt",
                "UNICLAW_MTLS_CLIENT_KEY": "/b/c.key",
            }
        )
        assert config.server_cert == Path("/a/s.crt")
        assert config.client_key == Path("/b/c.key")
        # Non-overridden paths still come from the default directory.
        assert config.ca_cert == Path("secrets/mtls/ca.crt")


class TestVerifyServerReady:
    def test_noop_when_disabled(self, tmp_path):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS_DIR": str(tmp_path)})
        # Disabled and no files present — must not raise.
        mtls.verify_server_ready(config)

    def test_passes_when_files_present(self, tmp_path):
        _write_cert_material(tmp_path)
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        mtls.verify_server_ready(config)

    def test_raises_when_files_missing(self, tmp_path):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        with pytest.raises(mtls.MTLSError) as exc:
            mtls.verify_server_ready(config)
        assert "server certificate" in str(exc.value)


class TestVerifyClientReady:
    def test_passes_when_files_present(self, tmp_path):
        _write_cert_material(tmp_path)
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        mtls.verify_client_ready(config)

    def test_raises_when_client_cert_missing(self, tmp_path):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        with pytest.raises(mtls.MTLSError) as exc:
            mtls.verify_client_ready(config)
        assert "client certificate" in str(exc.value)


class TestUvicornSslArgs:
    def test_empty_when_disabled(self):
        config = mtls.resolve_mtls_config({})
        assert mtls.uvicorn_ssl_args(config) == []

    def test_flags_when_enabled(self, tmp_path):
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        args = mtls.uvicorn_ssl_args(config)
        assert "--ssl-certfile" in args
        assert "--ssl-keyfile" in args
        assert "--ssl-ca-certs" in args
        # mTLS requires a verified client certificate.
        idx = args.index("--ssl-cert-reqs")
        assert args[idx + 1] == str(int(ssl.CERT_REQUIRED))
        assert str(tmp_path / "server.crt") in args


class TestHttpxClientKwargs:
    def test_empty_when_disabled(self):
        config = mtls.resolve_mtls_config({})
        assert mtls.httpx_client_kwargs(config) == {}

    def test_ssl_context_when_enabled(self, tmp_path):
        _write_self_signed_material(tmp_path)
        config = mtls.resolve_mtls_config({"UNICLAW_MTLS": "1", "UNICLAW_MTLS_DIR": str(tmp_path)})
        kwargs = mtls.httpx_client_kwargs(config)
        assert isinstance(kwargs["verify"], ssl.SSLContext)
        assert "cert" not in kwargs


class TestComposeAndTooling:
    """Structural checks: the compose stack and cert tooling are wired up."""

    @staticmethod
    def _compose() -> str:
        return (REPO_ROOT / "docker-compose.yml").read_text()

    def test_cert_generation_script_exists(self):
        script = REPO_ROOT / "scripts" / "gen_mtls_certs.sh"
        assert script.is_file()
        text = script.read_text()
        assert "openssl" in text
        assert "DNS:vehicle-service" in text or "vehicle-service" in text

    def test_stunnel_config_exists(self):
        conf = REPO_ROOT / "zeroclaw" / "stunnel.conf"
        assert conf.is_file()
        text = conf.read_text()
        assert "client = yes" in text
        assert "connect = vehicle-service:8100" in text

    def test_mtls_init_service_present(self):
        content = self._compose()
        assert "mtls-init:" in content
        assert "gen_mtls_certs.sh" in content

    def test_zeroclaw_uses_mtls_proxy(self):
        content = self._compose()
        assert "zeroclaw-mtls-proxy:" in content
        assert "http://zeroclaw-mtls-proxy:8100" in content

    def test_python_clients_enable_mtls(self):
        content = self._compose()
        # The three Python clients reach the service over https with mTLS on.
        assert content.count("https://vehicle-service:8100") >= 3
        assert "UNICLAW_MTLS=1" in content
