#!/usr/bin/env bash
#
# UniClaw — Native (no-Docker) installer and process manager
#
# Sets up the entire stack in a target directory without root access:
#   - Python virtualenv + all dependencies
#   - ZeroClaw binary (built from source if Rust is present, otherwise
#     downloaded from the latest GitHub release)
#   - Secrets encryption
#   - Helper scripts: bin/start  bin/stop  bin/status  bin/logs
#   - Optional: systemd user service (Linux) or launchd agent (macOS)
#
# Usage:
#   ./install-local.sh [--dir <path>] [--skip-config]
#   ./install-local.sh --dir ~/uniclaw-workspace     # install to custom dir
#   ./install-local.sh --start   [--dir <path>]        # start services
#   ./install-local.sh --stop    [--dir <path>]        # stop services
#   ./install-local.sh --restart [--dir <path>]        # restart services
#   ./install-local.sh --status  [--dir <path>]        # show status + health
#   ./install-local.sh --logs    [--dir <path>]        # tail logs
#   ./install-local.sh --uninstall [--dir <path>]      # remove generated files
#
# --dir <path>       Where to install venv/bin/data/logs (default: repo root)
# --skip-config      Skip interactive .env questions (for Mac App / CI use)
#
# Requirements: Python >= 3.12, git, curl or wget
# Optional:     Rust (cargo) to build ZeroClaw from source with the
#               WhatsApp chat-filter patch applied
#
# ShellCheck: ANSI color variables in printf format strings are
# intentional and safe (escape sequences only, never user input).
# shellcheck disable=SC2059

set -euo pipefail

# ── Source directory (repo root — never changes) ─────────────────────
# SCRIPT_DIR = where install-local.sh lives = the uniclaw repo root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

REPO_URL="https://github.com/uniclaw-labs/uniclaw.git"
ZEROCLAW_REPO="https://github.com/zeroclaw-labs/zeroclaw.git"
ZEROCLAW_RELEASES="https://api.github.com/repos/zeroclaw-labs/zeroclaw/releases/latest"

# ── Pre-parse --dir and --skip-config before the command dispatch ─────
INSTALL_DIR=""        # target install location; defaults to SCRIPT_DIR below
SKIP_CONFIG_FLAG=""   # set to 1 when --skip-config is present
CMD_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir|-d)
      shift
      [[ $# -gt 0 ]] || { printf "  ✗ --dir requires a path argument\n" >&2; exit 1; }
      INSTALL_DIR="$(mkdir -p "$1" && cd "$1" && pwd)"
      shift
      ;;
    --skip-config|--non-interactive)
      SKIP_CONFIG_FLAG=1
      shift
      ;;
    *)
      CMD_ARGS+=("$1")
      shift
      ;;
  esac
done

# Default install location = repo root (backward-compatible behaviour)
INSTALL_DIR="${INSTALL_DIR:-$SCRIPT_DIR}"

# ── Install-dir derived paths ─────────────────────────────────────────
VENV_DIR="$INSTALL_DIR/venv"
BIN_DIR="$INSTALL_DIR/bin"
DATA_DIR="$INSTALL_DIR/data"
LOGS_DIR="$INSTALL_DIR/logs"
RUN_DIR="$INSTALL_DIR/run"
SECRETS_DIR="$INSTALL_DIR/secrets"
ZC_DIR="$DATA_DIR/zeroclaw"           # zeroclaw runtime config + state

# ── Repo-root derived paths (never relocated) ─────────────────────────
ZC_TEMPLATES="$SCRIPT_DIR/zeroclaw"   # template source files

# ── Colors ───────────────────────────────────────────────────────────

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

info()    { printf "  ${BLUE}▸${NC} %s\n" "$1"; }
success() { printf "  ${GREEN}✓${NC} %s\n" "$1"; }
warn()    { printf "  ${YELLOW}!${NC} %s\n" "$1"; }
die()     { printf "  ${RED}✗${NC} %s\n" "$1" >&2; exit 1; }
step()    { printf "\n${BOLD}[%s] %s${NC}\n" "$1" "$2"; }

# ── Helpers ──────────────────────────────────────────────────────────

has() { command -v "$1" >/dev/null 2>&1; }

ask() {
  local prompt="$1" default="${2:-}"
  if [[ -n "$default" ]]; then
    printf "  ${BLUE}▸${NC} %s [%s]: " "$prompt" "$default"
  else
    printf "  ${BLUE}▸${NC} %s: " "$prompt"
  fi
  read -r REPLY
  REPLY="${REPLY:-$default}"
}

ask_secret() {
  printf "  ${BLUE}▸${NC} %s: " "$1"
  read -rs REPLY
  printf "\n"
}

python_bin() { "$VENV_DIR/bin/python3" "$@"; }
pip_bin()    { "$VENV_DIR/bin/pip" "$@"; }

_local_migrate_and_encrypt_env() {
  local env_file="${1:-$INSTALL_DIR/.env}"
  mkdir -p "$SECRETS_DIR"
  chmod 700 "$SECRETS_DIR"
  PYTHONPATH="$SCRIPT_DIR/src:$SCRIPT_DIR" \
    TOKEN_PERSIST_PATH="$DATA_DIR/vehicle_session.json" \
    SECRETS_KEY_PATH="$SECRETS_DIR/encryption.key" \
    ENV_FILE="$env_file" \
    python_bin -m uniclaw.migrate_secrets --mode local
  PYTHONPATH="$SCRIPT_DIR/src:$SCRIPT_DIR" \
    TOKEN_PERSIST_PATH="$DATA_DIR/vehicle_session.json" \
    SECRETS_KEY_PATH="$SECRETS_DIR/encryption.key" \
    ENV_FILE="$env_file" \
    python_bin -m uniclaw.encrypt
}

# Resolve OS + CPU arch for binary downloads
detect_platform() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"

  case "$os" in
    Darwin) OS="darwin" ;;
    Linux)  OS="linux"  ;;
    *) die "Unsupported OS: $os" ;;
  esac

  case "$arch" in
    x86_64)          ARCH="x86_64"  ;;
    aarch64 | arm64) ARCH="aarch64" ;;
    *) die "Unsupported architecture: $arch" ;;
  esac
}

# ── Banner ────────────────────────────────────────────────────────────

banner() {
  printf "\n"
  printf "${BOLD}    ___         __       ____  _ __     __ ${NC}\n"
  printf "${BOLD}   /   | __  __/ /___   / __ \(_) /____/ /_${NC}\n"
  printf "${BOLD}  / /| |/ / / / __/ _ \/ /_/ / / / __ / __/${NC}\n"
  printf "${BOLD} / ___ / /_/ / /_/ (_) / ____/ / / /_/ / /_ ${NC}\n"
  printf "${BOLD}/_/  |_\__,_/\__/\___/_/   /_/_/\____/\__/ ${NC}\n"
  printf "\n"
  printf "  ${DIM}Native (no-Docker) setup${NC}\n"
  printf "\n"
}

_local_detect_provider_slug() {
  local env_file="$1"

  if grep -qE '^TESLA_(CLIENT_ID|ACCESS_TOKEN)=.+' "$env_file" 2>/dev/null; then
    echo "tesla_fleet"
    return
  fi
  if grep -qE '^TESLA_USERNAME=.+' "$env_file" 2>/dev/null; then
    echo "tesla_personal"
    return
  fi
  for slug in kia hyundai_kia toyota honda nissan mazda subaru bmw mercedes audi \
              volkswagen porsche volvo renault polestar skoda seat cupra stellantis \
              ford onstar rivian lucid byd nio xpeng jlr; do
    local prefix
    prefix=$(echo "$slug" | tr '[:lower:]' '[:upper:]')
    if grep -qE "^${prefix}_(USERNAME|EMAIL|ACCESS_TOKEN|CLIENT_ID)=.+" "$env_file" 2>/dev/null; then
      echo "$slug"
      return
    fi
  done

  echo ""
}

# ── Auth helpers ──────────────────────────────────────────────────────

# Obtain a short-lived OAuth2 bearer token (the only supported auth method).
# Reads the zeroclaw OAuth client id/secret from env_file (decrypting the
# *_ENCRYPTED form if present) and exchanges them for a JWT with full scopes.
# Prints the access token to stdout, or nothing on failure.
_fetch_oauth_token() {
  local env_file="$1"
  local api_url="${VEHICLE_SERVICE_URL:-http://127.0.0.1:8100}"
  local cid csec
  cid=$(_decrypt_env_var "OAUTH_ZEROCLAW_CLIENT_ID" "$env_file")
  csec=$(_decrypt_env_var "OAUTH_ZEROCLAW_CLIENT_SECRET" "$env_file")
  [[ -z "$cid" || -z "$csec" ]] && return 0
  local resp
  resp=$(curl -sf -X POST \
    --data-urlencode "grant_type=client_credentials" \
    --data-urlencode "client_id=${cid}" \
    --data-urlencode "client_secret=${csec}" \
    --data-urlencode "scope=vehicles:read vehicles:write providers:read providers:write" \
    "${api_url}/oauth/token" 2>/dev/null) || return 0
  printf '%s' "$resp" | "$VENV_DIR/bin/python3" -c \
    'import sys,json; print(json.load(sys.stdin).get("access_token",""))' 2>/dev/null || true
}

# Decrypt any env var from an env file — handles both plaintext KEY=value
# and encrypted KEY_ENCRYPTED=<ciphertext> forms. Prints plaintext to stdout.
# Usage: _decrypt_env_var KEY env_file
_decrypt_env_var() {
  local key="$1" env_file="$2"
  # Source the env file so we can read both forms
  local _plain _enc
  _plain=$(grep -E "^${key}=[^[:space:]]" "$env_file" 2>/dev/null | head -1 | cut -d= -f2-)
  _enc=$(  grep -E "^${key}_ENCRYPTED=" "$env_file" 2>/dev/null | head -1 | cut -d= -f2-)
  if [[ -n "$_plain" ]]; then
    printf "%s" "$_plain"
    return 0
  fi
  [[ -z "$_enc" ]] && return 0
  PYTHONPATH="$SCRIPT_DIR/src:$SCRIPT_DIR" \
    SECRETS_KEY_PATH="$SECRETS_DIR/encryption.key" \
    _ENC_VAL="$_enc" \
    "$VENV_DIR/bin/python3" - <<'PYEOF' 2>/dev/null
import os, sys
sys.path.insert(0, os.environ.get("PYTHONPATH", "").split(":")[0])
from uniclaw.crypto import decrypt_value, load_key
from pathlib import Path
key_path = Path(os.environ.get("SECRETS_KEY_PATH", "secrets/encryption.key"))
if key_path.exists():
    key = load_key(key_path)
    print(decrypt_value(os.environ["_ENC_VAL"], key), end="")
PYEOF
}

# Parse an auth/status (or auth/login) JSON blob in one Python call.# Prints three newline-separated values: authenticated  otp_pending  otp_destination
_json_auth_status() {
  "$VENV_DIR/bin/python3" -c "
import json, sys
try:
    d = json.load(sys.stdin)
    print('true' if d.get('authenticated') else 'false')
    print('true' if d.get('otp_pending') or d.get('status') == 'otp_pending' else 'false')
    print(d.get('otp_destination') or 'your email/SMS')
except Exception:
    print('false'); print('false'); print('your email/SMS')
" <<< "$1" 2>/dev/null || printf "false\nfalse\nyour email/SMS\n"
}

# Prompt the user for an OTP code and POST it to the auth/otp endpoint.
_local_submit_otp() {
  local api_url="$1" api_token="$2" slug="$3" otp_dest="$4"
  printf "\n"
  ask "OTP sent to $otp_dest — enter the code"
  local otp_code="$REPLY"
  curl -sf -X POST \
    -H "Authorization: Bearer $api_token" \
    -H "Content-Type: application/json" \
    -d "{\"code\": \"$otp_code\"}" \
    "$api_url/providers/$slug/auth/otp" >/dev/null 2>&1 || true
}

# Trigger vehicle discovery for an already-authenticated provider.
# Idempotent — safe to call even when discovery already ran.
_local_discover_vehicles() {
  local api_url="$1" api_token="$2" slug="$3"
  curl -sf -X POST \
    -H "Authorization: Bearer $api_token" \
    "$api_url/providers/$slug/discover" >/dev/null 2>&1 || true
}

# Drives provider authentication to completion during install.
#
# For direct-auth providers (Toyota, BMW, VW, etc.) the service authenticates
# automatically on startup — this function polls until authenticated=true.
#
# For OTP providers (kia, rivian): polls until otp_pending=true, prompts the
# user for the code, POSTs it, then re-polls for authenticated=true.
#
# For browser-OAuth providers (tesla_fleet, tesla_personal): cannot complete
# inline — prints a next-steps note and returns 1 so the caller uses --setup
# mode for the readiness check instead of failing hard.
#
# Usage: _local_complete_provider_auth <env_file> [provider_slug]
# If provider_slug is provided, uses it directly (set during setup).
# If omitted, auto-detects from env file (fallback for add-provider flow).
#
# Returns: 0 if authenticated (readiness check should run strict),
#          1 if browser OAuth required (readiness check runs --setup)
_local_complete_provider_auth() {
  local env_file="$1"
  local slug="${2:-}"
  # If slug not provided, auto-detect (fallback for add-provider)
  if [[ -z "$slug" ]]; then
    slug=$(_local_detect_provider_slug "$env_file")
  fi

  # Demo mode or no provider configured — nothing to authenticate
  [[ -z "$slug" || "$slug" == "demo" ]] && return 0

  # Tesla Fleet: step 1 — register app with Tesla partner API (one-time, idempotent),
  # step 2 — run the PKCE browser flow to obtain user tokens.
  if [[ "$slug" == "tesla_fleet" ]]; then
    local api_token; api_token=$(_fetch_oauth_token "$env_file")
    # Decrypt credentials for register_app.py (needs plaintext client secret)
    local _cid _csec _reg
    _cid=$(  _decrypt_env_var "TESLA_CLIENT_ID"     "$env_file")
    _csec=$( _decrypt_env_var "TESLA_CLIENT_SECRET" "$env_file")
    _reg=$(  _decrypt_env_var "TESLA_FLEET_REGION"  "$env_file")

    if [[ -n "$_cid" && -n "$_csec" ]]; then
      local _dom; _dom=$( _decrypt_env_var "TESLA_APP_DOMAIN" "$env_file")
      if [[ -z "$_dom" ]]; then
        warn "TESLA_APP_DOMAIN not set — skipping app registration"
      else
        printf "\n"
        info "Registering Tesla Fleet API app with Tesla (one-time, safe to re-run)..."
        TESLA_CLIENT_ID="$_cid" \
        TESLA_CLIENT_SECRET="$_csec" \
        TESLA_FLEET_REGION="${_reg:-NA}" \
        TESLA_APP_DOMAIN="$_dom" \
          "$VENV_DIR/bin/python3" "$SCRIPT_DIR/register_app.py" \
          || warn "App registration step failed — continuing to browser login"
      fi
    else
      warn "TESLA_CLIENT_ID or TESLA_CLIENT_SECRET not found — skipping app registration"
    fi

    printf "\n"
    info "Opening Tesla login in your browser — complete the login, then return here."
    "$VENV_DIR/bin/python3" "$SCRIPT_DIR/scripts/tesla_fleet_auth.py" \
      "http://127.0.0.1:8100" "$api_token" "$env_file" \
      && return 0 || return 1
  fi

  # tesla_personal: auth must happen via the desktop app after setup
  if [[ "$slug" == "tesla_personal" ]]; then
    printf "\n"
    info "Tesla (personal) requires browser-based OAuth2."
    info "After setup, open the UniClaw desktop app → Provider Setup to authenticate."
    return 1
  fi

  local api_url="${VEHICLE_SERVICE_URL:-http://127.0.0.1:8100}"
  local api_token
  api_token=$(_fetch_oauth_token "$env_file")

  # OTP providers: a code is sent to the user's phone/email after login
  local _otp_providers="kia rivian"

  # ── Trigger the login flow ─────────────────────────────────────────
  # POST /auth/login starts the auth (sends OTP for Kia/Rivian, begins token
  # exchange for direct-auth providers). GET /auth/status only reports state.
  printf "\n"
  info "Triggering $slug login..."
  local login_resp
  login_resp=$(curl -sf -X POST \
    -H "Authorization: Bearer $api_token" \
    -H "Content-Type: application/json" \
    "$api_url/providers/$slug/auth/login" 2>/dev/null) || login_resp=""

  # Parse the login response once (avoids multiple Python subprocesses)
  local _l_auth _l_otp _l_dest
  read -r _l_auth _l_otp _l_dest <<< "$(_json_auth_status "$login_resp" | tr '\n' ' ')"

  if [[ "$_l_auth" == "true" ]]; then
    # Login completed immediately — discover_vehicles was already called server-side
    success "$slug authenticated and ready"
    return 0
  fi

  local max_wait=90 waited=0
  local _otp_submitted=false _otp_attempts=0 _max_otp_attempts=3

  if [[ "$_l_otp" == "true" ]]; then
    # OTP sent immediately on login (Kia/Rivian fast path)
    _local_submit_otp "$api_url" "$api_token" "$slug" "$_l_dest"
    _otp_submitted=true
    _otp_attempts=1
    # Fall through to the polling loop to wait for authenticated=true
  fi

  while [[ $waited -lt $max_wait ]]; do
    sleep 2; waited=$((waited + 2))

    local status_json
    status_json=$(curl -sf \
      -H "Authorization: Bearer $api_token" \
      "$api_url/providers/$slug/auth/status" 2>/dev/null) || status_json=""

    # Parse all fields in a single Python call
    local _auth _otp _dest
    read -r _auth _otp _dest <<< "$(_json_auth_status "$status_json" | tr '\n' ' ')"

    if [[ "$_auth" == "true" ]]; then
      # Ensure discovery ran — /auth/otp returns 'processing' when auth took >10s
      _local_discover_vehicles "$api_url" "$api_token" "$slug"
      success "$slug authenticated and ready"
      return 0
    fi

    if [[ "$_otp" == "true" ]] && echo "$_otp_providers" | grep -qw "$slug"; then
      _otp_submitted=true
      _otp_attempts=$((_otp_attempts + 1))
      if [[ $_otp_attempts -gt 1 ]]; then
        local _remaining=$((_max_otp_attempts - _otp_attempts + 1))
        warn "Incorrect OTP — $_remaining attempt(s) remaining"
      fi
      if [[ $_otp_attempts -gt $_max_otp_attempts ]]; then
        die "OTP verification failed after $_max_otp_attempts attempts — check credentials and retry setup"
      fi
      _local_submit_otp "$api_url" "$api_token" "$slug" "$_dest"
    fi
  done

  if [[ "$_otp_submitted" == "true" ]]; then
    die "OTP verification failed for $slug — check credentials and retry setup"
  fi
  die "$slug authentication timed out — check credentials and: $BIN_DIR/logs"
}

# Readiness validation moved to service layer (src/uniclaw/readiness.py)

# ═════════════════════════════════════════════════════════════════════
# SETUP
# ═════════════════════════════════════════════════════════════════════

cmd_setup() {
  banner

  # Provider slug selected during setup (will be populated if user configures one)
  local _provider_slug=""

  # Always cd to the repo root so pip install -e . works correctly
  cd "$SCRIPT_DIR"

  mkdir -p "$INSTALL_DIR"

  if [[ "$INSTALL_DIR" != "$SCRIPT_DIR" ]]; then
    info "Install directory: $INSTALL_DIR"
    info "Repo source:       $SCRIPT_DIR"
  fi

  # ── Fresh wipe ───────────────────────────────────────────────────
  # Always start clean — removes any broken venv or stale binaries.
  # .env and secrets/ are intentionally kept (they hold credentials).
  info "Clearing previous install artifacts..."
  [[ -f "$BIN_DIR/stop" ]] && "$BIN_DIR/stop" 2>/dev/null || true
  rm -rf "$VENV_DIR" "$BIN_DIR" "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR"
  success "Clean slate — .env and secrets/ preserved"
  # ── Step 1: prerequisites ────────────────────────────────────────
  step "1/6" "Checking prerequisites"

  # Python
  PY=""
  for candidate in python3.13 python3.12 python3.11 python3.10 python3.9 python3; do
    if has "$candidate"; then
      ver=$("$candidate" -c 'import sys; print(sys.version_info[:2])' 2>/dev/null)
      major=$(echo "$ver" | tr -d '()' | cut -d, -f1 | xargs)
      minor=$(echo "$ver" | tr -d '()' | cut -d, -f2 | xargs)
      if [[ "$major" -ge 3 && "$minor" -ge 12 ]]; then
        PY="$candidate"
        break
      fi
    fi
  done
  [[ -n "$PY" ]] || die "Python >= 3.12 not found. Install from https://python.org"
  success "Python $($PY --version | cut -d' ' -f2)"

  has git  || die "git not found"
  success "git $(git --version | cut -d' ' -f3)"

  has curl || has wget || die "curl or wget required"
  has curl && success "curl $(curl --version | head -1 | cut -d' ' -f2)"

  detect_platform
  success "Platform: $OS/$ARCH"

  # Optional: Rust for building zeroclaw from source
  HAVE_RUST=0
  if has cargo; then
    HAVE_RUST=1
    success "Rust $(rustc --version | cut -d' ' -f2) — will build ZeroClaw from source"
  else
    warn "Rust not found — will download ZeroClaw binary from GitHub releases"
    warn "  (Install Rust from https://rustup.rs to build from source with the WhatsApp patch)"
  fi

  # ── App-bundle mode: clone full source if src/ is absent ─────────
  # When install-local.sh runs from inside a macOS .app bundle,
  # SCRIPT_DIR is Contents/Resources/ which ships setup.sh and
  # install-local.sh but NOT src/ or requirements.txt.  Clone the
  # repo to $INSTALL_DIR/source so we have the full source tree.
  if [[ ! -d "$SCRIPT_DIR/src" ]]; then
    local _src_dir="$INSTALL_DIR/source"
    step "1b/6" "Fetching UniClaw source"
    if [[ ! -d "$_src_dir/.git" ]]; then
      info "Cloning from $REPO_URL ..."
      git clone --depth 1 "$REPO_URL" "$_src_dir"
    else
      info "Updating existing source clone ..."
      git -C "$_src_dir" pull --ff-only 2>/dev/null || true
    fi
    SCRIPT_DIR="$_src_dir"
    success "Source available at $SCRIPT_DIR"
  fi

  # ── Step 2: Python virtual environment ───────────────────────────
  step "2/6" "Setting up Python environment"

  # Wipe and recreate the venv if it is missing key packages (e.g. from a prior aborted run)
  if [[ -d "$VENV_DIR" ]]; then
    if ! "$VENV_DIR/bin/pip" show cryptography >/dev/null 2>&1; then
      warn "Existing venv appears incomplete — recreating..."
      rm -rf "$VENV_DIR"
    fi
  fi

  if [[ ! -d "$VENV_DIR" ]]; then
    info "Creating virtualenv in $VENV_DIR ..."
    "$PY" -m venv "$VENV_DIR"
    success "Virtualenv created"
  else
    success "Virtualenv exists and looks healthy"
  fi

  info "Installing Python dependencies..."
  pip_bin install --upgrade pip setuptools wheel
  pip_bin install -r "$SCRIPT_DIR/requirements.txt"

  # Install the uniclaw package itself via a .pth file (avoids build-backend issues).
  # This is equivalent to an editable install – adds src/ to sys.path permanently.
  local site_packages
  site_packages=$(python_bin -c "import site; print(site.getsitepackages()[0])")
  printf '%s\n' "$SCRIPT_DIR/src" > "$site_packages/uniclaw.pth"
  info "Registered uniclaw package via $site_packages/uniclaw.pth"
  success "Python dependencies installed"

  # ── Step 3: Configure environment ────────────────────────────────
  step "3/6" "Configuring environment"

  local env_file="$INSTALL_DIR/.env"

  if [[ -n "$SKIP_CONFIG_FLAG" ]]; then
    info "Skipping configuration (--skip-config)"
    # If no .env exists at INSTALL_DIR, copy the template so encryption can run
    if [[ ! -f "$env_file" ]]; then
      # shellcheck disable=SC2015
      [[ -f "$SCRIPT_DIR/.env.example" ]] && cp "$SCRIPT_DIR/.env.example" "$env_file" \
        || die ".env not found at $env_file and no .env.example to copy"
    fi
    chmod 600 "$env_file"
    info "Using .env at $env_file"
  else
    SKIP_CONFIG=""
    if [[ -f "$env_file" ]]; then
      warn ".env already exists at $env_file"
      ask "Reconfigure?" "N"
      [[ "$REPLY" == [yY]* ]] || { info "Keeping existing .env"; SKIP_CONFIG=1; }
    fi
    SKIP_CONFIG="${SKIP_CONFIG:-}"

    if [[ -z "$SKIP_CONFIG" ]]; then
      [[ -f "$SCRIPT_DIR/.env.example" ]] || die ".env.example not found — run from the uniclaw repo root"
      cp "$SCRIPT_DIR/.env.example" "$env_file"
      chmod 600 "$env_file"

      # Generate required service secrets
      _upsert_env_line_local "OAUTH_JWT_SECRET"                  "$(python_bin -c 'import secrets; print(secrets.token_hex(32))')" "$env_file"
      _upsert_env_line_local "OAUTH_ZEROCLAW_CLIENT_ID"          "zeroclaw"                                                     "$env_file"
      _upsert_env_line_local "OAUTH_ZEROCLAW_CLIENT_SECRET"      "$(python_bin -c 'import secrets; print(secrets.token_hex(32))')" "$env_file"
      _upsert_env_line_local "OAUTH_COMMAND_ROUTER_CLIENT_ID"    "command-router"                                               "$env_file"
      _upsert_env_line_local "OAUTH_COMMAND_ROUTER_CLIENT_SECRET" "$(python_bin -c 'import secrets; print(secrets.token_hex(32))')" "$env_file"
      success "Generated service secrets (JWT secret, zeroclaw + command-router OAuth)"

      # Set the local service URL
      sed -i.bak "s|^VEHICLE_SERVICE_URL=.*|VEHICLE_SERVICE_URL=http://127.0.0.1:8100|" "$env_file" && rm -f "$env_file.bak"
      success "Set VEHICLE_SERVICE_URL=http://127.0.0.1:8100"

      # Vehicle provider (first)
      _provider_slug=$(_local_configure_provider "$env_file")

      # Messaging channels
      _local_configure_channels "$env_file"

      # AI mode (after channels, informational, less critical)
      printf "\n  ${DIM}── AI Provider ──${NC}\n"
      printf "    1) Anthropic Claude (API key required)\n"
      printf "    2) OpenAI GPT-4o (API key required)\n"
      printf "    3) Google Gemini (API key required)\n"
      printf "    4) Ollama / Gemma 2B (local, no API cost)\n"
      printf "    5) Command mode (no LLM, numbered menus)\n"
      ask "Select AI mode" "1"
      case "${REPLY:-1}" in
        1)
          sed -i.bak "s|^AI_MODE=.*|AI_MODE=anthropic|" "$env_file" && rm -f "$env_file.bak"
          ask_secret "Anthropic API key (sk-ant-...)"; ANTHRO_KEY="$REPLY"
          sed -i.bak "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=$ANTHRO_KEY|" "$env_file" && rm -f "$env_file.bak"
          ;;
        2)
          sed -i.bak "s|^AI_MODE=.*|AI_MODE=openai|" "$env_file" && rm -f "$env_file.bak"
          ask_secret "OpenAI API key (sk-...)"; OAI_KEY="$REPLY"
          sed -i.bak "s|^OPENAI_API_KEY=.*|OPENAI_API_KEY=$OAI_KEY|" "$env_file" && rm -f "$env_file.bak"
          ;;
        3)
          sed -i.bak "s|^AI_MODE=.*|AI_MODE=google|" "$env_file" && rm -f "$env_file.bak"
          ask_secret "Google AI API key"; GOOG_KEY="$REPLY"
          sed -i.bak "s|^GOOGLE_AI_API_KEY=.*|GOOGLE_AI_API_KEY=$GOOG_KEY|" "$env_file" && rm -f "$env_file.bak"
          ;;
        4)
          sed -i.bak "s|^AI_MODE=.*|AI_MODE=gemma|" "$env_file" && rm -f "$env_file.bak"
          has ollama || warn "Ollama not found — install from https://ollama.ai before starting"
          ;;
        5)
          sed -i.bak "s|^AI_MODE=.*|AI_MODE=command|" "$env_file" && rm -f "$env_file.bak"
          ;;
      esac
      success "AI mode configured"
    fi
  fi  # end SKIP_CONFIG_FLAG

  # ── Step 4: Encrypt secrets ───────────────────────────────────────
  step "4/6" "Encrypting secrets"

  mkdir -p "$SECRETS_DIR"
  chmod 700 "$SECRETS_DIR"

  info "Migrating plaintext secrets and encrypting .env ..."
  _local_migrate_and_encrypt_env "$INSTALL_DIR/.env"
  success "Secrets encrypted — key stored in $SECRETS_DIR/encryption.key"

  # ── Step 5: ZeroClaw binary ───────────────────────────────────────
  step "5/6" "Installing ZeroClaw"

  mkdir -p "$BIN_DIR"

  if [[ -f "$BIN_DIR/zeroclaw" ]]; then
    success "ZeroClaw binary already present at bin/zeroclaw"
  elif [[ "$HAVE_RUST" -eq 1 ]]; then
    _install_zeroclaw_from_source
  else
    _install_zeroclaw_binary
  fi

  # Verify it runs
  # shellcheck disable=SC2015
  "$BIN_DIR/zeroclaw" --version >/dev/null 2>&1 \
    && success "ZeroClaw $("$BIN_DIR/zeroclaw" --version 2>&1 | head -1)" \
    || die "ZeroClaw binary does not run — check $BIN_DIR/zeroclaw"

  # ── Ollama (only when AI_MODE=gemma) ─────────────────────────────
  # shellcheck source=/dev/null
  source "$env_file" 2>/dev/null || true
  if [[ "${AI_MODE:-}" == "gemma" ]]; then
    _install_ollama
  fi

  # ── Step 6: Helper scripts ────────────────────────────────────────
  step "6/6" "Creating helper scripts"

  mkdir -p "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR" "$ZC_DIR/state" "$ZC_DIR/workspace"
  chmod 700 "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR" "$ZC_DIR"

  _write_start_script
  _write_telegram_fallback_script
  _write_channel_suppression_monitor_script
  _write_stop_script
  _write_status_script
  _write_logs_script
  _write_restart_script

  chmod +x "$BIN_DIR"/start "$BIN_DIR"/stop "$BIN_DIR"/status \
           "$BIN_DIR"/logs  "$BIN_DIR"/restart "$BIN_DIR"/telegram_fallback.py \
           "$BIN_DIR"/channel_suppression_monitor.py

  success "Helper scripts created in $BIN_DIR/"

  # ── Start services ────────────────────────────────────────────────
  step "─" "Starting services"
  "$BIN_DIR/start"

  # ── Provider authentication ────────────────────────────────────────
  # Auth must run before the readiness check — the service needs a live token
  # before it can report vehicles as discovered.
  # OTP providers (kia, rivian): prompts user for the OTP the service just sent.
  # Direct providers (Toyota, BMW, etc.): service auto-auths; just poll for done.
  # Tesla Fleet: runs PKCE browser flow (tesla_fleet_auth.py) — returns 0 on success, 1 to skip strict check.
  # Tesla Personal: cannot complete inline — returns 1 (user must use desktop app).
  local _browser_oauth=0
  _local_complete_provider_auth "$env_file" "${_provider_slug:-}" || _browser_oauth=1

  # ── Readiness validation ───────────────────────────────────────────
  # Strict mode: all applicable checks must pass or setup fails.
  # For browser-OAuth providers (Tesla) that can't auth inline, use --setup
  # mode so the installer completes and the user can finish auth via desktop.
  #
  # The readiness validator authenticates via OAuth2 client credentials.
  # Export the (decrypted) zeroclaw OAuth client id/secret so the check can
  # acquire a short-lived JWT — step 4 (encryption) may have replaced the
  # plaintext secret with its *_ENCRYPTED form.
  OAUTH_ZEROCLAW_CLIENT_ID=$(_decrypt_env_var "OAUTH_ZEROCLAW_CLIENT_ID" "$env_file")
  OAUTH_ZEROCLAW_CLIENT_SECRET=$(_decrypt_env_var "OAUTH_ZEROCLAW_CLIENT_SECRET" "$env_file")
  export OAUTH_ZEROCLAW_CLIENT_ID OAUTH_ZEROCLAW_CLIENT_SECRET

  info "Running readiness validation"
  if [[ "$_browser_oauth" -eq 0 ]]; then
    "$VENV_DIR/bin/python3" "$SCRIPT_DIR/scripts/check_readiness.py" "http://127.0.0.1:8100" \
      || die "Readiness validation failed — inspect logs with: $BIN_DIR/logs"
  else
    "$VENV_DIR/bin/python3" "$SCRIPT_DIR/scripts/check_readiness.py" "http://127.0.0.1:8100" --setup
  fi

  # Offer to register as a background service (skip in non-interactive mode)
  if [[ -z "${SKIP_CONFIG_FLAG:-}" ]]; then
    printf "\n"
    ask "Register as background service (auto-start on login)?" "N"
    if [[ "$REPLY" == [yY]* ]]; then
      _register_service
    fi
  fi

  # ── Done ─────────────────────────────────────────────────────────
  printf "  ${GREEN}${BOLD}UniClaw (local) is ready!${NC}\n"
  printf "\n"
  printf "  ${DIM}%s/bin/stop${NC}     — stop all services\n"    "$INSTALL_DIR"
  printf "  ${DIM}%s/bin/status${NC}   — check running state\n"  "$INSTALL_DIR"
  printf "  ${DIM}%s/bin/logs${NC}     — tail logs\n"            "$INSTALL_DIR"
  printf "  ${DIM}%s/bin/restart${NC}  — restart all services\n" "$INSTALL_DIR"
  printf "\n"
  printf "  ${DIM}Vehicle API docs: http://localhost:8100/docs${NC}\n"
  printf "\n"
}

# ── Ollama: download binary + pull model ─────────────────────────────

_install_ollama() {
  mkdir -p "$LOGS_DIR"

  if [[ -f "$BIN_DIR/ollama" ]]; then
    success "Ollama already present at bin/ollama"
  else
    info "Downloading Ollama binary for macOS..."
    local version
    version=$(curl -fsSL "https://api.github.com/repos/ollama/ollama/releases/latest" \
      | python3 -c "import sys,json; print(json.load(sys.stdin)['tag_name'])" 2>/dev/null \
      || echo "v0.20.3")
    local tmp_tgz="/tmp/ollama-darwin-${version}.tgz"
    curl -fsSL -o "$tmp_tgz" \
      "https://github.com/ollama/ollama/releases/download/${version}/ollama-darwin.tgz"
    mkdir -p "$BIN_DIR/ollama-lib"
    tar -xzf "$tmp_tgz" -C "$BIN_DIR/ollama-lib"
    mv "$BIN_DIR/ollama-lib/ollama" "$BIN_DIR/ollama"
    chmod +x "$BIN_DIR/ollama"
    rm -f "$tmp_tgz"
    success "Ollama $("$BIN_DIR/ollama" --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1) installed to bin/ollama"
  fi

  # Pull the requested model (store in INSTALL_DIR/data/ollama)
  local ollama_model="${OLLAMA_MODEL:-qwen2.5:3b}"
  local model_dir="$DATA_DIR/ollama"
  mkdir -p "$model_dir"

  # Check if model is already downloaded
  if OLLAMA_MODELS="$model_dir" "$BIN_DIR/ollama" list 2>/dev/null | grep -q "^${ollama_model}"; then
    success "Model ${ollama_model} already present"
    return
  fi

  # Find a free port for the temporary server (avoid 8200 which Docker may occupy)
  local tmp_port=11434
  for _p in 11434 11500 11600 21434 29000; do
    if ! lsof -i :"$_p" -P -n >/dev/null 2>&1; then
      tmp_port=$_p
      break
    fi
  done

  info "Starting temporary Ollama server to pull ${ollama_model} (port ${tmp_port})..."
  OLLAMA_MODELS="$model_dir" OLLAMA_HOST="127.0.0.1:${tmp_port}" \
    "$BIN_DIR/ollama" serve >> "$LOGS_DIR/ollama.log" 2>&1 &
  local srv_pid=$!
  local _
  for _ in $(seq 1 20); do
    sleep 1
    curl -sf "http://127.0.0.1:${tmp_port}/v1/models" >/dev/null 2>&1 && break
  done

  info "Pulling ${ollama_model} (this may take a few minutes)..."
  OLLAMA_MODELS="$model_dir" OLLAMA_HOST="127.0.0.1:${tmp_port}" \
    "$BIN_DIR/ollama" pull "${ollama_model}"

  kill "$srv_pid" 2>/dev/null || true
  success "Model ${ollama_model} downloaded to data/ollama/"
}

# ── ZeroClaw: build from source ───────────────────────────────────────

_install_zeroclaw_from_source() {
  local build_dir="/tmp/zeroclaw-local-build"
  info "Cloning ZeroClaw repository..."
  rm -rf "$build_dir"
  git clone --depth 1 "$ZEROCLAW_REPO" "$build_dir"

  # Apply the WhatsApp chat-filter patch if present
  local patch="$ZC_TEMPLATES/whatsapp_chat_filter.patch"
  if [[ -f "$patch" ]]; then
    info "Applying WhatsApp chat-filter patch..."
    cd "$build_dir"
    # shellcheck disable=SC2015
    git apply --3way "$patch" \
      && success "Patch applied" \
      || warn "Patch did not apply cleanly — building without it"
    cd "$SCRIPT_DIR"
  fi

  info "Compiling ZeroClaw (this takes 5–15 minutes)..."
  cd "$build_dir"
  RUSTFLAGS="-C link-arg=-fuse-ld=lld" cargo build --release --features whatsapp-web -j2 \
    2>&1 | grep -E "^(Compiling|Finished|error)" || true

  # Fall back to plain linker if lld is unavailable
  if [[ ! -f "target/release/zeroclaw" ]]; then
    info "Retrying without lld..."
    cargo build --release --features whatsapp-web -j2 2>&1 | grep -E "^(Compiling|Finished|error)" || true
  fi

  if [[ ! -f "target/release/zeroclaw" ]]; then
    cd "$SCRIPT_DIR"
    rm -rf "$build_dir"
    warn "Source compilation failed (cc linker issue) — falling back to pre-built binary"
    _install_zeroclaw_binary
    return
  fi
  cp "target/release/zeroclaw" "$BIN_DIR/zeroclaw"
  chmod +x "$BIN_DIR/zeroclaw"
  rm -rf "$build_dir"
  cd "$SCRIPT_DIR"
  success "ZeroClaw compiled and installed to bin/zeroclaw"
}

# ── ZeroClaw: download pre-built binary ────────────────────────────────

_install_zeroclaw_binary() {
  info "Fetching latest ZeroClaw release info..."

  local release_json asset_url asset_name
  if has curl; then
    release_json=$(curl -fsSL "$ZEROCLAW_RELEASES")
  else
    release_json=$(wget -qO- "$ZEROCLAW_RELEASES")
  fi

  # Map platform to the expected asset filename pattern
  # zeroclaw-v0.6.8-x86_64-unknown-linux-musl.tar.gz
  # zeroclaw-v0.6.8-aarch64-apple-darwin.tar.gz
  local target
  case "$OS/$ARCH" in
    linux/x86_64)   target="x86_64-unknown-linux-musl" ;;
    linux/aarch64)  target="aarch64-unknown-linux-musl" ;;
    darwin/x86_64)  target="x86_64-apple-darwin" ;;
    darwin/aarch64) target="aarch64-apple-darwin" ;;
    *) die "No pre-built binary for $OS/$ARCH — install Rust to build from source" ;;
  esac

  asset_url=$(echo "$release_json" | python3 -c "
import sys, json
data = json.load(sys.stdin)
assets = data.get('assets', [])
target = '$target'
for a in assets:
    name = a['name']
    if target in name and (name.endswith('.tar.gz') or name.endswith('.zip')):
        print(a['browser_download_url'])
        break
" 2>/dev/null)

  [[ -n "$asset_url" ]] || die "Could not find a ZeroClaw release binary for $OS/$ARCH. Install Rust to build from source."

  asset_name="$(basename "$asset_url")"
  local tmp_dir; tmp_dir="$(mktemp -d)"
  info "Downloading $asset_name ..."

  if has curl; then
    curl -fsSL -o "$tmp_dir/$asset_name" "$asset_url"
  else
    wget -qO "$tmp_dir/$asset_name" "$asset_url"
  fi

  # Extract
  case "$asset_name" in
    *.tar.gz) tar -xzf "$tmp_dir/$asset_name" -C "$tmp_dir" ;;
    *.zip)    unzip -q "$tmp_dir/$asset_name" -d "$tmp_dir" ;;
  esac

  # Find the binary
  local bin_path
  bin_path=$(find "$tmp_dir" -type f -name "zeroclaw" ! -name "*.tar.gz" | head -1)
  [[ -n "$bin_path" ]] || die "Could not locate zeroclaw binary in archive"

  cp "$bin_path" "$BIN_DIR/zeroclaw"
  chmod +x "$BIN_DIR/zeroclaw"
  rm -rf "$tmp_dir"
  success "ZeroClaw binary installed to bin/zeroclaw"
  warn "Note: pre-built binary does not include the WhatsApp chat-filter patch."
  warn "Install Rust (https://rustup.rs) and delete bin/zeroclaw to rebuild with the patch."
}

# ── Write helper scripts ───────────────────────────────────────────────

_write_start_script() {
  # Write hardcoded path constants as a header, then append the literal script body.
  {
    printf '#!/usr/bin/env bash\n'
    printf '# Start vehicle-service and zeroclaw (generated by install-local.sh)\n'
    printf 'REPO_DIR=%s\n' "$(printf '%q' "$SCRIPT_DIR")"
    printf 'INSTALL_DIR=%s\n' "$(printf '%q' "$INSTALL_DIR")"
  } > "$BIN_DIR/start"
  cat >> "$BIN_DIR/start" <<'STARTSCRIPT'
# -----------------------------------------------------------------------
set -euo pipefail

VENV="$INSTALL_DIR/venv"
BIN="$INSTALL_DIR/bin"
DATA="$INSTALL_DIR/data"
LOGS="$INSTALL_DIR/logs"
RUN="$INSTALL_DIR/run"
SECRETS="$INSTALL_DIR/secrets"
ZC_DIR="$DATA/zeroclaw"

mkdir -p "$DATA" "$LOGS" "$RUN" "$ZC_DIR/state" "$ZC_DIR/workspace"

# ── Encrypt any new plaintext secrets (mirrors Docker's encrypt-decrypt service) ──
# Safe to run on every start: already-encrypted values are left untouched;
# only new plaintext values added since last start are encrypted.
if [[ -f "$VENV/bin/python3" ]] && [[ -f "$REPO_DIR/src/uniclaw/encrypt.py" ]]; then
  PYTHONPATH="$REPO_DIR/src:$REPO_DIR" \
    TOKEN_PERSIST_PATH="$DATA/vehicle_session.json" \
    SECRETS_KEY_PATH="$SECRETS/encryption.key" \
    ENV_FILE="$INSTALL_DIR/.env" \
    "$VENV/bin/python3" -m uniclaw.encrypt >/dev/null 2>&1 \
    && echo "  ✓ Secrets encrypted" \
    || echo "  ! Encryption skipped (key not yet available)"
fi

# Load .env (from INSTALL_DIR)
set -o allexport
# shellcheck source=/dev/null
source "$INSTALL_DIR/.env"
set +o allexport

# Decrypt secrets in-memory and export them
eval "$( PYTHONPATH="$REPO_DIR/src:$REPO_DIR" \
  TOKEN_PERSIST_PATH="$DATA/vehicle_session.json" \
  SECRETS_KEY_PATH="$SECRETS/encryption.key" \
  INSTALL_DIR="$INSTALL_DIR" \
  "$VENV/bin/python3" - <<'PYEOF'
import os, sys, re as _re, shlex as _shlex
from pathlib import Path
sys.path.insert(0, os.environ.get("PYTHONPATH", "").split(":")[0])
from uniclaw.crypto import decrypt_value, load_key

_SAFE_KEY = _re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')

key_path = Path(os.environ.get("SECRETS_KEY_PATH", "secrets/encryption.key"))
if not key_path.exists():
    sys.exit(0)
key = load_key(key_path)
env_path = Path(os.environ.get("INSTALL_DIR", ".")) / ".env"
if not env_path.exists():
    env_path = Path(".env")
for line in env_path.read_text().splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    k, _, v = stripped.partition("=")
    if k.endswith("_ENCRYPTED") and v:
        plain_key = k[:-len("_ENCRYPTED")]
        if not _SAFE_KEY.match(plain_key):
            continue
        try:
            plain_val = decrypt_value(v, key)
            print(f"export {plain_key}={_shlex.quote(plain_val)}")
        except Exception:
            pass
PYEOF
)"

# In local mode, 0.0.0.0 exposes the API on all interfaces — use loopback only
if [[ "${VEHICLE_SERVICE_HOST:-}" == "0.0.0.0" ]] || [[ "${VEHICLE_SERVICE_HOST:-}" == "::" ]]; then
  VEHICLE_SERVICE_HOST="127.0.0.1"
fi

# ── vehicle-service ──────────────────────────────────────────────────
VEH_PID_FILE="$RUN/vehicle-service.pid"

if [[ -f "$VEH_PID_FILE" ]] && kill -0 "$(cat "$VEH_PID_FILE")" 2>/dev/null; then
  echo "  ▸ vehicle-service already running (PID $(cat "$VEH_PID_FILE"))"
else
  export TOKEN_PERSIST_PATH="$DATA/vehicle_session.json"
  export SECRETS_KEY_PATH="$SECRETS/encryption.key"
  export ENV_FILE="$INSTALL_DIR/.env"
  export PYTHONPATH="$REPO_DIR/src:$REPO_DIR"

  "$VENV/bin/python3" "$REPO_DIR/entrypoint.py" \
    >> "$LOGS/vehicle-service.log" 2>&1 &
  echo $! > "$VEH_PID_FILE"
  echo "  ✓ vehicle-service started (PID $!)"
fi

# Wait for vehicle-service to become healthy
echo "  ▸ Waiting for vehicle-service..."
for _i in $(seq 1 20); do
  if curl -sf "http://127.0.0.1:8100/health" >/dev/null 2>&1; then
    echo "  ✓ vehicle-service is healthy"
    break
  fi
  sleep 1
done

# ── ollama (gemma mode) ───────────────────────────────────────────────
OLLAMA_PID_FILE="$RUN/ollama.pid"
AI_MODE_CHECK="${AI_MODE:-}"
if [[ "$AI_MODE_CHECK" == "gemma" ]] && [[ -f "$BIN/ollama" ]]; then
  if [[ -f "$OLLAMA_PID_FILE" ]] && kill -0 "$(cat "$OLLAMA_PID_FILE")" 2>/dev/null; then
    echo "  ▸ ollama already running (PID $(cat "$OLLAMA_PID_FILE"))"
  else
    OLLAMA_MODELS="$DATA/ollama" OLLAMA_HOST="127.0.0.1:11434" \
      "$BIN/ollama" serve >> "$LOGS/ollama.log" 2>&1 &
    echo $! > "$OLLAMA_PID_FILE"
    echo "  ✓ ollama started (PID $!)"
    for _oi in $(seq 1 15); do
      curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
      sleep 1
    done
  fi
fi

# ── command-router (command mode) ─────────────────────────────────────
COMMAND_ROUTER_PID_FILE="$RUN/command-router.pid"
if [[ "$AI_MODE_CHECK" == "command" ]]; then
  if [[ -f "$COMMAND_ROUTER_PID_FILE" ]] && kill -0 "$(cat "$COMMAND_ROUTER_PID_FILE")" 2>/dev/null; then
    echo "  ▸ command-router already running (PID $(cat "$COMMAND_ROUTER_PID_FILE"))"
  else
    (
      cd "$INSTALL_DIR" || exit 1
      export PYTHONPATH="$REPO_DIR/src:$REPO_DIR/extensions/command_router:$REPO_DIR"
      export VEHICLE_SERVICE_URL="http://127.0.0.1:8100"
      export COMMAND_ROUTER_HOST="127.0.0.1"
      export COMMAND_ROUTER_PORT="8200"
      "$VENV/bin/python3" "$REPO_DIR/extensions/command_router/entrypoint.py"
    ) >> "$LOGS/command-router.log" 2>&1 &
    echo $! > "$COMMAND_ROUTER_PID_FILE"
    echo "  ✓ command-router started (PID $!)"
  fi

  echo "  ▸ Waiting for command-router..."
  for _ci in $(seq 1 20); do
    if curl -sf "http://127.0.0.1:8200/health" >/dev/null 2>&1; then
      echo "  ✓ command-router is healthy"
      break
    fi
    sleep 1
  done
fi

# ── zeroclaw ─────────────────────────────────────────────────────────
ZC_PID_FILE="$RUN/zeroclaw.pid"

if [[ -f "$ZC_PID_FILE" ]] && kill -0 "$(cat "$ZC_PID_FILE")" 2>/dev/null; then
  echo "  ▸ zeroclaw already running (PID $(cat "$ZC_PID_FILE"))"
else
  # Build zeroclaw config.toml from templates
  # Fetch a short-lived OAuth2 bearer token (the only supported auth method).
  # It is exported as VEHICLE_BEARER_TOKEN and substituted into config/SOUL.
  VEHICLE_BEARER_TOKEN=""
  if [[ -n "${OAUTH_ZEROCLAW_CLIENT_ID:-}" && -n "${OAUTH_ZEROCLAW_CLIENT_SECRET:-}" ]]; then
    _zc_resp=$(curl -sf -X POST \
      --data-urlencode "grant_type=client_credentials" \
      --data-urlencode "client_id=${OAUTH_ZEROCLAW_CLIENT_ID}" \
      --data-urlencode "client_secret=${OAUTH_ZEROCLAW_CLIENT_SECRET}" \
      --data-urlencode "scope=vehicles:read vehicles:write providers:read providers:write" \
      "http://127.0.0.1:8100/oauth/token" 2>/dev/null) || true
    VEHICLE_BEARER_TOKEN=$(printf '%s' "$_zc_resp" | "$VENV/bin/python3" -c \
      'import sys,json; print(json.load(sys.stdin).get("access_token",""))' 2>/dev/null || true)
  fi
  if [[ -z "$VEHICLE_BEARER_TOKEN" ]]; then
    echo "  ⚠ zeroclaw: OAuth2 token fetch failed — vehicle commands will return 401" >&2
  fi
  export VEHICLE_BEARER_TOKEN
  TMPL="$REPO_DIR/zeroclaw"
  mkdir -p "$ZC_DIR/state" "$ZC_DIR/workspace"

  # Base config
  envsubst '$VEHICLE_BEARER_TOKEN' \
    < "$TMPL/config.base.toml.tmpl" \
    > "$ZC_DIR/config.toml"

  # Patch config for selected AI_MODE
  AI_MODE="${AI_MODE:-anthropic}"
  case "$AI_MODE" in
    command)
      sed -i.bak 's|^default_provider = .*|default_provider = "custom:http://127.0.0.1:8200/v1"|' "$ZC_DIR/config.toml"
      sed -i.bak 's/^default_model = .*/default_model = "command-router"/' "$ZC_DIR/config.toml"
      sed -i.bak 's/^default_temperature = .*/default_temperature = 0.0/' "$ZC_DIR/config.toml"
      export ZEROCLAW_API_KEY="not-needed"
      ;;
    gemma)
      OLLAMA_MODEL="${OLLAMA_MODEL:-qwen2.5:3b}"
      sed -i.bak 's|^default_provider = .*|default_provider = "custom:http://127.0.0.1:11434/v1"|' "$ZC_DIR/config.toml"
      sed -i.bak "s/^default_model = .*/default_model = \"${OLLAMA_MODEL}\"/" "$ZC_DIR/config.toml"
      sed -i.bak 's/^default_temperature = .*/default_temperature = 0.1/' "$ZC_DIR/config.toml"
      export ZEROCLAW_API_KEY="ollama"
      ;;
    openai)
      AI_MODEL="${AI_MODEL:-gpt-4o}"
      sed -i.bak 's|^default_provider = .*|default_provider = "custom:https://api.openai.com/v1"|' "$ZC_DIR/config.toml"
      sed -i.bak "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" "$ZC_DIR/config.toml"
      sed -i.bak "/^default_temperature/a api_key = \"${OPENAI_API_KEY}\"" "$ZC_DIR/config.toml"
      export ZEROCLAW_API_KEY="${OPENAI_API_KEY:-}"
      ;;
    google)
      AI_MODEL="${AI_MODEL:-gemini-2.0-flash}"
      sed -i.bak 's|^default_provider = .*|default_provider = "custom:https://generativelanguage.googleapis.com/v1beta/openai"|' "$ZC_DIR/config.toml"
      sed -i.bak "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" "$ZC_DIR/config.toml"
      sed -i.bak "/^default_temperature/a api_key = \"${GOOGLE_AI_API_KEY}\"" "$ZC_DIR/config.toml"
      export ZEROCLAW_API_KEY="${GOOGLE_AI_API_KEY:-}"
      ;;
    *)
      [[ -n "${AI_MODEL:-}" ]] && sed -i.bak "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" "$ZC_DIR/config.toml"
      ;;
  esac
  rm -f "$ZC_DIR/config.toml.bak"

  # Append enabled channel configs
  if [[ "${ENABLE_TELEGRAM:-false}" == "true" ]]; then
    envsubst '$TELEGRAM_BOT_TOKEN $TELEGRAM_ALLOWED_USER' \
      < "$TMPL/config.telegram.toml.tmpl" >> "$ZC_DIR/config.toml"
    # In local mode telegram_fallback.py is the primary Telegram handler.
    # Disable ZeroClaw's channel so they don't compete for getUpdates.
    sed -i '' 's/^\(\[channels_config\.telegram\]\)$/\1\nenabled = false/' "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_WHATSAPP:-false}" == "true" ]]; then
    envsubst '$WHATSAPP_PHONE $WHATSAPP_ALLOWED $WHATSAPP_ALLOWED_CHAT' \
      < "$TMPL/config.whatsapp.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_DISCORD:-false}" == "true" ]]; then
    envsubst '$DISCORD_BOT_TOKEN $DISCORD_ALLOWED_USERS' \
      < "$TMPL/config.discord.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_SLACK:-false}" == "true" ]]; then
    envsubst '$SLACK_BOT_TOKEN $SLACK_APP_TOKEN $SLACK_ALLOWED_USERS' \
      < "$TMPL/config.slack.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_MATTERMOST:-false}" == "true" ]]; then
    envsubst '$MATTERMOST_URL $MATTERMOST_TOKEN $MATTERMOST_ALLOWED_USERS' \
      < "$TMPL/config.mattermost.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_MATRIX:-false}" == "true" ]]; then
    envsubst '$MATRIX_HOMESERVER $MATRIX_ACCESS_TOKEN $MATRIX_ALLOWED_USERS' \
      < "$TMPL/config.matrix.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_IRC:-false}" == "true" ]]; then
    envsubst '$IRC_SERVER $IRC_PORT $IRC_NICK $IRC_CHANNELS $IRC_ALLOWED_USERS' \
      < "$TMPL/config.irc.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_WEBHOOK:-false}" == "true" ]]; then
    envsubst '$WEBHOOK_SECRET $WEBHOOK_PORT $WEBHOOK_ALLOWED_IPS' \
      < "$TMPL/config.webhook.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi
  if [[ "${ENABLE_EMAIL:-false}" == "true" ]]; then
    envsubst '$EMAIL_IMAP_HOST $EMAIL_SMTP_HOST $EMAIL_USERNAME $EMAIL_PASSWORD $EMAIL_ALLOWED_SENDERS' \
      < "$TMPL/config.email.toml.tmpl" >> "$ZC_DIR/config.toml"
  fi

  # Render SOUL.md and AGENTS.md into the workspace
  ZC_SOUL_TMPL="$TMPL/SOUL.md.tmpl"
  case "${AI_MODE:-anthropic}" in
    command) ZC_SOUL_TMPL="$TMPL/SOUL.command.md" ;;
    gemma)   ZC_SOUL_TMPL="$TMPL/SOUL.gemma.md.tmpl" ;;
  esac
  envsubst '$VEHICLE_BEARER_TOKEN' < "$ZC_SOUL_TMPL" > "$ZC_DIR/workspace/SOUL.md"
  cp "$TMPL/AGENTS.md" "$ZC_DIR/workspace/AGENTS.md"
  cat >> "$ZC_DIR/workspace/SOUL.md" <<'SOULLOCAL'

## Local Channel Reliability Policy
- Environment: local setup only.
- Do not suppress replies for status/menu/selection/action commands on real-time channels.
- Always send a user-facing response for: status, vehicle selection, lock, unlock, refresh, charge, climate.
- If a command cannot be completed, reply with a short error and next-step hint.
SOULLOCAL

  # Use --config-dir so zeroclaw reads our config instead of ~/.zeroclaw
  chmod 600 "$ZC_DIR/config.toml" 2>/dev/null || true
  OPENAI_API_KEY="${ZEROCLAW_API_KEY:-ollama}" "$BIN/zeroclaw" --config-dir "$ZC_DIR" daemon \
    >> "$LOGS/zeroclaw.log" 2>&1 &
  echo $! > "$ZC_PID_FILE"
  echo "  ✓ zeroclaw started (PID $!)"
fi

  # ── telegram fallback (local-only) ──────────────────────────────────
  TG_FB_PID_FILE="$RUN/telegram-fallback.pid"
  if [[ "${ENABLE_TELEGRAM:-false}" == "true" ]]; then
    if [[ -f "$TG_FB_PID_FILE" ]] && kill -0 "$(cat "$TG_FB_PID_FILE")" 2>/dev/null; then
    echo "  ▸ telegram-fallback already running (PID $(cat "$TG_FB_PID_FILE"))"
    else
    chmod +x "$BIN/telegram_fallback.py" 2>/dev/null || true
    INSTALL_DIR="$INSTALL_DIR" UNICLAW_DEPLOY_MODE="local" \
      "$VENV/bin/python3" "$BIN/telegram_fallback.py" \
      >> "$LOGS/telegram-fallback.log" 2>&1 &
    echo $! > "$TG_FB_PID_FILE"
    echo "  ✓ telegram-fallback started (PID $!)"
    fi
  fi

  # ── channel suppression monitor (local-only) ───────────────────────
  CH_MON_PID_FILE="$RUN/channel-suppression-monitor.pid"
  if [[ "${ENABLE_TELEGRAM:-false}" == "true" || "${ENABLE_WHATSAPP:-false}" == "true" || "${ENABLE_DISCORD:-false}" == "true" || "${ENABLE_SLACK:-false}" == "true" || "${ENABLE_MATTERMOST:-false}" == "true" || "${ENABLE_MATRIX:-false}" == "true" || "${ENABLE_IRC:-false}" == "true" || "${ENABLE_WEBHOOK:-false}" == "true" || "${ENABLE_EMAIL:-false}" == "true" ]]; then
    if [[ -f "$CH_MON_PID_FILE" ]] && kill -0 "$(cat "$CH_MON_PID_FILE")" 2>/dev/null; then
      echo "  ▸ channel-suppression-monitor already running (PID $(cat "$CH_MON_PID_FILE"))"
    else
      chmod +x "$BIN/channel_suppression_monitor.py" 2>/dev/null || true
      INSTALL_DIR="$INSTALL_DIR" UNICLAW_DEPLOY_MODE="local" \
        "$VENV/bin/python3" "$BIN/channel_suppression_monitor.py" \
        >> "$LOGS/channel-suppression.log" 2>&1 &
      echo $! > "$CH_MON_PID_FILE"
      echo "  ✓ channel-suppression-monitor started (PID $!)"
    fi
  fi

echo ""
echo "  Use $INSTALL_DIR/bin/logs to tail logs, $INSTALL_DIR/bin/status to check health."
STARTSCRIPT
}

_write_telegram_fallback_script() {
  local src_script="$SCRIPT_DIR/scripts/telegram_fallback.py"
  if [[ ! -f "$src_script" ]]; then
    die "Missing fallback script source: $src_script"
  fi
  cp "$src_script" "$BIN_DIR/telegram_fallback.py"
  chmod +x "$BIN_DIR/telegram_fallback.py"
}

_write_channel_suppression_monitor_script() {
  local src_script="$SCRIPT_DIR/scripts/channel_suppression_monitor.py"
  if [[ ! -f "$src_script" ]]; then
    die "Missing suppression monitor source: $src_script"
  fi
  cp "$src_script" "$BIN_DIR/channel_suppression_monitor.py"
  chmod +x "$BIN_DIR/channel_suppression_monitor.py"
}

_write_stop_script() {
  {
    printf '#!/usr/bin/env bash\n'
    printf '# Stop vehicle-service and zeroclaw (generated by install-local.sh)\n'
    printf 'INSTALL_DIR=%s\n' "$(printf '%q' "$INSTALL_DIR")"
  } > "$BIN_DIR/stop"
  cat >> "$BIN_DIR/stop" <<'STOPSCRIPT'
# -----------------------------------------------------------------------
set -uo pipefail

RUN="$INSTALL_DIR/run"

_stop_service() {
  local name="$1" pid_file="$RUN/$1.pid" port="${2:-}"
  if [[ -f "$pid_file" ]]; then
    local pid; pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" && echo "  ✓ $name stopped (PID $pid)"
      # Wait up to 3 s for graceful exit, then force-kill
      local waited=0
      while kill -0 "$pid" 2>/dev/null && [[ $waited -lt 6 ]]; do
        sleep 0.5; waited=$((waited + 1))
      done
      if kill -0 "$pid" 2>/dev/null; then
        kill -9 "$pid" 2>/dev/null && echo "  ✓ $name force-killed (PID $pid)" || true
      fi
    else
      echo "  ▸ $name was not running"
    fi
    rm -f "$pid_file"
  else
    echo "  ▸ $name: no PID file found"
  fi
  # Kill any orphaned process still holding the port (handles stale PID files
  # and uvicorn worker processes that outlive their parent)
  if [[ -n "$port" ]]; then
    local orphan; orphan="$(lsof -ti :"$port" 2>/dev/null || true)"
    if [[ -n "$orphan" ]]; then
      kill $orphan 2>/dev/null && echo "  ✓ $name orphan on :$port killed (PID $orphan)" || true
    fi
  fi
}

_stop_service "zeroclaw"
_stop_service "command-router"    8200
_stop_service "telegram-fallback"
_stop_service "channel-suppression-monitor"
_stop_service "ollama"
_stop_service "vehicle-service"   8100

# Sweep for any orphaned processes not tracked by PID files.
# This catches stale instances left by interrupted starts (e.g. the wizard
# calling bin/start while a previous instance is still shutting down).
pkill -TERM -f "zeroclaw --config-dir" 2>/dev/null && sleep 0.5 || true
pkill -9    -f "zeroclaw --config-dir" 2>/dev/null || true
pkill -TERM -f "telegram_fallback.py"  2>/dev/null || true
pkill -TERM -f "channel_suppression_monitor.py" 2>/dev/null || true
STOPSCRIPT
}

_write_status_script() {
  {
    printf '#!/usr/bin/env bash\n'
    printf '# Show status of vehicle-service and zeroclaw (generated by install-local.sh)\n'
    printf 'INSTALL_DIR=%s\n' "$(printf '%q' "$INSTALL_DIR")"
  } > "$BIN_DIR/status"
  cat >> "$BIN_DIR/status" <<'STATUSSCRIPT'
# -----------------------------------------------------------------------
set -uo pipefail

RUN="$INSTALL_DIR/run"
GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; NC='\033[0m'
STRICT=0
if [[ "${1:-}" == "--strict" ]]; then
  STRICT=1
fi

# shellcheck source=/dev/null
if [[ -f "$INSTALL_DIR/.env" ]]; then
  source "$INSTALL_DIR/.env"
fi

FAILURES=0

_check() {
  local name="$1" pid_file="$RUN/$1.pid" url="${2:-}" required="${3:-0}"
  if [[ -f "$pid_file" ]]; then
    local pid; pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      local health=""
      local ok=1
      if [[ -n "$url" ]]; then
        if curl -sf "$url" >/dev/null 2>&1; then
          health=" ${GREEN}(healthy)${NC}"
        else
          health=" ${YELLOW}(not responding)${NC}"
          ok=0
        fi
      fi
      printf "  ${GREEN}●${NC} %-20s running  PID %-6s%b\n" "$name" "$pid" "$health"
      if [[ "$required" == "1" ]] && [[ "$ok" == "0" ]]; then
        FAILURES=$((FAILURES + 1))
      fi
    else
      printf "  ${RED}●${NC} %-20s dead     (stale PID $pid)\n" "$name"
      rm -f "$pid_file"
      if [[ "$required" == "1" ]]; then
        FAILURES=$((FAILURES + 1))
      fi
    fi
  else
    printf "  ${RED}●${NC} %-20s stopped\n" "$name"
    if [[ "$required" == "1" ]]; then
      FAILURES=$((FAILURES + 1))
    fi
  fi
}

printf "\n"
_check vehicle-service "http://127.0.0.1:8100/health" "1"
_check zeroclaw        "http://127.0.0.1:3000/health" "1"

AI_MODE_CHECK="${AI_MODE:-anthropic}"
if [[ "$AI_MODE_CHECK" == "command" ]]; then
  _check command-router "http://127.0.0.1:8200/health" "1"
fi
if [[ "$AI_MODE_CHECK" == "gemma" ]]; then
  _check ollama "http://127.0.0.1:11434/api/tags" "1"
fi

if [[ "${ENABLE_TELEGRAM:-false}" == "true" ]]; then
  _check telegram-fallback "" "1"
else
  _check telegram-fallback
fi

if [[ "${ENABLE_TELEGRAM:-false}" == "true" || "${ENABLE_WHATSAPP:-false}" == "true" || "${ENABLE_DISCORD:-false}" == "true" || "${ENABLE_SLACK:-false}" == "true" || "${ENABLE_MATTERMOST:-false}" == "true" || "${ENABLE_MATRIX:-false}" == "true" || "${ENABLE_IRC:-false}" == "true" || "${ENABLE_WEBHOOK:-false}" == "true" || "${ENABLE_EMAIL:-false}" == "true" ]]; then
  _check channel-suppression-monitor "" "1"
else
  _check channel-suppression-monitor
fi
printf "\n"

if [[ "$STRICT" == "1" ]] && [[ "$FAILURES" -gt 0 ]]; then
  printf "  ${RED}✗ readiness checks failed (%s required service(s))${NC}\n\n" "$FAILURES"
  exit 1
fi
STATUSSCRIPT
}

_write_logs_script() {
  {
    printf '#!/usr/bin/env bash\n'
    printf '# Tail vehicle-service and zeroclaw logs (generated by install-local.sh)\n'
    printf 'INSTALL_DIR=%s\n' "$(printf '%q' "$INSTALL_DIR")"
  } > "$BIN_DIR/logs"
  cat >> "$BIN_DIR/logs" <<'LOGSSCRIPT'
# -----------------------------------------------------------------------
LOGS="$INSTALL_DIR/logs"

printf "── vehicle-service + zeroclaw logs (Ctrl-C to stop) ─────\n\n"
tail -f "$LOGS/vehicle-service.log" "$LOGS/zeroclaw.log" "$LOGS/command-router.log" "$LOGS/telegram-fallback.log" "$LOGS/channel-suppression.log" 2>/dev/null \
  || { echo "No log files yet — start services first with $INSTALL_DIR/bin/start"; exit 1; }
LOGSSCRIPT
}

_write_restart_script() {
  {
    printf '#!/usr/bin/env bash\n'
    printf '# Restart vehicle-service and zeroclaw (generated by install-local.sh)\n'
    printf 'INSTALL_DIR=%s\n' "$(printf '%q' "$INSTALL_DIR")"
  } > "$BIN_DIR/restart"
  cat >> "$BIN_DIR/restart" <<'RESTARTSCRIPT'
# -----------------------------------------------------------------------
"$INSTALL_DIR/bin/stop"
sleep 1
"$INSTALL_DIR/bin/start"
RESTARTSCRIPT
}

# ═════════════════════════════════════════════════════════════════════
# BACKGROUND SERVICE REGISTRATION
# ═════════════════════════════════════════════════════════════════════

_register_service() {
  case "$(uname -s)" in
    Darwin) _register_launchd ;;
    Linux)  _register_systemd ;;
    *)      warn "Auto-start not supported on this OS — start manually with ./bin/start" ;;
  esac
}

_register_launchd() {
  local label="com.uniclaw.local"
  local plist="$HOME/Library/LaunchAgents/$label.plist"

  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$label</string>
  <key>ProgramArguments</key>
  <array>
    <string>$BIN_DIR/start</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <false/>
  <key>StandardOutPath</key>
  <string>$LOGS_DIR/launchd.log</string>
  <key>StandardErrorPath</key>
  <string>$LOGS_DIR/launchd.log</string>
  <key>WorkingDirectory</key>
  <string>$INSTALL_DIR</string>
</dict>
</plist>
PLIST

  launchctl load -w "$plist" 2>/dev/null || launchctl bootstrap gui/"$(id -u)" "$plist" 2>/dev/null || true
  success "launchd agent registered — services will start on login"
  info "Remove with: launchctl remove $label && rm $plist"
}

_register_systemd() {
  local unit_dir="$HOME/.config/systemd/user"
  mkdir -p "$unit_dir"

  cat > "$unit_dir/uniclaw.service" <<UNIT
[Unit]
Description=UniClaw vehicle service
After=network-online.target
Wants=network-online.target

[Service]
Type=forking
WorkingDirectory=$INSTALL_DIR
ExecStart=$BIN_DIR/start
ExecStop=$BIN_DIR/stop
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
UNIT

  systemctl --user daemon-reload
  systemctl --user enable uniclaw.service
  success "systemd user service registered — will start on login"
  info "Start now:   systemctl --user start uniclaw"
  info "Remove with: systemctl --user disable uniclaw && rm $unit_dir/uniclaw.service"
}

# ═════════════════════════════════════════════════════════════════════
# RUNTIME COMMANDS
# ═════════════════════════════════════════════════════════════════════

cmd_start()   { "$BIN_DIR/start";   }
cmd_stop()    { "$BIN_DIR/stop";    }
cmd_restart() { "$BIN_DIR/restart"; }
cmd_status()  { "$BIN_DIR/status";  }
cmd_logs()    { "$BIN_DIR/logs";    }

cmd_uninstall() {
  warn "This will remove venv/, bin/, data/, logs/, run/ and deregister background services."
  read -rp "  Are you sure? (yes/N): " CONFIRM
  [[ "$CONFIRM" == "yes" ]] || { echo "Aborted."; exit 0; }

  # Stop first
  [[ -f "$BIN_DIR/stop" ]] && "$BIN_DIR/stop" 2>/dev/null || true

  # Deregister services
  local label="com.uniclaw.local"
  launchctl remove "$label" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$label.plist" 2>/dev/null || true
  systemctl --user disable uniclaw 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/uniclaw.service" 2>/dev/null || true

  rm -rf "$VENV_DIR" "$BIN_DIR" "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR"
  warn "Removed generated files. .env and secrets/ are preserved."
}

# ═════════════════════════════════════════════════════════════════════
# FRESH INSTALL — stop everything, wipe install dir, re-run setup
# ═════════════════════════════════════════════════════════════════════

cmd_fresh() {
  # ── Step 1: Stop all services gracefully, kill stragglers, free ports ──
  step "─" "Stopping running services"

  # Graceful stop via generated bin/stop (if it exists)
  if [[ -x "$BIN_DIR/stop" ]]; then
    "$BIN_DIR/stop" 2>/dev/null || true
    sleep 2
  fi

  # Kill any process still holding a tracked PID file
  for _pidfile in "$RUN_DIR"/*.pid; do
    [[ -f "$_pidfile" ]] || continue
    local _stale_pid; _stale_pid="$(cat "$_pidfile" 2>/dev/null)" || continue
    if kill -0 "$_stale_pid" 2>/dev/null; then
      warn "Force-killing stale process PID $_stale_pid ($(basename "$_pidfile"))"
      kill -9 "$_stale_pid" 2>/dev/null || true
    fi
    rm -f "$_pidfile"
  done

  # Kill any uniclaw/zeroclaw/ollama processes not tracked by a PID file
  for _pat in "uniclaw.main" "entrypoint.py" "zeroclaw" "telegram_fallback" "channel_suppression_monitor" "ollama serve"; do
    local _pids; _pids="$(pgrep -f "$_pat" 2>/dev/null || true)"
    if [[ -n "$_pids" ]]; then
      echo "$_pids" | while read -r _p; do
        warn "Force-killing untracked process PID $_p ($_pat)"
        kill -9 "$_p" 2>/dev/null || true
      done
    fi
  done

  sleep 1

  # Confirm ports are free
  for _port in 8100 3000 11434 8200; do
    if lsof -i :"$_port" -P -n >/dev/null 2>&1; then
      local _blocker; _blocker="$(lsof -ti :"$_port" 2>/dev/null || true)"
      warn "Port $_port still occupied by PID $_blocker — force-killing"
      kill -9 "$_blocker" 2>/dev/null || true
      sleep 1
      if lsof -i :"$_port" -P -n >/dev/null 2>&1; then
        die "Port $_port cannot be freed — aborting fresh install"
      fi
    fi
  done
  success "All ports are free"

  # ── Step 2: Delete the working directory ──────────────────────────
  step "─" "Removing install directory: $INSTALL_DIR"
  if [[ "$INSTALL_DIR" == "$SCRIPT_DIR" ]]; then
    # Install dir is the repo itself — only remove generated subdirs, not the whole repo
    warn "Install dir is the repo root — removing only generated subdirs (venv/ bin/ data/ logs/ run/)"
    rm -rf "$VENV_DIR" "$BIN_DIR" "$DATA_DIR" "$LOGS_DIR" "$RUN_DIR"
  else
    rm -rf "$INSTALL_DIR"
  fi
  success "Install directory removed"

  # ── Step 3: Fresh setup ───────────────────────────────────────────
  step "─" "Starting fresh install"
  cmd_setup
}

# ═════════════════════════════════════════════════════════════════════
# ADD PROVIDER / ADD CHANNEL — targeted update without full reinstall
# ═════════════════════════════════════════════════════════════════════

# Safely upsert KEY=VALUE into an env file (updates in-place or appends).
# Any pre-existing _ENCRYPTED variant is removed first so the encryptor
# can re-encrypt the fresh plaintext value on the next run.
# Usage: _upsert_env_line_local KEY VALUE FILE
_upsert_env_line_local() {
  local key="$1" val="$2" file="$3"
  python_bin - "$key" "$val" "$file" << 'PYEOF'
import sys, re
key, val, path = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path).read()
enc_key = key + '_ENCRYPTED'
text = re.sub(
    rf'^{re.escape(enc_key)}=.*\n(# {re.escape(key)} removed[^\n]*\n)?',
    '', text, flags=re.MULTILINE)
pattern = rf'^{re.escape(key)}=.*$'
replacement = f'{key}={val}'
if re.search(pattern, text, flags=re.MULTILINE):
    text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
else:
    text = text.rstrip('\n') + '\n' + replacement + '\n'
open(path, 'w').write(text)
PYEOF
}

# Blanks the listed env keys in-place (zeros value, removes _ENCRYPTED variants).
# Only modifies keys that already exist in the file — does not add new ones.
# Usage: _clear_env_keys FILE KEY [KEY ...]
_clear_env_keys() {
  local file="$1"; shift
  python_bin - "$file" "$@" << 'PYEOF'
import sys, re
path = sys.argv[1]
keys = sys.argv[2:]
text = open(path).read()
for key in keys:
    enc_key = key + '_ENCRYPTED'
    text = re.sub(
        rf'^{re.escape(enc_key)}=.*\n(# {re.escape(key)} removed[^\n]*\n)?',
        '', text, flags=re.MULTILINE)
    text = re.sub(rf'^{re.escape(key)}=.*$', f'{key}=', text, flags=re.MULTILINE)
open(path, 'w').write(text)
PYEOF
}

# ── Shared interactive provider configure ──────────────────────────────────
# Usage: _local_configure_provider <env_file>
# Prompts user to pick a provider and writes credentials via _upsert_env_line_local.
# Interactive output (menus, prompts, success messages) is redirected to stderr so the
# function can be called as:  slug=$(_local_configure_provider env_file)
# and the captured value will be ONLY the slug, not the menu text.
_local_configure_provider() {
  local env_file="$1"
  local _prov
  {
  printf "\n  ${DIM}── Vehicle provider ──${NC}\n"
  printf "    ${BOLD}Asian brands:${NC}\n"
  printf "      1) Kia Connect     2) Hyundai/Genesis  3) Toyota\n"
  printf "      4) Honda           5) Nissan           6) Mazda\n"
  printf "      7) Subaru\n"
  printf "    ${BOLD}European brands:${NC}\n"
  printf "      8) BMW             9) Mercedes-Benz   10) Audi\n"
  printf "     11) Volkswagen     12) Porsche         13) Volvo\n"
  printf "     14) Renault        15) Polestar        16) Skoda\n"
  printf "     17) SEAT           18) CUPRA           19) Stellantis\n"
  printf "    ${BOLD}American brands:${NC}\n"
  printf "     20) Tesla (Fleet)  21) Ford            22) Chevrolet/GM\n"
  printf "     23) Rivian         24) Lucid           25) Tesla Personal\n"
  printf "    ${BOLD}Chinese brands:${NC}\n"
  printf "     26) BYD            27) NIO             28) XPeng\n"
  printf "    ${BOLD}Other:${NC}\n"
  printf "     29) Jaguar/Land Rover\n"
  printf "     30) Demo mode (fake vehicles) / skip for now\n"
  ask "Choice" "30"
  _prov="$REPLY"

  case "$_prov" in
    1)  printf "\n  ${DIM}── Kia Connect USA ──${NC}\n"
        ask "Email"; local _email="$REPLY"
        ask_secret "Password"; local _pass="$REPLY"
        ask "OTP delivery (EMAIL or SMS)" "EMAIL"; local _otp="$REPLY"
        _upsert_env_line_local "KIA_USERNAME"        "$_email" "$env_file"
        _upsert_env_line_local "KIA_PASSWORD"        "$_pass"  "$env_file"
        _upsert_env_line_local "KIA_VEHICLE_ID"      ""        "$env_file"
        _upsert_env_line_local "KIA_OTP_NOTIFY_TYPE" "$_otp"   "$env_file"
        success "Kia Connect configured" ;;
    2)  printf "\n  ${DIM}── Hyundai / Genesis ──${NC}\n"
        ask "Email"; local _email="$REPLY"
        ask_secret "Password"; local _pass="$REPLY"
        ask "Brand (1=Kia,2=Hyundai,3=Genesis)" "2"; local _brand="$REPLY"
        ask "Region (1=Europe,2=Canada,3=USA,4=China,5=Australia)" "3"; local _region="$REPLY"
        ask_secret "PIN"; local _pin="$REPLY"
        _upsert_env_line_local "HYUNDAI_KIA_USERNAME" "$_email"  "$env_file"
        _upsert_env_line_local "HYUNDAI_KIA_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "HYUNDAI_KIA_BRAND"    "$_brand"  "$env_file"
        _upsert_env_line_local "HYUNDAI_KIA_REGION"   "$_region" "$env_file"
        _upsert_env_line_local "HYUNDAI_KIA_PIN"      "$_pin"    "$env_file"
        success "Hyundai/Genesis configured" ;;
    3)  printf "\n  ${DIM}── Toyota ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Region (NA, EU, JP)" "NA"; local _region="$REPLY"
        _upsert_env_line_local "TOYOTA_USERNAME" "$_email"  "$env_file"
        _upsert_env_line_local "TOYOTA_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "TOYOTA_REGION"   "$_region" "$env_file"
        success "Toyota configured" ;;
    4)  printf "\n  ${DIM}── Honda ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Region (NA, EU)" "NA"; local _region="$REPLY"
        _upsert_env_line_local "HONDA_USERNAME" "$_email"  "$env_file"
        _upsert_env_line_local "HONDA_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "HONDA_REGION"   "$_region" "$env_file"
        success "Honda configured" ;;
    5)  printf "\n  ${DIM}── Nissan ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Region (US, EU, JP, AU)" "US"; local _region="$REPLY"
        _upsert_env_line_local "NISSAN_USERNAME" "$_email"  "$env_file"
        _upsert_env_line_local "NISSAN_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "NISSAN_REGION"   "$_region" "$env_file"
        success "Nissan configured" ;;
    6)  printf "\n  ${DIM}── Mazda ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Region (MNAO, MME, MJO)" "MNAO"; local _region="$REPLY"
        _upsert_env_line_local "MAZDA_EMAIL"    "$_email"  "$env_file"
        _upsert_env_line_local "MAZDA_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "MAZDA_REGION"   "$_region" "$env_file"
        success "Mazda configured" ;;
    7)  printf "\n  ${DIM}── Subaru ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask_secret "PIN"; local _pin="$REPLY"; ask "Device name" "UniClaw"; local _dev="$REPLY"
        _upsert_env_line_local "SUBARU_USERNAME"    "$_email" "$env_file"
        _upsert_env_line_local "SUBARU_PASSWORD"    "$_pass"  "$env_file"
        _upsert_env_line_local "SUBARU_DEVICE_ID"   ""        "$env_file"
        _upsert_env_line_local "SUBARU_PIN"         "$_pin"   "$env_file"
        _upsert_env_line_local "SUBARU_DEVICE_NAME" "$_dev"   "$env_file"
        success "Subaru configured" ;;
    8)  printf "\n  ${DIM}── BMW / Mini ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Region (NORTH_AMERICA, REST_OF_WORLD, CHINA)" "NORTH_AMERICA"; local _region="$REPLY"
        _upsert_env_line_local "BMW_USERNAME" "$_email"  "$env_file"
        _upsert_env_line_local "BMW_PASSWORD" "$_pass"   "$env_file"
        _upsert_env_line_local "BMW_REGION"   "$_region" "$env_file"
        success "BMW configured" ;;
    9)  printf "\n  ${DIM}── Mercedes-Benz ──${NC}\n"
        info "Requires Mercedes Developer API credentials (developer.mercedes-benz.com)"
        ask "Client ID"; local _cid="$REPLY"; ask_secret "Client secret"; local _csec="$REPLY"
        ask_secret "Access token"; local _tok="$REPLY"; ask_secret "Refresh token (optional)"; local _ref="$REPLY"
        _upsert_env_line_local "MERCEDES_CLIENT_ID"     "$_cid"  "$env_file"
        _upsert_env_line_local "MERCEDES_CLIENT_SECRET" "$_csec" "$env_file"
        _upsert_env_line_local "MERCEDES_ACCESS_TOKEN"  "$_tok"  "$env_file"
        _upsert_env_line_local "MERCEDES_REFRESH_TOKEN" "$_ref"  "$env_file"
        success "Mercedes-Benz configured" ;;
    10) printf "\n  ${DIM}── Audi ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Country code" "US"; local _country="$REPLY"; ask_secret "S-PIN"; local _pin="$REPLY"
        _upsert_env_line_local "AUDI_USERNAME" "$_email"   "$env_file"
        _upsert_env_line_local "AUDI_PASSWORD" "$_pass"    "$env_file"
        _upsert_env_line_local "AUDI_COUNTRY"  "$_country" "$env_file"
        _upsert_env_line_local "AUDI_SPIN"     "$_pin"     "$env_file"
        success "Audi configured" ;;
    11) printf "\n  ${DIM}── Volkswagen ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "VOLKSWAGEN_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "VOLKSWAGEN_PASSWORD" "$_pass"  "$env_file"
        success "Volkswagen configured" ;;
    12) printf "\n  ${DIM}── Porsche ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "PORSCHE_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "PORSCHE_PASSWORD" "$_pass"  "$env_file"
        success "Porsche configured" ;;
    13) printf "\n  ${DIM}── Volvo ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "VCC API key (optional)" ""; local _vcc="$REPLY"
        _upsert_env_line_local "VOLVO_USERNAME"    "$_email" "$env_file"
        _upsert_env_line_local "VOLVO_PASSWORD"    "$_pass"  "$env_file"
        _upsert_env_line_local "VOLVO_VCC_API_KEY" "$_vcc"   "$env_file"
        success "Volvo configured" ;;
    14) printf "\n  ${DIM}── Renault ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Locale" "en_US"; local _locale="$REPLY"; ask "Account ID (optional)" ""; local _acct="$REPLY"
        _upsert_env_line_local "RENAULT_USERNAME"   "$_email"  "$env_file"
        _upsert_env_line_local "RENAULT_PASSWORD"   "$_pass"   "$env_file"
        _upsert_env_line_local "RENAULT_LOCALE"     "$_locale" "$env_file"
        _upsert_env_line_local "RENAULT_ACCOUNT_ID" "$_acct"   "$env_file"
        success "Renault configured" ;;
    15) printf "\n  ${DIM}── Polestar ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "POLESTAR_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "POLESTAR_PASSWORD" "$_pass"  "$env_file"
        success "Polestar configured" ;;
    16) printf "\n  ${DIM}── Skoda ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "SKODA_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "SKODA_PASSWORD" "$_pass"  "$env_file"
        success "Skoda configured" ;;
    17) printf "\n  ${DIM}── SEAT ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "SEAT_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "SEAT_PASSWORD" "$_pass"  "$env_file"
        success "SEAT configured" ;;
    18) printf "\n  ${DIM}── CUPRA ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "CUPRA_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "CUPRA_PASSWORD" "$_pass"  "$env_file"
        success "CUPRA configured" ;;
    19) printf "\n  ${DIM}── Stellantis ──${NC}\n"
        info "Covers Citroen, Peugeot, DS, Opel, Vauxhall, Fiat, Jeep, Alfa Romeo"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "Brand (citroen,peugeot,ds,opel,vauxhall,fiat,jeep,alfaromeo)" "peugeot"; local _brand="$REPLY"
        ask "Client ID"; local _cid="$REPLY"; ask_secret "Client secret"; local _csec="$REPLY"
        _upsert_env_line_local "STELLANTIS_USERNAME"      "$_email" "$env_file"
        _upsert_env_line_local "STELLANTIS_PASSWORD"      "$_pass"  "$env_file"
        _upsert_env_line_local "STELLANTIS_BRAND"         "$_brand" "$env_file"
        _upsert_env_line_local "STELLANTIS_CLIENT_ID"     "$_cid"   "$env_file"
        _upsert_env_line_local "STELLANTIS_CLIENT_SECRET" "$_csec"  "$env_file"
        success "Stellantis configured" ;;
    20) printf "\n  ${DIM}── Tesla (Fleet API) ──${NC}\n"
        info "Requires a developer app registered at developer.tesla.com"
        ask "Client ID"; local _cid="$REPLY"
        ask_secret "Client secret"; local _csec="$REPLY"
        ask "Fleet region (NA, EU, CN)" "NA"; local _reg="$REPLY"
        ask "App domain (from developer.tesla.com, without https://)"; local _dom="$REPLY"
        # Strip accidental https:// prefix
        _dom="${_dom#https://}"; _dom="${_dom#http://}"
        _upsert_env_line_local "TESLA_CLIENT_ID"     "$_cid"  "$env_file"
        _upsert_env_line_local "TESLA_CLIENT_SECRET" "$_csec" "$env_file"
        _upsert_env_line_local "TESLA_FLEET_REGION"  "$_reg"  "$env_file"
        _upsert_env_line_local "TESLA_APP_DOMAIN"    "$_dom"  "$env_file"
        # If the public key is already live at the Cloudflare Worker, skip
        # key generation and the deploy prompt — Worker is already configured.
        local _worker_url="https://${_dom}/.well-known/appspecific/com.tesla.3p.public-key.pem"
        local _key_dir="$INSTALL_DIR/secrets"
        local _priv="$_key_dir/tesla_private.pem"
        local _pub="$_key_dir/tesla_public.pem"
        if curl -sf --max-time 5 "$_worker_url" 2>/dev/null | grep -q "BEGIN PUBLIC KEY"; then
          success "Public key already deployed at ${_dom} — skipping"
        else
          # Not deployed yet. Public key cached locally; private key is ephemeral
          # (generated into a tmp file and deleted immediately — never persisted).
          mkdir -p "$_key_dir"
          if [[ ! -f "$_pub" ]]; then
            local _tmp_priv
            _tmp_priv=$(mktemp)
            openssl ecparam -name prime256v1 -genkey -noout -out "$_tmp_priv" 2>/dev/null \
                && openssl ec -in "$_tmp_priv" -pubout -out "$_pub" 2>/dev/null || true
            rm -f "$_tmp_priv"
          fi
          if [[ -f "$_pub" ]]; then
            printf "\n  ${YELLOW}${BOLD}Deploy this public key to your Cloudflare Worker at:${NC}\n"
            printf "  ${DIM}GET /.well-known/appspecific/com.tesla.3p.public-key.pem${NC}\n\n"
            cat "$_pub"
            printf "\n  Then press Enter to continue.\n"
            read -r
          fi
        fi
        success "Tesla (Fleet) configured — browser login will run after service starts" ;;
    21) printf "\n  ${DIM}── Ford (FordPass) ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "VIN (optional)" ""; local _vin="$REPLY"
        _upsert_env_line_local "FORD_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "FORD_PASSWORD" "$_pass"  "$env_file"
        _upsert_env_line_local "FORD_VIN"      "$_vin"   "$env_file"
        success "Ford configured" ;;
    22) printf "\n  ${DIM}── Chevrolet / GM (OnStar) ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask_secret "PIN"; local _pin="$REPLY"; ask "VIN (optional)" ""; local _vin="$REPLY"
        _upsert_env_line_local "ONSTAR_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "ONSTAR_PASSWORD" "$_pass"  "$env_file"
        _upsert_env_line_local "ONSTAR_PIN"      "$_pin"   "$env_file"
        _upsert_env_line_local "ONSTAR_VIN"      "$_vin"   "$env_file"
        success "GM/OnStar configured" ;;
    23) printf "\n  ${DIM}── Rivian ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        ask "OTP delivery (EMAIL or SMS)" "EMAIL"; local _otp="$REPLY"
        _upsert_env_line_local "RIVIAN_USERNAME"        "$_email" "$env_file"
        _upsert_env_line_local "RIVIAN_PASSWORD"        "$_pass"  "$env_file"
        _upsert_env_line_local "RIVIAN_OTP_NOTIFY_TYPE" "$_otp"   "$env_file"
        success "Rivian configured" ;;
    24) printf "\n  ${DIM}── Lucid Motors ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "LUCID_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "LUCID_PASSWORD" "$_pass"  "$env_file"
        success "Lucid configured" ;;
    25) printf "\n  ${DIM}── Tesla Personal Account ──${NC}\n"
        info "Uses your tesla.com account — enables Powerwall and vehicle control"
        ask "Email (tesla.com)"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "TESLA_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "TESLA_PASSWORD" "$_pass"  "$env_file"
        success "Tesla Personal Account configured" ;;
    26) printf "\n  ${DIM}── BYD ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "BYD_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "BYD_PASSWORD" "$_pass"  "$env_file"
        success "BYD configured" ;;
    27) printf "\n  ${DIM}── NIO ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "NIO_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "NIO_PASSWORD" "$_pass"  "$env_file"
        success "NIO configured" ;;
    28) printf "\n  ${DIM}── XPeng ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "XPENG_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "XPENG_PASSWORD" "$_pass"  "$env_file"
        success "XPeng configured" ;;
    29) printf "\n  ${DIM}── Jaguar / Land Rover ──${NC}\n"
        ask "Email"; local _email="$REPLY"; ask_secret "Password"; local _pass="$REPLY"
        _upsert_env_line_local "JLR_USERNAME" "$_email" "$env_file"
        _upsert_env_line_local "JLR_PASSWORD" "$_pass"  "$env_file"
        success "Jaguar/Land Rover configured" ;;
    *)  info "Skipping vehicle provider — add credentials to $env_file manually when ready"
        info "(See .env.example for all supported env var names)" ;;
  esac
  } >&2  # All interactive output → stderr; keeps stdout clean for slug capture

  # Echo the provider slug that was configured (used by setup to pass to auth completion)
  case "$_prov" in
    1) echo "kia" ;;
    2) echo "hyundai_kia" ;;
    3) echo "toyota" ;;
    4) echo "honda" ;;
    5) echo "nissan" ;;
    6) echo "mazda" ;;
    7) echo "subaru" ;;
    8) echo "bmw" ;;
    9) echo "mercedes" ;;
    10) echo "audi" ;;
    11) echo "volkswagen" ;;
    12) echo "porsche" ;;
    13) echo "volvo" ;;
    14) echo "renault" ;;
    15) echo "polestar" ;;
    16) echo "skoda" ;;
    17) echo "seat" ;;
    18) echo "cupra" ;;
    19) echo "stellantis" ;;
    20) echo "tesla_fleet" ;;
    21) echo "ford" ;;
    22) echo "onstar" ;;
    23) echo "rivian" ;;
    24) echo "lucid" ;;
    25) echo "tesla_personal" ;;
    26) echo "byd" ;;
    27) echo "nio" ;;
    28) echo "xpeng" ;;
    29) echo "jlr" ;;
    30) echo "demo" ;;
    *) echo "" ;;  # no provider selected
  esac
}

# ── Shared interactive channel configure ───────────────────────────────────
# Usage: _local_configure_channels <env_file>
# Prompts user to pick one or more channels and writes config via _upsert_env_line_local.
# Interactive output is redirected to stderr so it doesn't pollute any caller's stdout
# capture, consistent with _local_configure_provider.
_local_configure_channels() {
  local env_file="$1"
  {
  printf "\n  ${DIM}── Messaging channels ──${NC}\n"
  printf "      1) WhatsApp Web         2) Telegram\n"
  printf "      3) Discord              4) Slack\n"
  printf "      5) Matrix               6) Mattermost\n"
  printf "      7) IRC                  8) Lark\n"
  printf "      9) Email               10) Webhook\n"
  printf "     11) WhatsApp Business   12) None / configure later\n"
  ask "Enter channel numbers (comma-separated, e.g. 2,4)" "2"
  local _input="$REPLY"

  local _ch_num
  IFS=',' read -ra _ch_nums <<< "$_input"
  for _ch_num in "${_ch_nums[@]}"; do
    _ch_num=$(echo "$_ch_num" | tr -d ' ')
    case "$_ch_num" in
      1)  printf "\n  ${DIM}── WhatsApp Web ──${NC}\n"
          ask "Phone number (digits only, with country code, no +)"; local _phone="$REPLY"
          _upsert_env_line_local "ENABLE_WHATSAPP"       "true"     "$env_file"
          _upsert_env_line_local "WHATSAPP_PHONE"        "$_phone"  "$env_file"
          _upsert_env_line_local "WHATSAPP_ALLOWED"      "+$_phone" "$env_file"
          _upsert_env_line_local "WHATSAPP_ALLOWED_CHAT" ""         "$env_file"
          success "WhatsApp Web configured" ;;
      2)  printf "\n  ${DIM}── Telegram ──${NC}\n"
          ask_secret "Bot token (from @BotFather)"; local _tok="$REPLY"
          ask "Your Telegram user ID or @username"; local _user="$REPLY"
          _upsert_env_line_local "ENABLE_TELEGRAM"       "true"   "$env_file"
          _upsert_env_line_local "TELEGRAM_BOT_TOKEN"    "$_tok"  "$env_file"
          _upsert_env_line_local "TELEGRAM_ALLOWED_USER" "$_user" "$env_file"
          success "Telegram configured" ;;
      3)  printf "\n  ${DIM}── Discord ──${NC}\n"
          ask_secret "Bot token"; local _tok="$REPLY"
          ask "Allowed user IDs (comma-separated)"; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_DISCORD"        "true"    "$env_file"
          _upsert_env_line_local "DISCORD_BOT_TOKEN"     "$_tok"   "$env_file"
          _upsert_env_line_local "DISCORD_ALLOWED_USERS" "$_users" "$env_file"
          success "Discord configured" ;;
      4)  printf "\n  ${DIM}── Slack ──${NC}\n"
          ask_secret "Bot token (xoxb-...)"; local _bot="$REPLY"
          ask_secret "App-level token (xapp-...)"; local _app="$REPLY"
          ask "Allowed user IDs (optional)" ""; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_SLACK"        "true"    "$env_file"
          _upsert_env_line_local "SLACK_BOT_TOKEN"     "$_bot"   "$env_file"
          _upsert_env_line_local "SLACK_APP_TOKEN"     "$_app"   "$env_file"
          _upsert_env_line_local "SLACK_ALLOWED_USERS" "$_users" "$env_file"
          success "Slack configured" ;;
      5)  printf "\n  ${DIM}── Matrix ──${NC}\n"
          ask "Homeserver URL" "https://matrix.org"; local _home="$REPLY"
          ask_secret "Access token"; local _tok="$REPLY"
          ask "Allowed users (@user:server, comma-separated)"; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_MATRIX"        "true"    "$env_file"
          _upsert_env_line_local "MATRIX_HOMESERVER"    "$_home"  "$env_file"
          _upsert_env_line_local "MATRIX_ACCESS_TOKEN"  "$_tok"   "$env_file"
          _upsert_env_line_local "MATRIX_ALLOWED_USERS" "$_users" "$env_file"
          success "Matrix configured" ;;
      6)  printf "\n  ${DIM}── Mattermost ──${NC}\n"
          ask "Server URL (https://your-mattermost.example.com)"; local _url="$REPLY"
          ask_secret "Bot token"; local _tok="$REPLY"
          ask "Allowed user IDs (optional)" ""; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_MATTERMOST"        "true"    "$env_file"
          _upsert_env_line_local "MATTERMOST_URL"           "$_url"   "$env_file"
          _upsert_env_line_local "MATTERMOST_TOKEN"         "$_tok"   "$env_file"
          _upsert_env_line_local "MATTERMOST_ALLOWED_USERS" "$_users" "$env_file"
          success "Mattermost configured" ;;
      7)  printf "\n  ${DIM}── IRC ──${NC}\n"
          ask "Server" "irc.libera.chat"; local _srv="$REPLY"
          ask "Port" "6697"; local _port="$REPLY"
          ask "Nick" "uniclaw-bot"; local _nick="$REPLY"
          ask "Channels (comma-separated)" "#uniclaw"; local _chans="$REPLY"
          ask "Allowed nicks (optional)" ""; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_IRC"        "true"   "$env_file"
          _upsert_env_line_local "IRC_SERVER"        "$_srv"  "$env_file"
          _upsert_env_line_local "IRC_PORT"          "$_port" "$env_file"
          _upsert_env_line_local "IRC_NICK"          "$_nick" "$env_file"
          _upsert_env_line_local "IRC_CHANNELS"      "$_chans" "$env_file"
          _upsert_env_line_local "IRC_ALLOWED_USERS" "$_users" "$env_file"
          success "IRC configured" ;;
      8)  printf "\n  ${DIM}── Lark / Feishu ──${NC}\n"
          ask "App ID"; local _id="$REPLY"; ask_secret "App secret"; local _sec="$REPLY"
          ask "Allowed user IDs (optional)" ""; local _users="$REPLY"
          _upsert_env_line_local "ENABLE_LARK"        "true"    "$env_file"
          _upsert_env_line_local "LARK_APP_ID"        "$_id"    "$env_file"
          _upsert_env_line_local "LARK_APP_SECRET"    "$_sec"   "$env_file"
          _upsert_env_line_local "LARK_ALLOWED_USERS" "$_users" "$env_file"
          success "Lark configured" ;;
      9)  printf "\n  ${DIM}── Email (IMAP + SMTP) ──${NC}\n"
          ask "IMAP host" "imap.gmail.com"; local _imap="$REPLY"
          ask "SMTP host" "smtp.gmail.com"; local _smtp="$REPLY"
          ask "Email address"; local _user="$REPLY"
          ask_secret "Password (or app password)"; local _pass="$REPLY"
          ask "Allowed sender addresses (comma-separated)"; local _senders="$REPLY"
          _upsert_env_line_local "ENABLE_EMAIL"          "true"      "$env_file"
          _upsert_env_line_local "EMAIL_IMAP_HOST"       "$_imap"    "$env_file"
          _upsert_env_line_local "EMAIL_SMTP_HOST"       "$_smtp"    "$env_file"
          _upsert_env_line_local "EMAIL_USERNAME"        "$_user"    "$env_file"
          _upsert_env_line_local "EMAIL_PASSWORD"        "$_pass"    "$env_file"
          _upsert_env_line_local "EMAIL_ALLOWED_SENDERS" "$_senders" "$env_file"
          success "Email configured" ;;
      10) printf "\n  ${DIM}── Webhook ──${NC}\n"
          ask "Port" "8080"; local _port="$REPLY"
          ask_secret "Webhook secret (for HMAC verification)"; local _sec="$REPLY"
          _upsert_env_line_local "ENABLE_WEBHOOK" "true"   "$env_file"
          _upsert_env_line_local "WEBHOOK_SECRET" "$_sec"  "$env_file"
          _upsert_env_line_local "WEBHOOK_PORT"   "$_port" "$env_file"
          success "Webhook configured" ;;
      11) printf "\n  ${DIM}── WhatsApp Business (Meta Cloud API) ──${NC}\n"
          ask_secret "Permanent access token"; local _tok="$REPLY"
          ask "Phone number ID"; local _pid="$REPLY"
          ask "Verify token (for webhook validation)"; local _verify="$REPLY"
          _upsert_env_line_local "ENABLE_WHATSAPP_BUSINESS"   "true"    "$env_file"
          _upsert_env_line_local "WHATSAPP_BUSINESS_TOKEN"    "$_tok"   "$env_file"
          _upsert_env_line_local "WHATSAPP_BUSINESS_PHONE_ID" "$_pid"   "$env_file"
          _upsert_env_line_local "WHATSAPP_VERIFY_TOKEN"      "$_verify" "$env_file"
          success "WhatsApp Business configured" ;;
      12|"") info "Skipping channel — add credentials to $env_file manually when ready" ;;
      *)  warn "Unknown channel number: $_ch_num — skipping" ;;
    esac
  done
  } >&2  # All interactive output → stderr
}

cmd_add_provider() {
  local env_file="$INSTALL_DIR/.env"

  if [[ ! -f "$env_file" ]]; then
    die "No .env at $env_file — run a fresh setup first"
  fi
  if [[ ! -f "$VENV_DIR/bin/python3" ]]; then
    die "Python environment not found at $VENV_DIR — run a fresh setup first"
  fi

  step "─" "Adding a vehicle provider"

  local _add_slug
  _add_slug=$(_local_configure_provider "$env_file")

  # Re-encrypt
  step "─" "Re-encrypting credentials"
  _local_migrate_and_encrypt_env "$env_file"
  success "Credentials encrypted"

  # Restart services so the new provider is loaded before auth
  if [[ -f "$RUN_DIR/vehicle_api.pid" ]] || pgrep -f "uniclaw" >/dev/null 2>&1; then
    info "Restarting services to load new provider..."
    # shellcheck disable=SC2015
    [[ -x "$BIN_DIR/restart" ]] && "$BIN_DIR/restart" \
      || info "Run $BIN_DIR/restart to apply changes"
  else
    info "Start services with: $BIN_DIR/start"
  fi

  # Complete provider auth inline (OTP, PKCE browser flow, etc.)
  # For Tesla Fleet this runs the browser login; for Tesla Personal it skips.
  _local_complete_provider_auth "$env_file" "${_add_slug:-}"

  printf "\n  ${GREEN}${BOLD}Provider added!${NC}\n\n"
}

# ─────────────────────────────────────────────────────────────────────
# Return the set of env keys for a given provider slug.
# Printed one per line to stdout.
_provider_env_keys() {
  local slug="$1"
  case "$slug" in
    kia)           echo "KIA_USERNAME KIA_PASSWORD KIA_VEHICLE_ID KIA_OTP_NOTIFY_TYPE" ;;
    hyundai_kia)   echo "HYUNDAI_KIA_USERNAME HYUNDAI_KIA_PASSWORD HYUNDAI_KIA_BRAND HYUNDAI_KIA_REGION HYUNDAI_KIA_PIN" ;;
    toyota)        echo "TOYOTA_USERNAME TOYOTA_PASSWORD TOYOTA_REGION" ;;
    honda)         echo "HONDA_USERNAME HONDA_PASSWORD HONDA_REGION" ;;
    nissan)        echo "NISSAN_USERNAME NISSAN_PASSWORD NISSAN_REGION" ;;
    mazda)         echo "MAZDA_EMAIL MAZDA_PASSWORD MAZDA_REGION" ;;
    subaru)        echo "SUBARU_USERNAME SUBARU_PASSWORD SUBARU_PIN SUBARU_DEVICE_ID SUBARU_DEVICE_NAME" ;;
    bmw)           echo "BMW_USERNAME BMW_PASSWORD BMW_REGION" ;;
    mercedes)      echo "MERCEDES_CLIENT_ID MERCEDES_CLIENT_SECRET MERCEDES_ACCESS_TOKEN MERCEDES_REFRESH_TOKEN" ;;
    audi)          echo "AUDI_USERNAME AUDI_PASSWORD AUDI_COUNTRY AUDI_SPIN" ;;
    volkswagen)    echo "VOLKSWAGEN_USERNAME VOLKSWAGEN_PASSWORD" ;;
    porsche)       echo "PORSCHE_USERNAME PORSCHE_PASSWORD" ;;
    volvo)         echo "VOLVO_USERNAME VOLVO_PASSWORD VOLVO_VCC_API_KEY" ;;
    renault)       echo "RENAULT_USERNAME RENAULT_PASSWORD RENAULT_LOCALE RENAULT_ACCOUNT_ID" ;;
    polestar)      echo "POLESTAR_USERNAME POLESTAR_PASSWORD" ;;
    skoda)         echo "SKODA_USERNAME SKODA_PASSWORD" ;;
    seat)          echo "SEAT_USERNAME SEAT_PASSWORD" ;;
    cupra)         echo "CUPRA_USERNAME CUPRA_PASSWORD" ;;
    stellantis)    echo "STELLANTIS_USERNAME STELLANTIS_PASSWORD STELLANTIS_BRAND STELLANTIS_CLIENT_ID STELLANTIS_CLIENT_SECRET" ;;
    tesla_fleet)   echo "TESLA_CLIENT_ID TESLA_CLIENT_SECRET TESLA_ACCESS_TOKEN TESLA_REFRESH_TOKEN TESLA_FLEET_REGION TESLA_FLEET_DOMAIN" ;;
    ford)          echo "FORD_USERNAME FORD_PASSWORD FORD_VIN" ;;
    onstar)        echo "ONSTAR_USERNAME ONSTAR_PASSWORD ONSTAR_PIN ONSTAR_VIN" ;;
    rivian)        echo "RIVIAN_USERNAME RIVIAN_PASSWORD RIVIAN_OTP_NOTIFY_TYPE" ;;
    lucid)         echo "LUCID_USERNAME LUCID_PASSWORD" ;;
    tesla_personal) echo "TESLA_USERNAME TESLA_PASSWORD" ;;
    byd)           echo "BYD_USERNAME BYD_PASSWORD" ;;
    nio)           echo "NIO_USERNAME NIO_PASSWORD" ;;
    xpeng)         echo "XPENG_USERNAME XPENG_PASSWORD" ;;
    jlr)           echo "JLR_USERNAME JLR_PASSWORD" ;;
    demo)          ;; # nothing to clear
    *) warn "Unknown provider slug: $slug" ;;
  esac
}

# ─────────────────────────────────────────────────────────────────────
# Remove a single provider: blank its credentials, re-encrypt, restart.
# ─────────────────────────────────────────────────────────────────────
cmd_remove_provider() {
  local env_file="$INSTALL_DIR/.env"

  if [[ ! -f "$env_file" ]]; then
    die "No .env at $env_file — nothing to remove"
  fi

  step "─" "Select provider to remove"

  # Re-use the same menu by asking _local_configure_provider in a dry-run
  # fashion — but that would write creds. Instead, show a simple slug list.
  printf "\n  Pick the provider to remove:\n"
  printf "    1) Kia          2) Hyundai/Genesis  3) Toyota        4) Honda\n"
  printf "    5) Nissan       6) Mazda            7) Subaru        8) BMW\n"
  printf "    9) Mercedes    10) Audi            11) Volkswagen   12) Porsche\n"
  printf "   13) Volvo       14) Renault         15) Polestar     16) Skoda\n"
  printf "   17) SEAT        18) CUPRA           19) Stellantis   20) Tesla Fleet\n"
  printf "   21) Ford        22) Chevrolet/GM    23) Rivian       24) Lucid\n"
  printf "   25) Tesla Personal  26) BYD         27) NIO          28) XPeng\n"
  printf "   29) Jaguar/LR\n"
  ask "Choice"
  local _choice="$REPLY"

  local _slug
  case "$_choice" in
    1)  _slug=kia ;;           2)  _slug=hyundai_kia ;;  3)  _slug=toyota ;;
    4)  _slug=honda ;;         5)  _slug=nissan ;;        6)  _slug=mazda ;;
    7)  _slug=subaru ;;        8)  _slug=bmw ;;           9)  _slug=mercedes ;;
    10) _slug=audi ;;          11) _slug=volkswagen ;;   12) _slug=porsche ;;
    13) _slug=volvo ;;         14) _slug=renault ;;       15) _slug=polestar ;;
    16) _slug=skoda ;;         17) _slug=seat ;;          18) _slug=cupra ;;
    19) _slug=stellantis ;;   20) _slug=tesla_fleet ;;   21) _slug=ford ;;
    22) _slug=onstar ;;        23) _slug=rivian ;;        24) _slug=lucid ;;
    25) _slug=tesla_personal;; 26) _slug=byd ;;           27) _slug=nio ;;
    28) _slug=xpeng ;;         29) _slug=jlr ;;
    *) die "Invalid choice" ;;
  esac

  local _keys
  _keys=$(_provider_env_keys "$_slug")
  if [[ -z "$_keys" ]]; then
    info "Nothing to clear for provider: $_slug"
    exit 0
  fi

  info "Blanking credentials for: $_slug"
  # shellcheck disable=SC2086
  _clear_env_keys "$env_file" $_keys
  success "Credentials cleared for $_slug"

  # Re-encrypt so no stale ciphertext lingers
  step "─" "Re-encrypting credentials"
  _local_migrate_and_encrypt_env "$env_file"
  success "Credentials re-encrypted"

  # Restart if services are running
  if [[ -f "$RUN_DIR/vehicle_api.pid" ]] || pgrep -f "uniclaw" >/dev/null 2>&1; then
    info "Restarting services..."
    # shellcheck disable=SC2015
    [[ -x "$BIN_DIR/restart" ]] && "$BIN_DIR/restart" \
      || info "Run $BIN_DIR/restart to apply changes"
  else
    info "Start services with: $BIN_DIR/start"
  fi

  printf "\n  ${GREEN}${BOLD}Provider removed.${NC}\n\n"
}

# ─────────────────────────────────────────────────────────────────────
# Reset all providers: blank every known credential, prompt to re-add.
# ─────────────────────────────────────────────────────────────────────
cmd_reset_providers() {
  local env_file="$INSTALL_DIR/.env"

  if [[ ! -f "$env_file" ]]; then
    die "No .env at $env_file — nothing to reset"
  fi

  warn "This will blank ALL vehicle provider credentials in $env_file."
  ask "Type YES to confirm"
  if [[ "$REPLY" != "YES" ]]; then
    info "Aborted."
    exit 0
  fi

  step "─" "Clearing all provider credentials"

  local _all_slugs=(
    kia hyundai_kia toyota honda nissan mazda subaru bmw mercedes audi
    volkswagen porsche volvo renault polestar skoda seat cupra stellantis
    tesla_fleet ford onstar rivian lucid tesla_personal byd nio xpeng jlr
  )

  for _s in "${_all_slugs[@]}"; do
    local _keys
    _keys=$(_provider_env_keys "$_s")
    [[ -z "$_keys" ]] && continue
    # shellcheck disable=SC2086
    _clear_env_keys "$env_file" $_keys
  done
  success "All provider credentials cleared"

  # Re-encrypt the now-empty values
  step "─" "Re-encrypting credentials"
  _local_migrate_and_encrypt_env "$env_file"
  success "Credentials re-encrypted"

  # Now offer to add providers back
  printf "\n  ${BOLD}All provider credentials cleared.${NC}\n"
  info "You can now re-add providers one by one."

  local _add_more="y"
  while [[ "$_add_more" == "y" ]]; do
    _local_configure_provider "$env_file"
    ask "Add another provider? (y/n)" "n"
    _add_more="$REPLY"
  done

  # Re-encrypt again after re-adding (fresh plaintext values need encrypting)
  step "─" "Encrypting new credentials"
  _local_migrate_and_encrypt_env "$env_file"
  success "New credentials encrypted"

  # Restart if services are running
  if [[ -f "$RUN_DIR/vehicle_api.pid" ]] || pgrep -f "uniclaw" >/dev/null 2>&1; then
    info "Restarting services..."
    # shellcheck disable=SC2015
    [[ -x "$BIN_DIR/restart" ]] && "$BIN_DIR/restart" \
      || info "Run $BIN_DIR/restart to apply changes"
  else
    info "Start services with: $BIN_DIR/start"
  fi

  printf "\n  ${GREEN}${BOLD}Providers reset complete.${NC}\n\n"
}

cmd_add_channel() {
  local env_file="$INSTALL_DIR/.env"

  if [[ ! -f "$env_file" ]]; then
    die "No .env at $env_file — run a fresh setup first"
  fi
  if [[ ! -f "$VENV_DIR/bin/python3" ]]; then
    die "Python environment not found at $VENV_DIR — run a fresh setup first"
  fi

  step "─" "Adding a messaging channel"

  _local_configure_channels "$env_file"

  # Re-encrypt
  step "─" "Re-encrypting credentials"
  _local_migrate_and_encrypt_env "$env_file"
  success "Credentials encrypted"

  # Restart if services are running
  if [[ -f "$RUN_DIR/vehicle_api.pid" ]] || pgrep -f "uniclaw" >/dev/null 2>&1; then
    info "Restarting services to activate new channel..."
    # shellcheck disable=SC2015
    [[ -x "$BIN_DIR/restart" ]] && "$BIN_DIR/restart" \
      || info "Run $BIN_DIR/restart to apply changes"
  else
    info "Start services with: $BIN_DIR/start"
  fi

  printf "\n  ${GREEN}${BOLD}Channel(s) added!${NC}\n\n"
}

# ═════════════════════════════════════════════════════════════════════
# MAIN DISPATCH
# ═════════════════════════════════════════════════════════════════════

case "${CMD_ARGS[0]:-setup}" in
  setup | --setup | "")
    _check_installed() {
      [[ -f "$BIN_DIR/start" ]] && [[ -f "$VENV_DIR/bin/python3" ]] && [[ -f "$BIN_DIR/zeroclaw" ]]
    }
    if _check_installed && [[ "${CMD_ARGS[0]:-}" != "--setup" ]]; then
      printf "\n${BOLD}UniClaw local installation detected.${NC}\n"
      printf "  Install dir: ${DIM}%s${NC}\n" "$INSTALL_DIR"
      printf "  Use ${DIM}%s/bin/start${NC}   to start services\n" "$INSTALL_DIR"
      printf "      ${DIM}%s/bin/status${NC}  to check running state\n" "$INSTALL_DIR"
      printf "      ${DIM}%s --setup${NC}     to re-run setup\n\n" "$(basename "$0")"
      exit 0
    fi
    cmd_setup
    ;;
  --start)    cmd_start ;;
  --stop)     cmd_stop ;;
  --restart)  cmd_restart ;;
  --status)   cmd_status ;;
  --logs)     cmd_logs ;;
  --uninstall) cmd_uninstall ;;
  --add-provider) cmd_add_provider ;;
  --remove-provider) cmd_remove_provider ;;
  --reset-providers) cmd_reset_providers ;;
  --add-channel)  cmd_add_channel ;;
  --fresh)        cmd_fresh ;;
  -h | --help)
    printf "Usage: %s [--dir <path>] [--skip-config] [--start|--stop|--restart|--status|--logs|--uninstall|--fresh]\n" "$(basename "$0")"
    printf "       --dir <path>       Install venv/bin/data/logs into <path> (default: repo root)\n"
    printf "       --skip-config      Skip interactive config questions (use existing .env)\n"
    printf "       --add-provider     Add a vehicle provider to existing install (no full reinstall)\n"
    printf "       --remove-provider  Remove (blank) one vehicle provider's credentials\n"
    printf "       --reset-providers  Blank ALL vehicle provider credentials and re-add from scratch\n"
    printf "       --add-channel      Add a messaging channel to existing install (no full reinstall)\n"
    printf "       --fresh            Stop all services, wipe install dir, run a clean setup.\n"
    printf "       Omit subcommand (or use --setup) to run interactive setup.\n"
    ;;
  *)
    die "Unknown command: ${CMD_ARGS[0]}  (try --help)"
    ;;
esac
