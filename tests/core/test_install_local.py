"""Tests for install-local.sh — the no-Docker local installer.

Validates syntax, structure, security patterns, and required content
without executing the script.
"""

from __future__ import annotations

import re
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "install-local.sh"


# ── Existence and permissions ────────────────────────────────────────


class TestScriptFile:
    def test_script_exists(self):
        assert SCRIPT.is_file(), "install-local.sh not found in repo root"

    def test_script_is_executable(self):
        mode = SCRIPT.stat().st_mode
        assert mode & stat.S_IXUSR, "install-local.sh is not executable (chmod +x)"

    def test_script_has_correct_shebang(self):
        first_line = SCRIPT.read_text().split("\n")[0]
        assert first_line.startswith("#!/usr/bin/env bash"), (
            f"Expected '#!/usr/bin/env bash' shebang, got: {first_line!r}"
        )


# ── Bash syntax validation ───────────────────────────────────────────


class TestScriptSyntax:
    def test_bash_syntax_check(self):
        result = subprocess.run(
            ["bash", "-n", str(SCRIPT)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"Bash syntax error in install-local.sh:\n{result.stderr}"
        )


# ── Safety and error handling ────────────────────────────────────────


class TestScriptSafety:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_has_set_euo_pipefail(self, text):
        assert "set -euo pipefail" in text

    def test_no_undefined_error_function(self, text):
        """'error' helper is not defined — must use 'die' instead."""
        # Strip comment lines, then look for bare `error "` calls
        non_comment_lines = [
            ln for ln in text.splitlines() if not ln.lstrip().startswith("#")
        ]
        bare_error_calls = [
            ln for ln in non_comment_lines if re.search(r'\berror\s+"', ln)
        ]
        assert bare_error_calls == [], (
            "Found call(s) to undefined 'error' function — use 'die' instead:\n"
            + "\n".join(bare_error_calls)
        )

    def test_die_function_is_defined(self, text):
        assert "die()" in text

    def test_no_hardcoded_secrets(self, text):
        assert re.search(r"sk-ant-api3-[A-Za-z0-9]", text) is None, (
            "Hardcoded Anthropic API key found"
        )
        assert "gAAAAAB" not in text, "Hardcoded Fernet token found"

    def test_secrets_dir_chmod(self, text):
        """Secrets directory must be restricted to owner-only."""
        assert "chmod 700" in text and "SECRETS_DIR" in text

    def test_env_file_chmod_600(self, text):
        """The .env file must be set to owner-readable only immediately after creation."""
        assert "chmod 600 \"$env_file\"" in text

    def test_env_file_chmod_applied_in_both_paths(self, text):
        """chmod 600 must appear at least twice: skip-config path and normal path."""
        assert text.count('chmod 600 "$env_file"') >= 2

    def test_data_logs_run_dirs_chmod_700(self, text):
        """Runtime directories must not be world-readable."""
        assert 'chmod 700 "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR"' in text
    def test_encryption_not_skipped_for_skip_config(self, text):
        """--skip-config must NOT bypass encryption (plaintext secrets must always be encrypted)."""
        # The old bypass checked both SKIP_CONFIG and SKIP_CONFIG_FLAG; that block must be gone
        assert "Skipping (using existing configuration)" not in text, (
            "--skip-config still bypasses encryption; remove the bypass so secrets "
            "are always encrypted regardless of interactive mode"
        )

    def test_encryption_runs_unconditionally_in_step4(self, text):
        """Step 4 must call uniclaw.encrypt without a condition gate."""
        # Find the Step 4 block and verify encrypt runs right after the mkdir/chmod block
        step4_idx = text.index('"Encrypting secrets')
        encrypt_idx = text.index("uniclaw.encrypt", step4_idx)
        # There should be no `if [[ -z` gate between step4 header and the encrypt call
        between = text[step4_idx:encrypt_idx]
        assert 'SKIP_CONFIG' not in between, (
            "Encryption is still gated on SKIP_CONFIG flags"
        )

class TestTokenInputHandling:
    """Verify that all bot/API tokens are collected with silent input (ask_secret)."""

    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_telegram_token_uses_ask_secret(self, text):
        """Telegram bot token must not be echoed to the terminal."""
        assert 'ask_secret "Bot token (from @BotFather)"' in text

    def test_discord_token_uses_ask_secret(self, text):
        # Discord case uses a generic 'Bot token' prompt inside the Discord branch
        assert 'ask_secret "Bot token"' in text

    def test_slack_bot_token_uses_ask_secret(self, text):
        assert 'ask_secret "Bot token (xoxb-...)"' in text

    def test_slack_app_token_uses_ask_secret(self, text):
        assert 'ask_secret "App-level token (xapp-...)"' in text

    def test_no_plain_ask_for_bot_tokens(self, text):
        """There must be no plain `ask` call for any bot token prompt."""
        for bad_pattern in (
            'ask "Bot token (from @BotFather)"',
            'ask "Bot token (xoxb-...)"',
            'ask "App-level token (xapp-...)"',
        ):
            assert bad_pattern not in text, (
                f"Bot token input uses echoing 'ask' instead of silent 'ask_secret': {bad_pattern!r}"
            )


# ── CLI commands ────────────────────────────────────────────────────


class TestCLICommands:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_setup_command_present(self, text):
        assert "cmd_setup" in text

    def test_start_command_present(self, text):
        assert "cmd_start" in text and "--start" in text

    def test_stop_command_present(self, text):
        assert "cmd_stop" in text and "--stop" in text

    def test_restart_command_present(self, text):
        assert "cmd_restart" in text and "--restart" in text

    def test_status_command_present(self, text):
        assert "cmd_status" in text and "--status" in text

    def test_logs_command_present(self, text):
        assert "cmd_logs" in text and "--logs" in text

    def test_uninstall_command_present(self, text):
        assert "cmd_uninstall" in text and "--uninstall" in text

    def test_help_flag_present(self, text):
        assert "--help" in text


# ── CLI flags ────────────────────────────────────────────────────────


class TestCLIFlags:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_dir_flag(self, text):
        assert "--dir" in text

    def test_skip_config_flag(self, text):
        assert "--skip-config" in text

    def test_non_interactive_alias(self, text):
        assert "--non-interactive" in text


# ── Prerequisite checks ──────────────────────────────────────────────


class TestPrerequisiteChecks:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_checks_python(self, text):
        assert "python3" in text
        assert "3.12" in text or "major" in text

    def test_checks_git(self, text):
        assert "has git" in text

    def test_checks_curl_or_wget(self, text):
        assert "has curl" in text
        assert "has wget" in text

    def test_platform_detection(self, text):
        assert "detect_platform" in text
        assert "darwin" in text.lower()
        assert "linux" in text.lower()


# ── Zeroclaw install ─────────────────────────────────────────────────


class TestZeroclawInstall:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_source_build_function(self, text):
        assert "_install_zeroclaw_from_source" in text

    def test_binary_download_function(self, text):
        assert "_install_zeroclaw_binary" in text

    def test_uses_tmp_dir_for_download(self, text):
        """Binary must be downloaded to a temp directory, not directly to bin/."""
        assert "mktemp -d" in text

    def test_binary_chmod_x(self, text):
        """Downloaded/built binary must be made executable."""
        assert 'chmod +x "$BIN_DIR/zeroclaw"' in text

    def test_version_verified_after_install(self, text):
        """Binary is smoke-tested with --version after install."""
        assert '"$BIN_DIR/zeroclaw" --version' in text

    def test_whatsapp_patch_applied(self, text):
        """Source build applies the WhatsApp chat-filter patch."""
        assert "whatsapp_chat_filter.patch" in text


# ── Secret decryption in generated start script ───────────────────────


class TestStartScriptDecryption:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_uses_shlex_quote_not_repr(self, text):
        """Values must be shell-quoted with shlex.quote, not Python repr (!r)."""
        assert "_shlex.quote(plain_val)" in text
        assert "plain_val!r" not in text, (
            "Python repr (!r) is not safe shell quoting — use shlex.quote"
        )

    def test_key_name_validated_before_eval(self, text):
        """Key names must be checked against a safe identifier pattern before eval."""
        assert "_SAFE_KEY" in text
        assert "_SAFE_KEY.match(plain_key)" in text

    def test_safe_key_regex_is_restrictive(self, text):
        """The SAFE_KEY regex must reject names with shell metacharacters."""
        # Extract the pattern from the script
        m = re.search(r"_SAFE_KEY\s*=\s*_re\.compile\(r'([^']+)'\)", text)
        assert m is not None, "_SAFE_KEY regex pattern not found"
        pattern = re.compile(m.group(1))
        # Must accept normal env var names
        assert pattern.match("VEHICLE_API_TOKEN")
        assert pattern.match("MY_VAR_123")
        # Must reject shell injection attempts
        assert not pattern.match("FOO;rm -rf ~")
        assert not pattern.match("A B")
        assert not pattern.match("$(evil)")
        assert not pattern.match("")


# ── Service registration ─────────────────────────────────────────────


class TestServiceRegistration:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_launchd_registration(self, text):
        """macOS launchd plist generation must be present."""
        assert "_register_launchd" in text
        assert "com.uniclaw.local" in text
        assert "LaunchAgents" in text

    def test_systemd_registration(self, text):
        """Linux systemd user service unit generation must be present."""
        assert "_register_systemd" in text
        assert "uniclaw.service" in text
        assert "systemctl --user" in text


# ── Helper scripts ───────────────────────────────────────────────────


class TestHelperScripts:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_write_start_script(self, text):
        assert "_write_start_script" in text

    def test_write_stop_script(self, text):
        assert "_write_stop_script" in text

    def test_write_status_script(self, text):
        assert "_write_status_script" in text

    def test_write_logs_script(self, text):
        assert "_write_logs_script" in text

    def test_write_restart_script(self, text):
        assert "_write_restart_script" in text

    def test_telegram_fallback_copied_from_scripts(self, text):
        """Fallback script is copied from scripts/; not embedded as a heredoc."""
        assert "_write_telegram_fallback_script" in text
        assert 'scripts/telegram_fallback.py' in text

    def test_suppression_monitor_copied_from_scripts(self, text):
        """Suppression monitor is copied from scripts/; not embedded as a heredoc."""
        assert "_write_channel_suppression_monitor_script" in text
        assert 'scripts/channel_suppression_monitor.py' in text


# ── Health checks in start script ────────────────────────────────────


class TestStartScriptHealthCheck:
    @pytest.fixture(scope="class")
    def text(self):
        return SCRIPT.read_text()

    def test_vehicle_service_health_check(self, text):
        """Start script polls /health before launching zeroclaw."""
        assert "http://127.0.0.1:8100/health" in text

    def test_encrypt_step_in_start_script(self, text):
        """bin/start must re-run uniclaw.encrypt before loading .env, mirroring Docker."""
        # Find the heredoc body for the start script
        startscript_idx = text.index("STARTSCRIPT")
        # The encrypt call must be inside the heredoc (before STARTSCRIPT closing delimiter)
        closing_idx = text.index("\nSTARTSCRIPT", startscript_idx + 1)
        body = text[startscript_idx:closing_idx]
        assert "uniclaw.encrypt" in body, (
            "bin/start does not re-run encryption on each start; "
            "newly-added plaintext .env values would never be encrypted"
        )

    def test_encrypt_in_start_script_runs_before_source_env(self, text):
        """Encryption must happen before sourcing .env so the loaded values are already encrypted."""
        startscript_idx = text.index("STARTSCRIPT")
        closing_idx = text.index("\nSTARTSCRIPT", startscript_idx + 1)
        body = text[startscript_idx:closing_idx]
        enc_idx = body.index("uniclaw.encrypt")
        src_idx = body.index('source "$INSTALL_DIR/.env"')
        assert enc_idx < src_idx, (
            "Encryption step must come before 'source .env' in bin/start"
        )

    def test_zeroclaw_pid_file(self, text):
        assert "zeroclaw.pid" in text

    def test_vehicle_service_pid_file(self, text):
        assert "vehicle-service.pid" in text

    def test_telegram_fallback_pid_file(self, text):
        assert "telegram-fallback.pid" in text

    def test_channel_suppression_monitor_pid_file(self, text):
        assert "channel-suppression-monitor.pid" in text
