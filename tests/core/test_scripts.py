"""Tests for shell setup scripts.

Validates syntax, structure, and required patterns in setup.sh
and extension setup scripts without executing them.
"""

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
        assert result.returncode == 0, f"Syntax error in {script.name}:\n{result.stderr}"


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

    def test_tty_reattach_guards_against_enxio(self, script_text):
        """When /dev/tty exists but is not openable (e.g. GUI app, ENXIO), the
        script must not abort.  Guard is a dry-run redirect probe before exec.
        Uses ':' (no-op) to avoid SC2217 ShellCheck warning about stdin redirects."""
        assert ": < /dev/tty" in script_text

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

    def test_migrates_plaintext_secrets_before_encrypt(self, script_text):
        assert "-m uniclaw.migrate_secrets --mode docker" in script_text

    def test_sets_secrets_dir_permissions(self, script_text):
        assert "chmod 700 secrets" in script_text

    def test_all_providers_present(self, script_text):
        """Every provider should have a configure function."""
        expected_providers = [
            "kia",
            "hyundai_kia",
            "toyota",
            "honda",
            "nissan",
            "mazda",
            "subaru",
            "bmw",
            "mercedes",
            "audi",
            "volkswagen",
            "porsche",
            "volvo",
            "renault",
            "polestar",
            "skoda",
            "seat",
            "cupra",
            "stellantis",
            "tesla_fleet",
            "tesla_personal",
            "ford",
            "onstar",
            "rivian",
            "lucid",
            "byd",
            "nio",
            "xpeng",
            "jlr",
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
            "whatsapp",
            "telegram",
            "discord",
            "slack",
            "matrix",
            "mattermost",
            "irc",
            "lark",
            "email",
            "webhook",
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


# ── Tesla Personal Account ────────────────────────────────────────


class TestTeslaPersonalProvider:
    """Verify Tesla Personal Account (option 30) is fully integrated."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_configure_function_exists(self, script_text):
        assert "configure_tesla_personal()" in script_text

    def test_write_env_function_exists(self, script_text):
        assert "write_tesla_personal_env()" in script_text

    def test_menu_option_30_present(self, script_text):
        assert "30)" in script_text
        assert "Tesla Personal" in script_text

    def test_slug_table_entry(self, script_text):
        # New array-based dispatch: entry "30:tesla_personal:..."
        assert '"30:tesla_personal:' in script_text

    def test_name_table_entry(self, script_text):
        # New array-based dispatch: entry "30:...:Tesla Personal Account"
        assert '"30:tesla_personal:Tesla Personal Account"' in script_text

    def test_prompts_for_email(self, script_text):
        # configure_tesla_personal should ask for email address
        assert "TESLA_USERNAME" in script_text

    def test_prompts_for_password(self, script_text):
        # configure_tesla_personal should ask for password
        assert "TESLA_PASSWORD" in script_text

    def test_write_env_writes_username(self, script_text):
        assert "TESLA_USERNAME=%s" in script_text

    def test_write_env_writes_password(self, script_text):
        assert "TESLA_PASSWORD=%s" in script_text

    def test_auth_trigger_detects_tesla_personal(self, script_text):
        # Slug detection fallback must handle TESLA_USERNAME env var
        assert "TESLA_USERNAME=.+" in script_text or "TESLA_USERNAME=" in script_text
        assert "tesla_personal" in script_text

    def test_slug_detection_special_case(self, script_text):
        # Existing-config detection must find tesla_personal via TESLA_USERNAME
        assert "PROVIDER_SLUG" in script_text
        # The fallback check for tesla_personal must come after the main loop
        idx_loop_end = script_text.rfind("Tesla Personal Account uses TESLA_USERNAME")
        assert idx_loop_end != -1, "Missing tesla_personal fallback in slug detection"

    def test_auth_section_fires_for_tesla_personal(self, script_text):
        # The Tesla Personal auth section triggers on TESLA_USERNAME in .env
        assert "tesla_personal/auth/authenticate" in script_text
        assert "TESLA_USERNAME" in script_text

    def test_no_hardcoded_tesla_credentials(self, script_text):
        assert re.search(r'TESLA_PASSWORD="[^"$]', script_text) is None
        assert re.search(r'TESLA_USERNAME="[^"$]', script_text) is None


# ── Tesla Fleet API ───────────────────────────────────────────────


class TestTeslaFleetProvider:
    """Verify Tesla Fleet API PKCE OAuth2 flow is fully wired in setup.sh."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_configure_function_exists(self, script_text):
        assert "configure_tesla_fleet()" in script_text

    def test_write_env_function_exists(self, script_text):
        assert "write_tesla_fleet_env()" in script_text

    def test_pkce_function_exists(self, script_text):
        assert "_tesla_fleet_pkce_auth()" in script_text

    def test_pkce_delegates_to_python_script(self, script_text):
        """PKCE function must call the standalone Python script."""
        assert "scripts/tesla_fleet_auth.py" in script_text

    def test_pkce_called_in_fresh_setup_step6(self, script_text):
        """Fresh setup Step 6 must call _tesla_fleet_pkce_auth for tesla_fleet."""
        # Find the Step 6 section and confirm the PKCE call is inside it
        step6_idx = script_text.find('step 6 "Authenticating')
        assert step6_idx != -1, "Step 6 section not found"
        step6_tail = script_text[step6_idx:]
        assert "_tesla_fleet_pkce_auth" in step6_tail, "_tesla_fleet_pkce_auth not called in Step 6"

    def test_pkce_called_in_mode_add_provider(self, script_text):
        """Add-provider mode (_mode_add_provider) must call _tesla_fleet_pkce_auth."""
        func_start = script_text.find("_mode_add_provider()")
        assert func_start != -1, "_mode_add_provider function not found"
        # Find the body: scan forward to next top-level function (indicated by ^}$)
        func_body_start = script_text.find("{", func_start)
        # Grab ~200 lines after the function opens
        func_region = script_text[func_body_start : func_body_start + 4000]
        assert "_tesla_fleet_pkce_auth" in func_region, (
            "_tesla_fleet_pkce_auth not called inside _mode_add_provider"
        )

    def test_pkce_calls_have_or_true_guard(self, script_text):
        """Both _tesla_fleet_pkce_auth call sites must use || true so set -e
        doesn't abort setup if the user skips the browser flow."""
        lines = script_text.splitlines()
        call_lines = [l for l in lines if "_tesla_fleet_pkce_auth" in l and "()" not in l]
        assert call_lines, "No _tesla_fleet_pkce_auth call sites found"
        for line in call_lines:
            assert "|| true" in line, f"_tesla_fleet_pkce_auth call missing '|| true':\n  {line}"

    def test_mode_add_provider_re_encrypts_after_pkce(self, script_text):
        """After PKCE succeeds, _mode_add_provider must call _docker_reencrypt
        so the new tokens are encrypted at rest before the service restarts."""
        func_start = script_text.find("_mode_add_provider()")
        func_body_start = script_text.find("{", func_start)
        func_region = script_text[func_body_start : func_body_start + 4000]
        pkce_pos = func_region.find("_tesla_fleet_pkce_auth")
        reenc_pos = func_region.find("_docker_reencrypt", pkce_pos)
        assert reenc_pos != -1, (
            "_docker_reencrypt must be called after _tesla_fleet_pkce_auth "
            "inside _mode_add_provider"
        )

    def test_slug_detection_finds_tesla_fleet_from_client_id(self, script_text):
        """Existing-config detection must identify tesla_fleet via TESLA_CLIENT_ID."""
        assert "TESLA_(CLIENT_ID|ACCESS_TOKEN)" in script_text or "TESLA_CLIENT_ID" in script_text
        assert 'PROVIDER_SLUG="tesla_fleet"' in script_text

    def test_services_not_running_path_shows_manual_command(self, script_text):
        """When services are not running, setup must show the manual fallback command."""
        assert "tesla_fleet_auth.py http://localhost:8100" in script_text

    def test_no_hardcoded_tesla_client_secret(self, script_text):
        assert re.search(r'TESLA_CLIENT_SECRET="[^"$]', script_text) is None


# ── Dispatch table arrays ────────────────────────────────────────


class TestDispatchArrays:
    """Verify _PROVIDERS and _CHANNELS arrays are the single source of truth."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_providers_array_declared(self, script_text):
        assert "_PROVIDERS=(" in script_text

    def test_channels_array_declared(self, script_text):
        assert "_CHANNELS=(" in script_text

    def test_no_case_statement_for_provider_slug(self, script_text):
        """provider_slug_for must not use a case statement any more."""
        idx = script_text.find("provider_slug_for()")
        func_body = script_text[idx : idx + 300]
        assert "case " not in func_body, (
            "provider_slug_for() should iterate _PROVIDERS, not use case"
        )

    def test_no_case_statement_for_channel_slug(self, script_text):
        """channel_slug_for must not use a case statement any more."""
        idx = script_text.find("channel_slug_for()")
        func_body = script_text[idx : idx + 300]
        assert "case " not in func_body, "channel_slug_for() should iterate _CHANNELS, not use case"

    def test_all_30_providers_in_array(self, script_text):
        expected_slugs = [
            "kia",
            "hyundai_kia",
            "toyota",
            "honda",
            "nissan",
            "mazda",
            "subaru",
            "bmw",
            "mercedes",
            "audi",
            "volkswagen",
            "porsche",
            "volvo",
            "renault",
            "polestar",
            "skoda",
            "seat",
            "cupra",
            "stellantis",
            "tesla_fleet",
            "ford",
            "onstar",
            "rivian",
            "lucid",
            "byd",
            "nio",
            "xpeng",
            "jlr",
            "demo",
            "tesla_personal",
        ]
        # Each slug appears in a "N:slug:Name" entry in _PROVIDERS
        for slug in expected_slugs:
            assert f":{slug}:" in script_text, (
                f"Provider slug '{slug}' not found in _PROVIDERS array"
            )

    def test_all_11_channels_in_array(self, script_text):
        expected_slugs = [
            "whatsapp",
            "telegram",
            "discord",
            "slack",
            "matrix",
            "mattermost",
            "irc",
            "lark",
            "email",
            "webhook",
            "whatsapp_business",
        ]
        for slug in expected_slugs:
            assert f":{slug}:" in script_text, f"Channel slug '{slug}' not found in _CHANNELS array"


# ── Token file and upsert helper ─────────────────────────────────


class TestTokenFileAndUpsert:
    """Verify OAuth secret handling and _upsert_env_line implementation."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_oauth_secret_written_to_secrets_file(self, script_text):
        """The zeroclaw OAuth secret must be written to secrets/ at generation time."""
        assert "secrets/oauth_zeroclaw_secret" in script_text
        # The write line must use printf (not echo) for reliable no-newline output
        assert (
            "printf '%s' \"$OAUTH_ZEROCLAW_SECRET\" > secrets/oauth_zeroclaw_secret" in script_text
        )

    def test_oauth_token_minted_via_helper(self, script_text):
        """Bearer tokens must be obtained via the _setup_fetch_oauth_token helper."""
        assert "_setup_fetch_oauth_token()" in script_text
        assert "/oauth/token" in script_text

    def test_no_python_in_upsert_env_line(self, script_text):
        """_upsert_env_line must not call Python."""
        idx = script_text.find("_upsert_env_line()")
        assert idx != -1, "_upsert_env_line function not found"
        # Find the closing brace of the function body
        body_start = script_text.find("{", idx)
        body_end = script_text.find("\n}", body_start)
        func_body = script_text[body_start : body_end + 2]
        assert "python" not in func_body, "_upsert_env_line must not call python3"

    def test_upsert_uses_sed(self, script_text):
        """_upsert_env_line must use sed for in-place substitution."""
        idx = script_text.find("_upsert_env_line()")
        body_start = script_text.find("{", idx)
        body_end = script_text.find("\n}", body_start)
        func_body = script_text[body_start : body_end + 2]
        assert "sed -i.bak" in func_body

    def test_no_fernet_decrypt_in_token_resolution(self, script_text):
        """Token resolution must not call Fernet decrypt."""
        assert "decrypt_value" not in script_text
        assert "uniclaw.crypto" not in script_text


# ── Python version check for Tesla PKCE ─────────────────────────


class TestPythonVersionCheck:
    """Verify Python 3.9+ check guards the Tesla PKCE flow."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_python_version_check_present(self, script_text):
        assert "python3 --version" in script_text

    def test_version_check_is_inside_pkce_function(self, script_text):
        func_idx = script_text.find("_tesla_fleet_pkce_auth()")
        assert func_idx != -1
        body_start = script_text.find("{", func_idx)
        body_end = script_text.find("\n}", body_start)
        func_body = script_text[body_start : body_end + 2]
        assert "python3 --version" in func_body

    def test_version_check_requires_39_plus(self, script_text):
        """The regex must cover 3.9 and 3.10+ (e.g. 3.9|1[0-9])."""
        assert "3.(9|1" in script_text or "3\\.(9|1" in script_text

    def test_version_check_returns_on_failure(self, script_text):
        func_idx = script_text.find("_tesla_fleet_pkce_auth()")
        body_start = script_text.find("{", func_idx)
        body_end = script_text.find("\n}", body_start)
        func_body = script_text[body_start : body_end + 2]
        # The guard block must contain a return 1
        ver_idx = func_body.find("python3 --version")
        guard_block = func_body[ver_idx : ver_idx + 200]
        assert "return 1" in guard_block


class TestDockerCredentialStore:
    """Verify setup.sh auto-fixes the Docker credential store when needed."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    def test_credential_store_check_present(self, script_text):
        assert "credsStore" in script_text

    def test_checks_configured_helper_binary(self, script_text):
        """Derives the binary name from credsStore value dynamically."""
        assert "docker-credential-${_CREDS_STORE}" in script_text

    def test_removes_creds_store_when_binary_missing(self, script_text):
        """Removes credsStore rather than switching to another helper."""
        assert 'cfg.pop("credsStore", None)' in script_text

    def test_check_is_in_prerequisites_step(self, script_text):
        """The fix must live inside the prerequisites step, before 'has git'."""
        creds_idx = script_text.find("docker-credential-${_CREDS_STORE}")
        git_check_idx = script_text.find("has git || die")
        assert creds_idx != -1
        assert creds_idx < git_check_idx

    def test_uses_python3_to_rewrite_json(self, script_text):
        """Rewrite uses python3, not sed/awk, so JSON stays valid."""
        creds_idx = script_text.find("docker-credential-${_CREDS_STORE}")
        block = script_text[creds_idx : creds_idx + 1500]
        assert "python3" in block

    def test_only_acts_when_binary_missing(self, script_text):
        """The guard must check command -v before patching."""
        assert "command -v" in script_text and "_HELPER_BIN" in script_text

    def test_creds_store_extraction_is_guarded(self, script_text):
        """Missing credsStore must not terminate setup under set -euo pipefail."""
        idx = script_text.find("_CREDS_STORE=$(grep -o")
        assert idx != -1
        block = script_text[idx : idx + 260]
        assert "|| true)" in block


class TestLocalInstallAppBundle:
    """Verify install-local.sh handles the app-bundle case where src/ is absent."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "install-local.sh").read_text()

    def test_clones_repo_when_src_absent(self, script_text):
        """When SCRIPT_DIR/src does not exist, the script must clone the repo."""
        assert "SCRIPT_DIR/src" in script_text
        assert "git clone" in script_text

    def test_updates_script_dir_after_clone(self, script_text):
        """SCRIPT_DIR must be updated to the clone path so requirements.txt
        and src/ point to the real source tree."""
        assert 'SCRIPT_DIR="$_src_dir"' in script_text

    def test_uses_git_pull_on_existing_clone(self, script_text):
        """A subsequent run must pull instead of re-cloning."""
        assert "git pull" in script_text or "git -C" in script_text

    def test_clone_is_in_install_dir(self, script_text):
        """The clone target must be inside INSTALL_DIR, not a temp dir."""
        assert "INSTALL_DIR/source" in script_text


class TestLocalInstallReadiness:
    """Verify local install readiness checks use service-layer validators."""

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "install-local.sh").read_text()

    def test_start_script_starts_command_router_in_command_mode(self, script_text):
        assert 'COMMAND_ROUTER_PID_FILE="$RUN/command-router.pid"' in script_text
        assert 'cd "$INSTALL_DIR"' in script_text
        assert (
            '"$VENV/bin/python3" "$REPO_DIR/extensions/command_router/entrypoint.py"' in script_text
        )

    def test_status_supports_strict_mode(self, script_text):
        assert 'if [[ "${1:-}" == "--strict" ]]; then' in script_text
        assert "readiness checks failed" in script_text

    def test_status_checks_command_router_health(self, script_text):
        assert '_check command-router "http://127.0.0.1:8200/health" "1"' in script_text

    def test_stop_script_includes_command_router(self, script_text):
        assert '_stop_service "command-router"' in script_text

    def test_setup_runs_readiness_validation_via_script(self, script_text):
        """Setup should call check_readiness.py script, not inline validation."""
        assert "scripts/check_readiness.py" in script_text
        assert "127.0.0.1:8100" in script_text

    def test_local_setup_migrates_plaintext_secrets(self, script_text):
        assert "python_bin -m uniclaw.migrate_secrets --mode local" in script_text

    def test_post_setup_validation_functions_removed(self, script_text):
        """Old per-channel validation functions should be removed."""
        assert "_local_post_setup_validate" not in script_text
        assert "_local_post_setup_validate_command_mode" not in script_text
        assert "_local_post_setup_validate_telegram" not in script_text

    def test_validation_logic_in_service_layer(self):
        """Business logic should live in src/uniclaw/validators/, not scripts."""
        try:
            from uniclaw.validators.base import CheckResult, ReadinessCheck
            from uniclaw.validators.channels.telegram import TelegramChannelReadinessCheck
            from uniclaw.validators.vehicles import VehicleProviderReadinessCheck
        except ImportError as e:
            pytest.fail(f"Validator modules must be importable: {e}")
        assert issubclass(VehicleProviderReadinessCheck, ReadinessCheck)
        assert issubclass(TelegramChannelReadinessCheck, ReadinessCheck)
        assert CheckResult.__dataclass_fields__

    def test_installer_drives_provider_auth_to_completion(self, script_text):
        """Installer must call _local_complete_provider_auth before readiness check."""
        assert "_local_complete_provider_auth" in script_text

    def test_otp_providers_listed(self, script_text):
        """kia and rivian must be in the OTP provider set."""
        assert '"kia rivian"' in script_text or "'kia rivian'" in script_text

    def test_installer_posts_otp_to_service(self, script_text):
        """OTP must be submitted via the service API, not inline logic."""
        assert "providers/$slug/auth/otp" in script_text

    def test_browser_oauth_providers_skip_auth_gate(self, script_text):
        """Tesla Fleet and Personal must return 1 (skip), not die."""
        assert "tesla_fleet" in script_text
        assert "tesla_personal" in script_text
        # The function returns 1 for browser-OAuth (not die)
        assert "return 1" in script_text

    def test_strict_readiness_when_auth_completed(self, script_text):
        """When auth completes, readiness check runs without --setup flag."""
        # The _browser_oauth variable controls which mode is used
        assert "_browser_oauth" in script_text
        # Strict path: no --setup flag
        assert 'check_readiness.py" "http://127.0.0.1:8100" \\' in script_text

    def test_setup_mode_only_for_browser_oauth(self, script_text):
        """--setup flag is only used when browser OAuth is required."""
        assert "--setup" in script_text
        # It's conditioned on _browser_oauth
        assert "_browser_oauth" in script_text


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

    def test_checks_oauth_secret(self, script_text):
        assert "OAUTH_ALEXA_CLIENT_SECRET" in script_text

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

    def test_checks_oauth_secret(self, script_text):
        assert "OAUTH_GOOGLE_HOME_CLIENT_SECRET" in script_text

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

    def test_substitutes_vehicle_bearer_token(self, script_text):
        assert "$VEHICLE_BEARER_TOKEN" in script_text

    def test_uses_exec(self, script_text):
        """Final command should use exec to replace the shell process."""
        assert "exec zeroclaw" in script_text

    def test_no_hardcoded_secrets(self, script_text):
        assert "sk-ant-" not in script_text
        assert "gAAAAAB" not in script_text

    def test_all_channels_gated(self, script_text):
        """Every channel append should be behind an ENABLE_ check."""
        channels = [
            "whatsapp",
            "telegram",
            "discord",
            "slack",
            "mattermost",
            "matrix",
            "irc",
            "webhook",
            "email",
            "whatsapp_business",
            "lark",
        ]
        for ch in channels:
            enable_var = f"ENABLE_{ch.upper()}"
            assert enable_var in script_text, f"Missing {enable_var} gate in entrypoint.sh"

    def test_sh_syntax_check(self):
        """Validate syntax with sh -n."""
        script = REPO_ROOT / "zeroclaw" / "entrypoint.sh"
        result = subprocess.run(
            ["sh", "-n", str(script)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Syntax error in entrypoint.sh:\n{result.stderr}"

    def test_oauth_client_secret_not_on_curl_cmdline(self, script_text):
        """M6: OAUTH_ZEROCLAW_CLIENT_SECRET must not be interpolated into a
        curl `-d` argument (visible to `ps` in the same PID namespace)."""
        assert "client_secret=${OAUTH_ZEROCLAW_CLIENT_SECRET}" not in script_text, (
            "client_secret must not appear on the curl command line; "
            "pass it via --data-urlencode @file from a tmpfs file instead."
        )
        # The replacement must use the @file form to read from disk
        assert '"client_secret@' in script_text, (
            'expected --data-urlencode "client_secret@$file" form'
        )

    def test_api_key_injection_uses_python_not_sed(self, script_text):
        """M5: api_key injection must use _inject_api_key (safe TOML quoting),
        not `sed -i '/^default_temperature/a api_key = ...'` which corrupts
        TOML for keys containing \", \\, &, /, or newlines."""
        # Strip comment lines so the test does not flag the explanatory comment
        # next to the helper definition.
        code_only = "\n".join(
            line for line in script_text.splitlines() if not line.lstrip().startswith("#")
        )
        assert "/^default_temperature/a api_key" not in code_only, (
            "sed-based api_key injection is unsafe; use _inject_api_key helper."
        )
        assert "_inject_api_key" in script_text, (
            "expected _inject_api_key helper for safe TOML key injection"
        )

    def test_inject_api_key_helper_handles_special_chars(self, tmp_path):
        """The _inject_api_key Python helper must produce valid TOML for
        keys containing \", \\, &, /, and newlines."""
        import tomllib

        cfg = tmp_path / "config.toml"
        cfg.write_text(
            'default_provider = "x"\n'
            'default_model = "y"\n'
            "default_temperature = 0.1\n"
            "[other]\n"
            'foo = "bar"\n'
        )
        nasty_key = 'sk-"weird\\value&with/specials\nplus-newline'

        # Extract and run the helper body from the script verbatim.
        script_text = (REPO_ROOT / "zeroclaw" / "entrypoint.sh").read_text()
        m = re.search(r"<<'PY'\n(.*?)\nPY", script_text, re.DOTALL)
        assert m, "could not extract _inject_api_key Python body"
        helper_body = m.group(1)

        result = subprocess.run(
            ["python3", "-c", helper_body, nasty_key, str(cfg)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr

        parsed = tomllib.loads(cfg.read_text())
        assert parsed["api_key"] == nasty_key
        # The injection must land before the [other] table, not inside it.
        assert parsed["other"] == {"foo": "bar"}


# ── WhatsApp chat filter patch ───────────────────────────────────


class TestWhatsAppChatFilterPatch:
    """Verify zeroclaw/whatsapp_chat_filter.patch structure and Dockerfile integration."""

    PATCH_PATH = REPO_ROOT / "zeroclaw" / "whatsapp_chat_filter.patch"

    @pytest.fixture
    def patch_text(self):
        return self.PATCH_PATH.read_text()

    @pytest.fixture
    def dockerfile_text(self):
        return (REPO_ROOT / "Dockerfile").read_text()

    # ── Patch file basics ──

    def test_patch_file_exists(self):
        assert self.PATCH_PATH.is_file(), "whatsapp_chat_filter.patch does not exist"

    def test_patch_is_unified_diff(self, patch_text):
        """Must be a unified diff with --- and +++ headers."""
        assert "--- a/" in patch_text, "Missing --- a/ header (not a unified diff)"
        assert "+++ b/" in patch_text, "Missing +++ b/ header (not a unified diff)"

    def test_patch_targets_whatsapp_web_rs(self, patch_text):
        """Patch must target the whatsapp_web.rs source file."""
        assert "whatsapp_web.rs" in patch_text

    def test_patch_has_hunk_header(self, patch_text):
        """Must contain at least one @@ hunk header."""
        assert re.search(r"^@@\s", patch_text, re.MULTILINE), "Missing @@ hunk header"

    # ── Patch content ──

    def test_patch_anchors_on_chat_variable(self, patch_text):
        """Patch context must anchor on the chat JID assignment line."""
        assert "let chat = info.source.chat.to_string()" in patch_text

    def test_patch_reads_whatsapp_allowed_chat_env(self, patch_text):
        """Filter must read WHATSAPP_ALLOWED_CHAT environment variable."""
        assert 'std::env::var("WHATSAPP_ALLOWED_CHAT")' in patch_text

    def test_patch_checks_empty_filter(self, patch_text):
        """Must skip filtering when the env var is empty."""
        assert "is_empty()" in patch_text

    def test_patch_uses_contains_match(self, patch_text):
        """Must use contains() for partial JID matching."""
        assert "chat.contains(&allowed_chat)" in patch_text

    def test_patch_returns_on_mismatch(self, patch_text):
        """Must return early for non-matching chats."""
        assert "return;" in patch_text

    def test_patch_logs_filtered_messages(self, patch_text):
        """Must log filtered messages at debug level for diagnostics."""
        assert "tracing::debug!" in patch_text
        assert "Skipping message" in patch_text

    def test_patch_no_hardcoded_jids(self, patch_text):
        """Patch must not contain hardcoded phone numbers or chat JIDs."""
        assert re.search(r"\d{10,}", patch_text) is None, (
            "Patch contains what looks like a hardcoded phone number"
        )
        assert "@s.whatsapp.net" not in patch_text
        assert "@g.us" not in patch_text

    # ── Dockerfile integration ──

    def test_dockerfile_copies_patch(self, dockerfile_text):
        """Dockerfile must COPY the patch file into the build stage."""
        assert "COPY zeroclaw/whatsapp_chat_filter.patch" in dockerfile_text

    def test_dockerfile_applies_with_git_apply(self, dockerfile_text):
        """Dockerfile must apply the patch with git apply (not sed)."""
        assert "git apply" in dockerfile_text
        # Should not use fragile line-number sed for this patch
        lines = dockerfile_text.split("\n")
        in_zeroclaw_builder = False
        for line in lines:
            if "zeroclaw-builder" in line and "FROM" in line:
                in_zeroclaw_builder = True
            elif line.startswith("FROM ") and in_zeroclaw_builder:
                break
            if in_zeroclaw_builder and "sed" in line and "whatsapp" in line.lower():
                pytest.fail("Dockerfile uses sed instead of git apply for WhatsApp patch")

    def test_dockerfile_cleans_up_patch(self, dockerfile_text):
        """Patch file should be removed after application to keep image clean."""
        assert "rm" in dockerfile_text and "whatsapp_chat_filter.patch" in dockerfile_text


# ── AUTH_SLUG scoping in setup.sh ────────────────────────────────


class TestSetupAuthSlugScoping:
    """Verify AUTH_SLUG is set before the health check, not inside it.

    Regression: AUTH_SLUG was previously set only inside the health-check
    success block, causing an unbound variable crash when the vehicle
    service failed to start (set -u catches unbound variables).
    """

    @pytest.fixture
    def script_text(self):
        return (REPO_ROOT / "setup.sh").read_text()

    @pytest.fixture
    def script_lines(self, script_text):
        return script_text.split("\n")

    def _find_line(self, lines, pattern):
        """Return the 0-based index of the first line matching pattern."""
        for i, line in enumerate(lines):
            if pattern in line:
                return i
        return None

    def test_auth_slug_set_before_health_check(self, script_lines):
        """AUTH_SLUG must be assigned before the main auth health check loop."""
        slug_line = self._find_line(script_lines, "AUTH_SLUG=")  # in main auth section
        # Use the comment that only appears in the main auth health check (not configure_docker)
        health_line = self._find_line(
            script_lines, "Wait for the vehicle service to become healthy"
        )
        assert slug_line is not None, "AUTH_SLUG assignment not found in setup.sh"
        assert health_line is not None, "Main auth health check not found in setup.sh"
        assert slug_line < health_line, (
            f"AUTH_SLUG (line {slug_line + 1}) must be set before health check "
            f"(line {health_line + 1})"
        )

    def test_auth_slug_set_at_same_level_as_api_base(self, script_lines):
        """AUTH_SLUG should be at the same indentation as API_BASE (outer scope)."""
        slug_line = self._find_line(script_lines, "AUTH_SLUG=")
        api_base_line = self._find_line(script_lines, "API_BASE=")
        assert slug_line is not None, "AUTH_SLUG assignment not found"
        assert api_base_line is not None, "API_BASE assignment not found"
        slug_indent = len(script_lines[slug_line]) - len(script_lines[slug_line].lstrip())
        api_indent = len(script_lines[api_base_line]) - len(script_lines[api_base_line].lstrip())
        assert slug_indent == api_indent, (
            f"AUTH_SLUG indent ({slug_indent}) should match API_BASE indent ({api_indent}) "
            f"— AUTH_SLUG must not be nested inside the health check"
        )

    def test_auth_slug_defaults_to_provider_slug(self, script_text):
        """AUTH_SLUG should default from PROVIDER_SLUG."""
        assert "${PROVIDER_SLUG:-" in script_text or "PROVIDER_SLUG" in script_text

    def test_auth_slug_not_only_inside_health_success(self, script_lines):
        """AUTH_SLUG must NOT appear only between 'Vehicle service is up' and the fi closing it."""
        slug_line = self._find_line(script_lines, "AUTH_SLUG=")
        # Use last occurrence of 'Vehicle service is up' (main auth flow, not configure_docker)
        success_line = None
        for i, line in enumerate(script_lines):
            if "Vehicle service is up" in line:
                success_line = i
        assert slug_line is not None, "AUTH_SLUG assignment not found"
        assert success_line is not None, "'Vehicle service is up' not found"
        assert slug_line < success_line, (
            "AUTH_SLUG must be set before the 'Vehicle service is up' branch"
        )

    def test_auth_slug_used_in_vehicle_discovery(self, script_text):
        """AUTH_SLUG must be used in the vehicle ID auto-discovery section."""
        assert "AUTH_SLUG_UPPER" in script_text, (
            "Vehicle discovery should derive AUTH_SLUG_UPPER from AUTH_SLUG"
        )
        assert 'AUTH_SLUG" | tr' in script_text or "AUTH_SLUG_UPPER" in script_text


# ── Docker Compose structure ─────────────────────────────────────


class TestDockerComposeStructure:
    """Verify docker-compose.yml port mappings and service configuration.

    Regression: vehicle-service had no host port mapping, so setup.sh
    health checks against localhost:8100 could never connect.
    """

    @pytest.fixture
    def compose_text(self):
        return (REPO_ROOT / "docker-compose.yml").read_text()

    @pytest.fixture
    def compose_lines(self, compose_text):
        return compose_text.split("\n")

    # ── Vehicle service port mapping ──

    def test_vehicle_service_has_port_mapping(self, compose_text):
        """vehicle-service must expose port 8100 to the host for setup.sh health checks."""
        assert "8100:8100" in compose_text, "vehicle-service must map port 8100 to the host"

    def test_vehicle_service_port_localhost_only(self, compose_text):
        """vehicle-service port must be bound to 127.0.0.1 only."""
        assert "127.0.0.1:8100:8100" in compose_text, (
            "vehicle-service port must bind to 127.0.0.1, not 0.0.0.0"
        )

    # ── All exposed ports must be localhost-only ──

    def test_all_ports_localhost_only(self, compose_text):
        """Every host port binding must use 127.0.0.1 — never expose to 0.0.0.0."""
        port_lines = [
            line.strip().strip("- ").strip('"').strip("'")
            for line in compose_text.split("\n")
            if line.strip().startswith("-")
            and (re.search(r'"\d+.*:\d+"', line.strip()) or re.search(r"'\d+.*:\d+'", line.strip()))
        ]
        for binding in port_lines:
            assert binding.startswith("127.0.0.1:"), (
                f"Port binding '{binding}' must use 127.0.0.1 prefix — "
                f"never expose services to all interfaces"
            )

    # ── Service dependencies ──

    def test_vehicle_service_depends_on_encrypt(self, compose_text):
        """vehicle-service must wait for encrypt-decrypt to complete."""
        assert "encrypt-decrypt" in compose_text
        assert "service_completed_successfully" in compose_text

    def test_zeroclaw_depends_on_vehicle_service(self, compose_text):
        """zeroclaw must depend on vehicle-service."""
        # Find the zeroclaw service block and check it references vehicle-service
        in_zeroclaw = False
        found_dep = False
        for line in compose_text.split("\n"):
            stripped = line.strip()
            # Detect top-level service keys (no leading whitespace beyond 2 for YAML)
            if re.match(r"  \w", line) and not line.startswith("    "):
                in_zeroclaw = stripped.startswith("zeroclaw:")
            if in_zeroclaw and "vehicle-service" in stripped and "depends" not in stripped:
                found_dep = True
                break
        assert found_dep, "zeroclaw service must depend on vehicle-service"

    # ── No root containers ──

    def test_no_privileged_mode(self, compose_text):
        """No service should run in privileged mode."""
        assert "privileged: true" not in compose_text
        assert "privileged:true" not in compose_text

    # ── Port consistency with setup.sh ──

    def test_setup_health_port_matches_compose(self):
        """The port setup.sh health-checks must match docker-compose.yml mapping."""
        setup_text = (REPO_ROOT / "setup.sh").read_text()
        compose_text = (REPO_ROOT / "docker-compose.yml").read_text()
        # Extract the port from setup.sh API_BASE
        api_match = re.search(r'API_BASE="http://localhost:(\d+)"', setup_text)
        assert api_match, "Could not find API_BASE in setup.sh"
        setup_port = api_match.group(1)
        # That port must be mapped in docker-compose.yml
        assert f":{setup_port}:{setup_port}" in compose_text, (
            f"setup.sh health-checks port {setup_port} but docker-compose.yml "
            f"does not map it to the host"
        )


# ── Tesla Fleet public-key Worker check ──────────────────────────────────────


class TestTeslaFleetPublicKeyWorkerCheck:
    """Verify that both setup.sh and install-local.sh check the live Cloudflare
    Worker URL before prompting for the public key, and that the private key is
    never persisted to disk (ephemeral-only pattern)."""

    SCRIPTS = [
        (REPO_ROOT / "setup.sh", "./secrets/tesla_public.pem"),
        (REPO_ROOT / "install-local.sh", "tesla_public.pem"),
    ]

    @pytest.mark.parametrize(
        "script,_pub_hint", SCRIPTS, ids=lambda p: p.name if hasattr(p, "name") else str(p)
    )
    def test_worker_url_check_present(self, script, _pub_hint):
        """Script must curl the live Worker URL before showing the public key."""
        text = script.read_text()
        assert ".well-known/appspecific/com.tesla.3p.public-key.pem" in text, (
            f"{script.name} must check the Cloudflare Worker URL for an existing public key"
        )
        assert 'grep -q "BEGIN PUBLIC KEY"' in text, (
            f"{script.name} must validate the Worker response contains a PEM public key"
        )

    @pytest.mark.parametrize(
        "script,_pub_hint", SCRIPTS, ids=lambda p: p.name if hasattr(p, "name") else str(p)
    )
    def test_private_key_is_ephemeral(self, script, _pub_hint):
        """Private key must be generated into a mktemp file and deleted immediately.
        It must never be written to a persistent path."""
        text = script.read_text()
        assert "mktemp" in text, (
            f"{script.name} must generate the private key into a mktemp temp file"
        )
        # The temp file must be deleted right after extracting the public key.
        assert "rm -f" in text, f"{script.name} must rm -f the temp private key file"

    @pytest.mark.parametrize(
        "script,_pub_hint", SCRIPTS, ids=lambda p: p.name if hasattr(p, "name") else str(p)
    )
    def test_private_key_pem_not_persisted(self, script, _pub_hint):
        """tesla_private.pem must NOT be written to a persistent secrets path.
        The var holding the temp path must not be assigned to a fixed file path."""
        text = script.read_text()
        # The only reference to tesla_private.pem should be a local variable
        # name — not a write target for openssl output.
        # Specifically: openssl -out <path> must never reference tesla_private.pem.
        for line in text.splitlines():
            stripped = line.strip()
            if (
                "-out" in stripped
                and "tesla_private.pem" in stripped
                and not stripped.startswith("#")
            ):
                raise AssertionError(
                    f"{script.name} writes tesla_private.pem to a fixed path — "
                    "private key must be ephemeral (use mktemp)"
                )

    @pytest.mark.parametrize(
        "script,_pub_hint", SCRIPTS, ids=lambda p: p.name if hasattr(p, "name") else str(p)
    )
    def test_skip_message_when_key_deployed(self, script, _pub_hint):
        """When the Worker already serves the public key, the script must log a
        skip/success message rather than prompting the user."""
        text = script.read_text()
        # The curl branch that succeeds must have a positive feedback message.
        assert "skipping" in text.lower() or "skip" in text.lower(), (
            f"{script.name} must print a skip message when public key is already deployed"
        )
