#!/usr/bin/env bash
#
# UniClaw Setup
#
# Quick start:
#   curl -fsSL https://raw.githubusercontent.com/uniclaw-labs/uniclaw/main/setup.sh | bash
#
# Or run locally:
#   ./setup.sh
#
set -euo pipefail

REPO_URL="https://github.com/uniclaw-labs/uniclaw.git"
PROJECT_DIR="uniclaw"

# ── Colors ──────────────────────────────────────────────────────────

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
die()     { printf "  ${RED}✗${NC} %s\n" "$1"; exit 1; }
step()    { printf "\n${BOLD}[%s/5] %s${NC}\n" "$1" "$2"; }

# If stdin is piped (curl | bash), reattach to terminal for prompts
if [[ ! -t 0 ]]; then
  exec < /dev/tty
fi

# ── Helpers ─────────────────────────────────────────────────────────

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

# ── Banner ──────────────────────────────────────────────────────────

banner() {
  printf "\n"
  printf "${BOLD}    ___         __       ____  _ __     __ ${NC}\n"
  printf "${BOLD}   /   | __  __/ /___   / __ \(_) /____/ /_${NC}\n"
  printf "${BOLD}  / /| |/ / / / __/ _ \/ /_/ / / / __ / __/${NC}\n"
  printf "${BOLD} / ___ / /_/ / /_/ (_) / ____/ / / /_/ / /_ ${NC}\n"
  printf "${BOLD}/_/  |_\__,_/\__/\___/_/   /_/_/\____/\__/ ${NC}\n"
  printf "\n"
  printf "  ${DIM}Vehicle automation via WhatsApp & Telegram${NC}\n"
  printf "\n"
}

# ── Main ────────────────────────────────────────────────────────────

main() {
  banner

  # ── Step 1: Prerequisites ─────────────────────────────────────
  step 1 "Checking prerequisites"

  has docker || die "Docker not found — install from https://docker.com"
  success "Docker $(docker --version | awk '{print $3}' | tr -d ',')"

  docker compose version >/dev/null 2>&1 || die "Docker Compose v2 not found"
  success "Docker Compose $(docker compose version --short 2>/dev/null)"

  has git || die "Git not found"
  success "Git $(git --version | cut -d' ' -f3)"

  # ── Clone if needed ───────────────────────────────────────────
  if [[ ! -f "docker-compose.yml" ]]; then
    if [[ -d "$PROJECT_DIR" ]]; then
      cd "$PROJECT_DIR"
      info "Using existing clone"
    else
      info "Cloning repository..."
      git clone --depth 1 "$REPO_URL"
      cd "$PROJECT_DIR"
      success "Cloned to $(pwd)"
    fi
  fi

  # ── Step 2: Configuration ─────────────────────────────────────
  step 2 "Configuring environment"

  SKIP_CONFIG=""
  if [[ -f .env ]]; then
    warn ".env already exists"
    ask "Overwrite?" "N"
    if [[ "$REPLY" != [yY]* ]]; then
      info "Keeping existing .env"
      SKIP_CONFIG=1
    fi
  fi

  if [[ -z "$SKIP_CONFIG" ]]; then
    # Kia Connect
    printf "\n  ${DIM}── Kia Connect credentials ──${NC}\n"
    ask "Email"; KIA_EMAIL="$REPLY"
    ask_secret "Password"; KIA_PASS="$REPLY"
    ask "OTP delivery (EMAIL or SMS)" "EMAIL"; KIA_OTP="$REPLY"

    # AI
    printf "\n  ${DIM}── AI service ──${NC}\n"
    ask_secret "Anthropic API key (sk-ant-...)"; ANTHROPIC_KEY="$REPLY"

    # Channels
    printf "\n  ${DIM}── Messaging channel ──${NC}\n"
    printf "    1) WhatsApp\n"
    printf "    2) Telegram\n"
    printf "    3) Both\n"
    ask "Choice" "1"; CHANNEL="$REPLY"

    ENABLE_WA=false; ENABLE_TG=false
    WA_PHONE=""; WA_ALLOWED=""
    TG_TOKEN=""; TG_USER=""

    case "$CHANNEL" in
      1) ENABLE_WA=true ;;
      2) ENABLE_TG=true ;;
      3) ENABLE_WA=true; ENABLE_TG=true ;;
      *) ENABLE_WA=true ;;
    esac

    if [[ "$ENABLE_WA" == "true" ]]; then
      printf "\n  ${DIM}── WhatsApp ──${NC}\n"
      ask "Phone number (digits only, with country code, no +)"; WA_PHONE="$REPLY"
      WA_ALLOWED="+${WA_PHONE}"
    fi

    if [[ "$ENABLE_TG" == "true" ]]; then
      printf "\n  ${DIM}── Telegram ──${NC}\n"
      ask_secret "Bot token (from @BotFather)"; TG_TOKEN="$REPLY"
      ask "User ID or @username"; TG_USER="$REPLY"
    fi

    # Generate random API token
    if has openssl; then
      API_TOKEN=$(openssl rand -hex 32)
    else
      API_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))" 2>/dev/null || head -c 32 /dev/urandom | xxd -p)
    fi

    # Write .env (using printf to safely handle special characters)
    {
      printf '# ── Vehicle Provider: Kia Connect ──────────────────────────────────\n'
      printf 'KIA_USERNAME=%s\n' "$KIA_EMAIL"
      printf 'KIA_PASSWORD=%s\n' "$KIA_PASS"
      printf 'KIA_VEHICLE_ID=\n'
      printf 'KIA_OTP_NOTIFY_TYPE=%s\n' "$KIA_OTP"
      printf '\n'
      printf '# ── Vehicle Service ────────────────────────────────────────────────\n'
      printf 'VEHICLE_API_TOKEN=%s\n' "$API_TOKEN"
      printf 'VEHICLE_SERVICE_URL=http://vehicle-service:8100\n'
      printf 'VEHICLE_SERVICE_HOST=0.0.0.0\n'
      printf 'VEHICLE_SERVICE_PORT=8100\n'
      printf '\n'
      printf '# ── AI Agent ───────────────────────────────────────────────────────\n'
      printf 'ANTHROPIC_API_KEY=%s\n' "$ANTHROPIC_KEY"
      printf '\n'
      printf '# ── Channels ───────────────────────────────────────────────────────\n'
      printf 'ENABLE_WHATSAPP=%s\n' "$ENABLE_WA"
      printf 'ENABLE_TELEGRAM=%s\n' "$ENABLE_TG"
      printf 'WHATSAPP_PHONE=%s\n' "$WA_PHONE"
      printf 'WHATSAPP_ALLOWED=%s\n' "$WA_ALLOWED"
      printf 'WHATSAPP_ALLOWED_CHAT=\n'
      printf 'TELEGRAM_BOT_TOKEN=%s\n' "$TG_TOKEN"
      printf 'TELEGRAM_ALLOWED_USER=%s\n' "$TG_USER"
    } > .env

    success "Created .env"
    success "Generated API token"
  fi

  # ── Step 3: Encrypt credentials ───────────────────────────────
  step 3 "Securing credentials"

  mkdir -p secrets

  if [[ -n "$SKIP_CONFIG" ]]; then
    info "Skipping (using existing configuration)"
  else
    info "Building encryption tool..."
    docker compose build --quiet encrypt 2>/dev/null
    docker compose run --rm encrypt
    success "Password encrypted and key saved to secrets/"
  fi

  # ── Step 4: Build containers ──────────────────────────────────
  step 4 "Building containers (first build takes ~20 min for ZeroClaw)"

  docker compose build
  success "All containers built"

  # ── Step 5: Start services ────────────────────────────────────
  step 5 "Starting services"

  docker compose up -d
  success "Services started"

  # ── Done ──────────────────────────────────────────────────────
  printf "\n"
  printf "  ${GREEN}${BOLD}UniClaw is running!${NC}\n"
  printf "\n"
  printf "  ${DIM}Next steps:${NC}\n"
  printf "  1. Watch the logs:\n"
  printf "     ${DIM}docker compose logs -f zeroclaw${NC}\n"
  if [[ "$ENABLE_WA" == "true" ]] 2>/dev/null; then
    printf "  2. Pair WhatsApp: look for the pair code in the logs, then\n"
    printf "     WhatsApp > Linked Devices > Link with phone number\n"
  fi
  printf "  3. Submit OTP code when prompted (check your email)\n"
  printf "  4. Find your vehicle ID:\n"
  printf "     ${DIM}curl -s localhost:8100/vehicle/list -H \"Authorization: Bearer \$VEHICLE_API_TOKEN\"${NC}\n"
  printf "\n"
  printf "  ${DIM}API docs: http://localhost:8100/docs${NC}\n"
  printf "\n"
}

main "$@"
