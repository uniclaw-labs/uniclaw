"""Structural ordering tests for setup prompt sequences.

Validates that BOTH setup scripts prompt in the correct order:
    1. Vehicle Provider   (first — determines which auth flow to run)
    2. Messaging Channels (before AI, same priority tier)
    3. AI Mode            (last, informational / less critical)

These are line-position tests — no script execution required.
They catch the class of regression fixed in commit c3b37a9 (channels
appearing before vehicle provider because of an accidental reorder).

Parametrized across:
    - install-local.sh  (local deploy mode — cmd_setup)
    - setup.sh          (docker deploy mode — Step 2 SKIP_CONFIG block)
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LOCAL_SCRIPT = REPO_ROOT / "install-local.sh"
DOCKER_SCRIPT = REPO_ROOT / "setup.sh"


# ── Helpers ──────────────────────────────────────────────────────────


def _find_lineno(lines: list[str], pattern: str, start: int = 0) -> int:
    """Return the 0-based index of the first line matching *pattern* at or after *start*."""
    for i in range(start, len(lines)):
        if re.search(pattern, lines[i]):
            return i
    raise AssertionError(f"Pattern not found after line {start}: {pattern!r}")


def _get_function_range(text: str, func_name: str) -> tuple[int, int]:
    """Return (start, end) 0-based line indices for a bash function body.

    Uses brace depth counting.  Works for any function that follows the
    conventional ``name() {\\n  body\\n}`` layout.
    """
    lines = text.splitlines()
    start: int | None = None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(func_name)}\s*\(\)", line):
            start = i
            break
    if start is None:
        raise AssertionError(f"Function '{func_name}' not found")

    depth = 0
    for i in range(start, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth <= 0 and i > start:
            return start, i

    raise AssertionError(f"Closing brace for '{func_name}' not found")


def _get_skip_config_block_range(text: str, func_name: str) -> tuple[int, int]:
    """Return (start, end) 0-based line indices for the ``if [[ -z "$SKIP_CONFIG" ]]``
    block within *func_name*.  Both indices are relative to the full file.
    """
    func_start, func_end = _get_function_range(text, func_name)
    lines = text.splitlines()

    block_start: int | None = None
    for i in range(func_start, func_end + 1):
        if re.search(r'\[\[\s*-z\s*"\$SKIP_CONFIG"\s*\]\]', lines[i]):
            block_start = i
            break

    if block_start is None:
        raise AssertionError(f'[[ -z "$SKIP_CONFIG" ]] block not found inside {func_name}')

    # Find matching fi by counting if/fi nesting
    depth = 0
    for i in range(block_start, func_end + 1):
        stripped = lines[i].strip()
        if re.match(r"\bif\b", stripped) or stripped.endswith("; then") or stripped == "then":
            depth += 1
        if stripped == "fi":
            depth -= 1
            if depth <= 0:
                return block_start, i

    raise AssertionError("Closing fi for SKIP_CONFIG block not found")


# ── Auth completion function ─────────────────────────────────────────


class TestLocalCompleteProviderAuth:
    """Structural tests for _local_complete_provider_auth().

    These guard against the regression where the function never triggered
    POST /auth/login and instead only polled GET /auth/status forever,
    causing OTP providers (Kia, Rivian) to time out silently.
    """

    @pytest.fixture(scope="class")
    def func_lines(self) -> list[str]:
        text = LOCAL_SCRIPT.read_text()
        start, end = _get_function_range(text, "_local_complete_provider_auth")
        return text.splitlines()[start : end + 1]

    def test_calls_auth_login_endpoint(self, func_lines):
        """Must POST to /auth/login to trigger the provider auth flow.

        Without this call the provider stays in the initial unauthenticated
        state forever — otp_pending never becomes true, status times out.
        """
        assert any("/auth/login" in ln for ln in func_lines), (
            "_local_complete_provider_auth must call POST /providers/<slug>/auth/login "
            "to trigger the provider authentication flow.  Without this call, OTP "
            "providers (Kia, Rivian) never transition to otp_pending=true."
        )

    def test_prompts_for_otp_on_otp_pending(self, func_lines):
        """Must prompt the user to enter an OTP code."""
        assert any("OTP sent" in ln or "enter the code" in ln for ln in func_lines), (
            "_local_complete_provider_auth must ask the user to enter an OTP "
            "when otp_pending is true"
        )

    def test_posts_otp_code(self, func_lines):
        """Must POST the entered code to /auth/otp."""
        assert any("/auth/otp" in ln for ln in func_lines), (
            "_local_complete_provider_auth must POST the OTP code to /auth/otp"
        )

    def test_uses_vehicle_service_url_not_api_url(self, func_lines):
        """Must read VEHICLE_SERVICE_URL (as set by cmd_setup), not the
        non-existent VEHICLE_API_URL, so the api_url resolves correctly.
        """
        assert any("VEHICLE_SERVICE_URL" in ln for ln in func_lines), (
            "_local_complete_provider_auth must use VEHICLE_SERVICE_URL to "
            "build the API base URL — VEHICLE_API_URL is never set in .env"
        )

    def test_decrypts_encrypted_token(self, func_lines):
        """Decryption must be delegated to _decrypt_api_token (not inlined).

        After step 4 of cmd_setup, VEHICLE_API_TOKEN is encrypted.  The function
        must call _decrypt_api_token so the helper (not each call site) handles
        the encrypted form.  Without this delegation, api_token would be empty,
        all curl calls would return 401, and the OTP prompt would never appear.
        """
        assert any("_decrypt_api_token" in ln for ln in func_lines), (
            "_local_complete_provider_auth must call _decrypt_api_token to handle "
            "VEHICLE_API_TOKEN_ENCRYPTED (the encrypted form stored after step 4). "
            "The decryption logic must live in the helper, not be inlined here."
        )

    def test_decrypt_helper_exists(self):
        """The _decrypt_api_token helper must exist and handle the encrypted form."""
        text = LOCAL_SCRIPT.read_text()
        start, end = _get_function_range(text, "_decrypt_api_token")
        func_lines = text.splitlines()[start : end + 1]
        assert any("VEHICLE_API_TOKEN_ENCRYPTED" in ln for ln in func_lines), (
            "_decrypt_api_token must handle the VEHICLE_API_TOKEN_ENCRYPTED env var"
        )

    def test_called_from_cmd_setup(self):
        """cmd_setup must call _local_complete_provider_auth after starting services."""
        text = LOCAL_SCRIPT.read_text()
        start, end = _get_function_range(text, "cmd_setup")
        cmd_lines = text.splitlines()[start : end + 1]
        assert any("_local_complete_provider_auth" in ln for ln in cmd_lines), (
            "cmd_setup must call _local_complete_provider_auth after services start"
        )


# ── Local installer (install-local.sh) ──────────────────────────────


class TestLocalInstallSetupOrder:
    """Verify prompt order in install-local.sh cmd_setup() is:
    provider → channels → AI mode.

    Any reordering of these sections will cause at least one test to fail,
    making it impossible to accidentally regress the ordering again.
    """

    @pytest.fixture(scope="class")
    def block_lines(self) -> list[str]:
        text = LOCAL_SCRIPT.read_text()
        start, end = _get_skip_config_block_range(text, "cmd_setup")
        return text.splitlines()[start : end + 1]

    # ── Ordering: provider before channels ─────────────────────────

    def test_provider_call_before_channels_call(self, block_lines):
        prov = _find_lineno(block_lines, r"_local_configure_provider")
        chan = _find_lineno(block_lines, r"_local_configure_channels")
        assert prov < chan, (
            f"_local_configure_provider (offset {prov}) must appear BEFORE "
            f"_local_configure_channels (offset {chan}) inside cmd_setup()"
        )

    # ── Ordering: channels before AI mode ──────────────────────────

    def test_channels_call_before_ai_mode_section(self, block_lines):
        chan = _find_lineno(block_lines, r"_local_configure_channels")
        ai = _find_lineno(block_lines, r"AI Provider|AI_MODE=|AI mode")
        assert chan < ai, (
            f"_local_configure_channels (offset {chan}) must appear BEFORE "
            f"AI mode section (offset {ai}) inside cmd_setup()"
        )

    # ── Transitivity: provider before AI ───────────────────────────

    def test_provider_call_before_ai_mode_section(self, block_lines):
        prov = _find_lineno(block_lines, r"_local_configure_provider")
        ai = _find_lineno(block_lines, r"AI Provider|AI_MODE=|AI mode")
        assert prov < ai, (
            f"_local_configure_provider (offset {prov}) must appear BEFORE "
            f"AI mode section (offset {ai}) inside cmd_setup()"
        )

    # ── Completeness: all three sections must exist ─────────────────

    def test_provider_section_present(self, block_lines):
        assert any(re.search(r"_local_configure_provider", ln) for ln in block_lines), (
            "_local_configure_provider call not found inside SKIP_CONFIG block"
        )

    def test_channels_section_present(self, block_lines):
        assert any(re.search(r"_local_configure_channels", ln) for ln in block_lines), (
            "_local_configure_channels call not found inside SKIP_CONFIG block"
        )

    def test_ai_mode_section_present(self, block_lines):
        assert any(re.search(r"AI Provider|AI_MODE=", ln) for ln in block_lines), (
            "AI mode configuration not found inside SKIP_CONFIG block"
        )

    # ── Provider slug captured for auth completion ──────────────────

    def test_provider_slug_captured_from_configure_call(self, block_lines):
        """The caller must capture the slug so auth completion knows which provider
        was selected — otherwise _local_complete_provider_auth cannot be called
        with the right slug.
        """
        slug_lines = [
            ln for ln in block_lines if "_provider_slug=$(_local_configure_provider" in ln
        ]
        assert slug_lines, "_provider_slug must be assigned the return of _local_configure_provider"

    # ── add-provider path also calls configure ──────────────────────

    def test_cmd_add_provider_calls_configure_provider(self):
        text = LOCAL_SCRIPT.read_text()
        start, end = _get_function_range(text, "cmd_add_provider")
        lines = text.splitlines()[start : end + 1]
        assert any("_local_configure_provider" in ln for ln in lines), (
            "cmd_add_provider must call _local_configure_provider"
        )


# ── Docker setup (setup.sh) ──────────────────────────────────────────


class TestDockerSetupFlowOrder:
    """Verify prompt order in setup.sh Step 2 SKIP_CONFIG block is:
    provider → channels → AI mode.
    """

    @pytest.fixture(scope="class")
    def block_lines(self) -> list[str]:
        text = DOCKER_SCRIPT.read_text()
        lines = text.splitlines()

        # Find the Step 2 SKIP_CONFIG block
        start: int | None = None
        for i, line in enumerate(lines):
            if re.search(r'\[\[\s*-z\s*"\$SKIP_CONFIG"\s*\]\]', line):
                start = i
                break
        if start is None:
            pytest.skip("SKIP_CONFIG block not found in setup.sh")

        depth = 0
        end = start
        for i in range(start, len(lines)):
            stripped = lines[i].strip()
            if re.match(r"\bif\b", stripped) or stripped.endswith("; then") or stripped == "then":
                depth += 1
            if stripped == "fi":
                depth -= 1
                if depth <= 0:
                    end = i
                    break

        return lines[start : end + 1]

    def test_provider_selection_before_channels(self, block_lines):
        prov = _find_lineno(block_lines, r"_select_provider\b")
        chan = _find_lineno(block_lines, r"_select_channels_with_oauth\b")
        assert prov < chan, (
            f"_select_provider (offset {prov}) must precede "
            f"_select_channels_with_oauth (offset {chan})"
        )

    def test_provider_selection_before_ai_mode(self, block_lines):
        prov = _find_lineno(block_lines, r"_select_provider\b")
        ai = _find_lineno(block_lines, r"── AI mode|AI_MODE_CHOICE|AI mode")
        assert prov < ai, (
            f"_select_provider (offset {prov}) must precede AI mode section (offset {ai})"
        )

    def test_channels_after_provider_not_inverted(self, block_lines):
        """Regression guard: channel selection must not come before provider."""
        try:
            chan = _find_lineno(block_lines, r"_select_channels_with_oauth\b")
            prov = _find_lineno(block_lines, r"_select_provider\b")
        except AssertionError as e:
            pytest.skip(f"Could not locate both sections: {e}")
        assert chan > prov, "Channel selection must come AFTER provider selection"

    def test_channels_before_ai_mode(self, block_lines):
        """Desired order: provider → channels → AI mode (mirrors local install)."""
        chan = _find_lineno(block_lines, r"_select_channels_with_oauth\b")
        ai = _find_lineno(block_lines, r"── AI mode|AI_MODE_CHOICE|AI mode")
        assert chan < ai, (
            f"_select_channels_with_oauth (offset {chan}) must precede "
            f"AI mode section (offset {ai}) — currently AI appears before channels"
        )

    def test_select_provider_function_exists(self):
        text = DOCKER_SCRIPT.read_text()
        assert "_select_provider()" in text, "_select_provider() function not found"

    def test_select_channels_function_exists(self):
        text = DOCKER_SCRIPT.read_text()
        assert "_select_channels_with_oauth()" in text, (
            "_select_channels_with_oauth() function not found"
        )


# ── Cross-script consistency ─────────────────────────────────────────


class TestCrossScriptConsistency:
    """Both scripts must use the same conceptual ordering so UX is consistent
    regardless of deploy mode.
    """

    @pytest.mark.parametrize(
        "script,provider_pattern,channel_pattern,ai_pattern",
        [
            (
                LOCAL_SCRIPT,
                r"_local_configure_provider",
                r"_local_configure_channels",
                r"AI Provider|AI_MODE=",
            ),
            (
                DOCKER_SCRIPT,
                r"_select_provider\b",
                r"_select_channels_with_oauth\b",
                r"── AI mode|AI_MODE_CHOICE",
            ),
        ],
        ids=["local", "docker"],
    )
    def test_provider_first_in_config_section(
        self, script, provider_pattern, channel_pattern, ai_pattern
    ):
        """Provider must appear first in the config section for both scripts."""
        text = script.read_text()
        lines = text.splitlines()

        # Find the SKIP_CONFIG block
        block_start = next(
            (
                i
                for i, ln in enumerate(lines)
                if re.search(r'\[\[\s*-z\s*"\$SKIP_CONFIG"\s*\]\]', ln)
            ),
            None,
        )
        if block_start is None:
            pytest.skip(f"SKIP_CONFIG block not found in {script.name}")

        # Work with lines from the block onwards (don't need exact end)
        block = lines[block_start : block_start + 300]

        try:
            prov_line = _find_lineno(block, provider_pattern)
            chan_line = _find_lineno(block, channel_pattern)
        except AssertionError as e:
            pytest.skip(f"Could not locate pattern in {script.name}: {e}")

        assert prov_line < chan_line, (
            f"{script.name}: provider selection (offset {prov_line}) must come "
            f"before channel selection (offset {chan_line})"
        )
