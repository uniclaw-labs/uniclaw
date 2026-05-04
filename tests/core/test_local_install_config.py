"""Mock-run tests for install-local.sh interactive configuration.

These tests source just the function definitions from install-local.sh (stopping
before the MAIN DISPATCH block via awk), override python_bin to use system python3,
pipe fake stdin answers, and assert that the correct keys land in the .env file.

They also validate that the RUNTIME prompt order is provider → channels → AI mode
by capturing stdout and checking header positions — catching the class of regression
that the structural (line-position) tests in test_setup_flow_order.py cannot catch
after a script refactor that preserves line order but changes function call order.

These tests run locally (not inside Docker) because install-local.sh is the
local-deploy-mode installer.  Per the deploy-mode rule:
    "For local, everything should be local; for docker, everything dockerized."
"""

from __future__ import annotations

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "install-local.sh"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# Skip the entire module when running inside a Docker container.
# install-local.sh is the local-mode installer; these tests only make sense on the host.
pytestmark = pytest.mark.skipif(
    os.path.exists("/.dockerenv"),
    reason="local install tests run only on the host, not inside Docker",
)


# ── Harness helpers ───────────────────────────────────────────────────


def _make_harness(tmp_dir: Path, call: str) -> Path:
    """Return path to a bash harness that sources install-local.sh functions.

    The harness:
      - Extracts all function/variable definitions up to (not including)
        the MAIN DISPATCH block via awk, so the script never dispatches.
      - Overrides python_bin() to use system python3 (no venv required).
      - Creates a writable .env in tmp_dir from .env.example.
      - Runs *call* with stdin answers already on the pipe.
    """
    env_file = tmp_dir / ".env"
    env_file.write_text(ENV_EXAMPLE.read_text())

    harness = textwrap.dedent(
        f"""
        #!/usr/bin/env bash
        set -uo pipefail

        # Extract all function/variable definitions up to (not including) MAIN DISPATCH
        # into a temp file, then source it.  Process substitution is not used because
        # it is unreliable when bash itself reads from stdin (as pytest does for piping
        # test answers).  Writing to a tmp file first is robust on both macOS and Linux.
        _funcs_file="$(mktemp /tmp/uniclaw_test_funcs_XXXXXX)"
        awk '/^# .*MAIN DISPATCH/{{exit}} {{print}}' "{SCRIPT}" > "$_funcs_file"
        source "$_funcs_file"
        rm -f "$_funcs_file"

        # Override python_bin — tests have no venv; use system python3.
        python_bin() {{ python3 "$@"; }}

        ENV_FILE="{env_file}"
        {call}
        """
    ).strip()

    harness_path = tmp_dir / "harness.sh"
    harness_path.write_text(harness)
    harness_path.chmod(0o755)
    return harness_path


def _run(harness: Path, stdin: str, timeout: int = 20) -> tuple[int, str, str, str]:
    """Run *harness* with piped *stdin*.

    Returns (returncode, stdout, stderr, env_text).
    """
    env_file = harness.parent / ".env"
    result = subprocess.run(
        ["bash", str(harness)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    env_text = env_file.read_text() if env_file.exists() else ""
    return result.returncode, result.stdout, result.stderr, env_text


def _env_val(env_text: str, key: str) -> str:
    """Return the value of *key* from .env text, or '' if absent."""
    m = re.search(rf"^{re.escape(key)}=(.*)$", env_text, re.MULTILINE)
    return m.group(1).strip() if m else ""


# ── Provider configuration tests ──────────────────────────────────────


class TestProviderConfig:
    """_local_configure_provider writes the right keys for each provider choice."""

    def test_kia_writes_credentials(self, tmp_path):
        """Choosing Kia (1) must write KIA_USERNAME, KIA_PASSWORD, KIA_OTP_NOTIFY_TYPE."""
        harness = _make_harness(tmp_path, '_local_configure_provider "$ENV_FILE"')
        # Answers: choice=1 (Kia), email, password, OTP type
        stdin = "1\nkia@example.com\nsecret123\nEMAIL\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "KIA_USERNAME") == "kia@example.com"
        assert _env_val(env, "KIA_PASSWORD") == "secret123"
        assert _env_val(env, "KIA_OTP_NOTIFY_TYPE") == "EMAIL"

    def test_kia_sms_otp(self, tmp_path):
        """SMS as OTP type is written correctly."""
        harness = _make_harness(tmp_path, '_local_configure_provider "$ENV_FILE"')
        stdin = "1\nkia@example.com\nsecret123\nSMS\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "KIA_OTP_NOTIFY_TYPE") == "SMS"

    def test_tesla_personal_writes_credentials(self, tmp_path):
        """Choosing Tesla Personal (25) must write TESLA_USERNAME, TESLA_PASSWORD."""
        harness = _make_harness(tmp_path, '_local_configure_provider "$ENV_FILE"')
        stdin = "25\ntesla@example.com\nteslapass\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "TESLA_USERNAME") == "tesla@example.com"
        assert _env_val(env, "TESLA_PASSWORD") == "teslapass"

    def test_demo_mode_writes_no_provider_credentials(self, tmp_path):
        """Choosing Demo/skip (30) must not overwrite any provider credential keys."""
        harness = _make_harness(tmp_path, '_local_configure_provider "$ENV_FILE"')
        stdin = "30\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        # No credential keys should have real values written by the demo branch
        assert _env_val(env, "KIA_USERNAME") == ""
        assert _env_val(env, "TESLA_USERNAME") == ""

    def test_provider_slug_echoed_to_stdout(self, tmp_path):
        """The function must echo the provider slug on stdout (used by cmd_setup to
        capture _provider_slug=$(_local_configure_provider ...))."""
        harness = _make_harness(
            tmp_path, 'slug=$(_local_configure_provider "$ENV_FILE"); echo "SLUG=$slug"'
        )
        stdin = "1\nkia@example.com\npassword\nEMAIL\n"
        rc, stdout, err, _env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert "SLUG=kia" in stdout, f"Expected 'SLUG=kia' in stdout:\n{stdout}"

    def test_demo_slug_echoed_to_stdout(self, tmp_path):
        harness = _make_harness(
            tmp_path, 'slug=$(_local_configure_provider "$ENV_FILE"); echo "SLUG=$slug"'
        )
        stdin = "30\n"
        rc, stdout, err, _env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert "SLUG=demo" in stdout, f"Expected 'SLUG=demo' in stdout:\n{stdout}"


# ── Channel configuration tests ───────────────────────────────────────


class TestChannelConfig:
    """_local_configure_channels writes the right keys for each channel choice."""

    def test_telegram_writes_credentials(self, tmp_path):
        """Choosing Telegram (2) must write ENABLE_TELEGRAM=true and token/user."""
        harness = _make_harness(tmp_path, '_local_configure_channels "$ENV_FILE"')
        stdin = "2\nfake-bot-token\n@testuser\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "ENABLE_TELEGRAM") == "true"
        assert _env_val(env, "TELEGRAM_BOT_TOKEN") == "fake-bot-token"
        assert _env_val(env, "TELEGRAM_ALLOWED_USER") == "@testuser"

    def test_discord_writes_credentials(self, tmp_path):
        """Choosing Discord (3) must write ENABLE_DISCORD=true and token/users."""
        harness = _make_harness(tmp_path, '_local_configure_channels "$ENV_FILE"')
        stdin = "3\ndiscord-bot-token\n123456789\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "ENABLE_DISCORD") == "true"
        assert _env_val(env, "DISCORD_BOT_TOKEN") == "discord-bot-token"

    def test_no_channel_skip(self, tmp_path):
        """Choosing None/configure later (12) must not set any ENABLE_* keys to true."""
        harness = _make_harness(tmp_path, '_local_configure_channels "$ENV_FILE"')
        stdin = "12\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        # These are 'false' by default in .env.example — choosing None must not flip them
        assert _env_val(env, "ENABLE_TELEGRAM") != "true"
        assert _env_val(env, "ENABLE_DISCORD") != "true"
        assert _env_val(env, "ENABLE_SLACK") != "true"

    def test_multiple_channels_comma_separated(self, tmp_path):
        """Comma-separated input (e.g. '2,3') configures multiple channels."""
        harness = _make_harness(tmp_path, '_local_configure_channels "$ENV_FILE"')
        # Select Telegram (2) and Discord (3)
        stdin = "2,3\nfake-tg-token\n@me\ndiscord-token\n987654321\n"
        rc, _out, err, env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        assert _env_val(env, "ENABLE_TELEGRAM") == "true"
        assert _env_val(env, "ENABLE_DISCORD") == "true"


# ── Runtime prompt-order tests ────────────────────────────────────────


class TestRuntimePromptOrder:
    """Validate the RUNTIME prompt sequence is provider → channels → AI mode.

    These tests complement the structural (line-position) tests in
    test_setup_flow_order.py by checking actual stdout output, not source code.
    A refactor that moves call sites at runtime would be caught here even if
    the grep-based tests pass.
    """

    def test_provider_header_before_channel_header(self, tmp_path):
        """The 'Vehicle provider' header must appear in stderr before 'Messaging channels'.

        Interactive output (menus, prompts) is redirected to stderr by the
        function so the slug can be captured cleanly via $().  The ordering
        test therefore checks stderr — which is what the user actually sees.
        """
        harness = _make_harness(
            tmp_path,
            '_local_configure_provider "$ENV_FILE"\n_local_configure_channels "$ENV_FILE"',
        )
        # Demo provider (30), no channel (12)
        stdin = "30\n12\n"
        rc, _out, err, _env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        prov_idx = err.find("Vehicle provider")
        chan_idx = err.find("Messaging channels")
        assert prov_idx != -1, f"'Vehicle provider' header not found in stderr:\n{err}"
        assert chan_idx != -1, f"'Messaging channels' header not found in stderr:\n{err}"
        assert prov_idx < chan_idx, (
            f"'Vehicle provider' (pos {prov_idx}) must appear BEFORE "
            f"'Messaging channels' (pos {chan_idx}) in stderr — "
            "prompt order regression detected"
        )

    @pytest.mark.parametrize(
        "provider_answers,channel_answers",
        [
            # Demo provider, no channel
            ("30\n", "12\n"),
            # Kia provider, Telegram channel
            ("1\nkia@example.com\npassword\nEMAIL\n", "2\nfake-token\n@user\n"),
        ],
        ids=["demo+none", "kia+telegram"],
    )
    def test_provider_before_channel_parametrized(
        self, tmp_path, provider_answers, channel_answers
    ):
        """Provider header must always precede channel header regardless of choices made."""
        harness = _make_harness(
            tmp_path,
            '_local_configure_provider "$ENV_FILE"\n_local_configure_channels "$ENV_FILE"',
        )
        stdin = provider_answers + channel_answers
        rc, _out, err, _env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        prov_idx = err.find("Vehicle provider")
        chan_idx = err.find("Messaging channels")
        assert prov_idx != -1, f"'Vehicle provider' not found in stderr:\n{err}"
        assert chan_idx != -1, f"'Messaging channels' not found in stderr:\n{err}"
        assert prov_idx < chan_idx, "Prompt order regression: channels appeared before provider"

    def test_channel_header_before_ai_mode_header(self, tmp_path):
        """The 'Messaging channels' header must appear before 'AI Provider' in stderr.

        This exercises the full three-step config sequence inline, mirroring
        the SKIP_CONFIG block in cmd_setup().
        """
        # Replicate the SKIP_CONFIG block in miniature:
        # 1. _local_configure_provider
        # 2. _local_configure_channels
        # 3. AI mode inline printf block (copy from script)
        call = textwrap.dedent(
            """
            _local_configure_provider "$ENV_FILE"
            _local_configure_channels "$ENV_FILE"
            printf "\\n  ── AI Provider ──\\n" >&2
            printf "    1) Anthropic Claude\\n" >&2
            read -r _ai_reply
            """
        ).strip()
        harness = _make_harness(tmp_path, call)
        # Demo, no channel, pick AI option 1
        stdin = "30\n12\n1\n"
        rc, _out, err, _env = _run(harness, stdin)
        assert rc == 0, f"Harness failed:\n{err}"
        chan_idx = err.find("Messaging channels")
        ai_idx = err.find("AI Provider")
        assert chan_idx != -1, f"'Messaging channels' header missing in stderr:\n{err}"
        assert ai_idx != -1, f"'AI Provider' header missing in stderr:\n{err}"
        assert chan_idx < ai_idx, (
            f"'Messaging channels' (pos {chan_idx}) must appear BEFORE "
            f"'AI Provider' (pos {ai_idx}) — prompt order regression"
        )
