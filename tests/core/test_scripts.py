"""Tests for shell setup scripts.

Validates syntax, structure, and required patterns in setup.sh
and extension setup scripts without executing them.
"""

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent

SETUP_SCRIPTS = [
    REPO_ROOT / "setup.sh",
    REPO_ROOT / "extensions" / "alexa" / "setup.sh",
    REPO_ROOT / "extensions" / "google_home" / "setup.sh",
]


# ── Existence and permissions ─────────────────────────────────────


class TestScriptFiles:
    """Verify all setup scripts exist and are executable."""

    @pytest.mark.parametrize("script", SETUP_SCRIPTS, ids=lambda p: p.name)
    def test_script_exists(self, script):
        assert script.is_file(), f"{script} does not exist"

    @pytest.mark.parametrize("script", SETUP_SCRIPTS, ids=lambda p: p.name)
    def test_script_is_executable(self, script):
        mode = script.stat().st_mode
        assert mode & stat.S_IXUSR, f"{script} is not executable (chmod +x)"

    @pytest.mark.parametrize("script", SETUP_SCRIPTS, ids=lambda p: p.name)
    def test_script_has_shebang(self, script):
        first_line = script.read_text().split("\n")[0]
        assert first_line.startswith("#!/"), f"{script} missing shebang"
        assert "bash" in first_line, f"{script} shebang should reference bash"


# ── Bash syntax validation ────────────────────────────────────────


class TestScriptSyntax:
    """Verify scripts have valid bash syntax (bash -n)."""

    @pytest.mark.parametrize("script", SETUP_SCRIPTS, ids=lambda p: p.name)
    def test_bash_syntax_check(self, script):
        result = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"Syntax error in {script.name}:\n{result.stderr}"
        )


# ── Main setup.sh structure ──────────────────────────────────────


class TestMainSetupStructure:
    """Verify setup.sh has required safety patterns and structure."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_has_set_euo_pipefail(self, script_text):
        assert "set -euo pipefail" in script_text

    def test_has_tty_reattach(self, script_text):
        """Piped execution (curl | bash) should reattach stdin to tty."""
        assert "/dev/tty" in script_text

    def test_checks_docker_prerequisite(self, script_text):
        assert "has docker" in script_text

    def test_checks_docker_compose(self, script_text):
        assert "docker compose version" in script_text

    def test_checks_git(self, script_text):
        assert "has git" in script_text

    def test_generates_api_token(self, script_text):
        assert "openssl rand" in script_text or "secrets.token" in script_text

    def test_encrypts_credentials(self, script_text):
        assert "encrypt-decrypt" in script_text

    def test_sets_secrets_dir_permissions(self, script_text):
        assert "chmod 700 secrets" in script_text

    def test_all_27_providers_present(self, script_text):
        """Every provider should have a configure function."""
        expected_providers = [
            "kia", "hyundai_kia", "toyota", "honda", "nissan", "mazda",
            "subaru", "bmw", "mercedes", "audi", "volkswagen", "porsche",
            "volvo", "renault", "polestar", "skoda", "seat", "cupra",
            "stellantis", "tesla", "ford", "onstar", "rivian", "lucid",
            "byd", "nio", "xpeng", "jlr",
        ]
        for provider in expected_providers:
            assert f"configure_{provider}()" in script_text, (
                f"Missing configure_{provider}() function"
            )
            assert f"write_{provider}_env()" in script_text, (
                f"Missing write_{provider}_env() function"
            )

    def test_all_12_channels_present(self, script_text):
        """Every messaging channel should have a configure function."""
        expected_channels = [
            "whatsapp", "telegram", "discord", "slack", "matrix",
            "mattermost", "irc", "lark", "email", "webhook",
            "whatsapp_business",
        ]
        for channel in expected_channels:
            assert f"configure_{channel}()" in script_text, (
                f"Missing configure_{channel}() function"
            )

    def test_no_hardcoded_secrets(self, script_text):
        """Setup script must not contain hardcoded secrets."""
        # Should not contain actual Anthropic API keys (sk-ant-api3-... pattern)
        assert re.search(r"sk-ant-api3-[A-Za-z0-9]", script_text) is None
        # Should not contain actual Fernet tokens
        assert "gAAAAAB" not in script_text
        # Password fields should be prompted, not hardcoded
        assert re.search(r'PASSWORD="[^"$]', script_text) is None


# ── Alexa setup.sh structure ──────────────────────────────────────


class TestAlexaSetupStructure:
    """Verify Alexa setup script has required patterns."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "extensions" / "alexa" / "setup.sh").read_text()

    def test_has_set_euo_pipefail(self, script_text):
        assert "set -euo pipefail" in script_text

    def test_checks_docker(self, script_text):
        assert "has docker" in script_text

    def test_checks_env_file(self, script_text):
        assert ".env" in script_text

    def test_checks_api_token(self, script_text):
        assert "VEHICLE_API_TOKEN" in script_text

    def test_checks_port_8443(self, script_text):
        assert "8443" in script_text

    def test_prompts_for_skill_id(self, script_text):
        assert "ALEXA_SKILL_ID" in script_text

    def test_builds_with_profile(self, script_text):
        assert "--profile alexa" in script_text

    def test_verifies_health(self, script_text):
        assert "/health" in script_text

    def test_requires_repo_root(self, script_text):
        """Should check that docker-compose.yml exists (run from repo root)."""
        assert "docker-compose.yml" in script_text

    def test_no_hardcoded_secrets(self, script_text):
        assert "sk-ant-" not in script_text
        assert "gAAAAAB" not in script_text


# ── Google Home setup.sh structure ────────────────────────────────


class TestGoogleHomeSetupStructure:
    """Verify Google Home setup script has required patterns."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "extensions" / "google_home" / "setup.sh").read_text()

    def test_has_set_euo_pipefail(self, script_text):
        assert "set -euo pipefail" in script_text

    def test_checks_docker(self, script_text):
        assert "has docker" in script_text

    def test_checks_env_file(self, script_text):
        assert ".env" in script_text

    def test_checks_api_token(self, script_text):
        assert "VEHICLE_API_TOKEN" in script_text

    def test_checks_port_8444(self, script_text):
        assert "8444" in script_text

    def test_prompts_for_project_id(self, script_text):
        assert "GOOGLE_PROJECT_ID" in script_text

    def test_prompts_for_token(self, script_text):
        assert "GOOGLE_HOME_TOKEN" in script_text

    def test_offers_token_generation(self, script_text):
        """Should offer to generate a random token."""
        assert "openssl rand" in script_text or "secrets.token" in script_text

    def test_builds_with_profile(self, script_text):
        assert "--profile google-home" in script_text

    def test_verifies_health(self, script_text):
        assert "/health" in script_text

    def test_requires_repo_root(self, script_text):
        assert "docker-compose.yml" in script_text

    def test_no_hardcoded_secrets(self, script_text):
        assert "sk-ant-" not in script_text
        assert "gAAAAAB" not in script_text


# ── Entrypoint script ─────────────────────────────────────────────


class TestEntrypointScript:
    """Verify zeroclaw/entrypoint.sh structure."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "zeroclaw" / "entrypoint.sh").read_text()

    def test_has_set_e(self, script_text):
        assert "set -e" in script_text

    def test_uses_envsubst(self, script_text):
        assert "envsubst" in script_text

    def test_substitutes_vehicle_api_token(self, script_text):
        assert "$VEHICLE_API_TOKEN" in script_text

    def test_uses_exec(self, script_text):
        """Final command should use exec to replace the shell process."""
        assert "exec zeroclaw" in script_text

    def test_no_hardcoded_secrets(self, script_text):
        assert "sk-ant-" not in script_text
        assert "gAAAAAB" not in script_text

    def test_all_channels_gated(self, script_text):
        """Every channel append should be behind an ENABLE_ check."""
        channels = [
            "whatsapp", "telegram", "discord", "slack", "mattermost",
            "matrix", "irc", "webhook", "email", "whatsapp_business", "lark",
        ]
        for ch in channels:
            enable_var = f"ENABLE_{ch.upper()}"
            assert enable_var in script_text, (
                f"Missing {enable_var} gate in entrypoint.sh"
            )

    def test_sh_syntax_check(self):
        """Validate syntax with sh -n."""
        script = REPO_ROOT / "zeroclaw" / "entrypoint.sh"
        result = subprocess.run(
            ["sh", "-n", str(script)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"Syntax error in entrypoint.sh:\n{result.stderr}"
        )
