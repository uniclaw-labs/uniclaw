#!/usr/bin/env bash
#
# Google Home Extension — One-Click Setup
#
# Run from the repo root:
#   ./extensions/google_home/setup.sh
#
# ShellCheck: ANSI color variables in printf format strings are intentional and safe
# (they contain only escape sequences, never user input).
# shellcheck disable=SC2059
set -euo pipefail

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
step()    { printf "\n${BOLD}[%s/4] %s${NC}\n" "$1" "$2"; }

# If stdin is piped, reattach to terminal for prompts
if [[ ! -t 0 ]] && [[ -e /dev/tty ]]; then
  exec < /dev/tty
fi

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

printf "\n"
printf "${BOLD}  UniClaw — Google Home Setup${NC}\n"
printf "  ${DIM}Smart Home vehicle control via Google Assistant${NC}\n"
printf "\n"

# ── Step 1: Prerequisites ────────────────────────────────────────────

step 1 "Checking prerequisites"

# Must run from repo root (docker-compose.yml present)
if [[ ! -f "docker-compose.yml" ]]; then
  die "Run this script from the repo root: ./extensions/google_home/setup.sh"
fi

has docker || die "Docker not found — install from https://docker.com"
success "Docker available"

docker compose version >/dev/null 2>&1 || die "Docker Compose v2 not found"
success "Docker Compose available"

if [[ ! -f ".env" ]]; then
  die ".env not found — run ./setup.sh first to configure the vehicle service"
fi
success ".env exists"

# Check that the vehicle service OAuth2 client credentials are configured
GH_SECRET=$(grep -E '^OAUTH_GOOGLE_HOME_CLIENT_SECRET=' secrets/runtime.env 2>/dev/null | head -1 | cut -d= -f2- || true)
if [[ -z "$GH_SECRET" ]]; then
  GH_SECRET=$(grep -E '^OAUTH_GOOGLE_HOME_CLIENT_SECRET=' .env 2>/dev/null | head -1 | cut -d= -f2- || true)
fi
if [[ -z "$GH_SECRET" ]]; then
  die "OAUTH_GOOGLE_HOME_CLIENT_SECRET not found in .env — run ./setup.sh first"
fi
success "Vehicle service OAuth2 credentials found"

# Check port availability
if lsof -i :8444 -P -n >/dev/null 2>&1; then
  PID=$(lsof -ti :8444 2>/dev/null | head -1)
  PNAME=$(ps -p "$PID" -o comm= 2>/dev/null || echo "unknown")
  die "Port 8444 is already in use by $PNAME (PID $PID)"
fi
success "Port 8444 is available"

# ── Step 2: Configuration ─────────────────────────────────────────────

step 2 "Configuring Google Home action"

# ── Google Project ID ──

CURRENT_PROJECT_ID=$(grep -E '^GOOGLE_PROJECT_ID=' .env 2>/dev/null | head -1 | cut -d= -f2- || true)

if [[ -n "$CURRENT_PROJECT_ID" ]]; then
  info "Existing Google Project ID found: $CURRENT_PROJECT_ID"
  ask "Keep existing? (Y to keep, N to replace)" "Y"
  if [[ "$REPLY" == [yY]* ]]; then
    GOOGLE_PROJECT_ID="$CURRENT_PROJECT_ID"
    success "Keeping existing Project ID"
  else
    CURRENT_PROJECT_ID=""
  fi
fi

if [[ -z "$CURRENT_PROJECT_ID" ]]; then
  printf "\n"
  info "You need a Google Actions Smart Home project. To create one:"
  printf "    ${DIM}1. Go to https://console.actions.google.com${NC}\n"
  printf "    ${DIM}2. Click 'New project' and give it a name${NC}\n"
  printf "    ${DIM}3. Select 'Smart Home' as the action type${NC}\n"
  printf "    ${DIM}4. Copy the Project ID from the project settings${NC}\n"
  printf "\n"
  ask "Google Project ID"; GOOGLE_PROJECT_ID="$REPLY"

  if [[ -z "$GOOGLE_PROJECT_ID" ]]; then
    warn "No Project ID entered — you can add GOOGLE_PROJECT_ID to .env later"
  fi
fi

# ── Google Home Token ──

CURRENT_TOKEN=$(grep -E '^GOOGLE_HOME_TOKEN=' .env 2>/dev/null | head -1 | cut -d= -f2- || true)

if [[ -n "$CURRENT_TOKEN" ]]; then
  info "Existing Google Home token found"
  ask "Keep existing? (Y to keep, N to replace)" "Y"
  if [[ "$REPLY" == [yY]* ]]; then
    GOOGLE_HOME_TOKEN="$CURRENT_TOKEN"
    success "Keeping existing token"
  else
    CURRENT_TOKEN=""
  fi
fi

if [[ -z "$CURRENT_TOKEN" ]]; then
  printf "\n"
  info "You need an OAuth2 bearer token for fulfillment authentication."
  info "This token is used to verify that requests come from Google."
  printf "    ${DIM}Option A: Generate a random token and configure it in the Actions Console${NC}\n"
  printf "    ${DIM}Option B: Use an existing token from your Actions Console setup${NC}\n"
  printf "\n"
  ask "Generate a random token? (Y to generate, N to enter your own)" "Y"

  if [[ "$REPLY" == [yY]* ]]; then
    if has openssl; then
      GOOGLE_HOME_TOKEN=$(openssl rand -hex 32)
    else
      GOOGLE_HOME_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))" 2>/dev/null || head -c 32 /dev/urandom | xxd -p)
    fi
    success "Generated token: ${GOOGLE_HOME_TOKEN:0:16}..."
    info "You will need to configure this token in your Google Actions Console"
  else
    ask_secret "Google Home bearer token"; GOOGLE_HOME_TOKEN="$REPLY"
    if [[ -z "$GOOGLE_HOME_TOKEN" ]]; then
      warn "No token entered — the extension will start in dev mode only"
      warn "You can add GOOGLE_HOME_TOKEN to .env later and restart"
    fi
  fi
fi

# ── Write to .env ──

_update_env_var() {
  local var="$1" val="$2"
  if [[ -z "$val" ]]; then return; fi
  if grep -qE "^${var}=" .env 2>/dev/null; then
    sed -i.bak "s|^${var}=.*|${var}=$val|" .env && rm -f .env.bak
  else
    printf '%s=%s\n' "$var" "$val" >> .env
  fi
}

# Add section header if neither var exists in .env yet
if ! grep -qE '^GOOGLE_PROJECT_ID=|^GOOGLE_HOME_TOKEN=' .env 2>/dev/null; then
  printf '\n# ── Google Home Action ────────────────────────────────────────────\n' >> .env
fi

_update_env_var "GOOGLE_PROJECT_ID" "${GOOGLE_PROJECT_ID:-}"
_update_env_var "GOOGLE_HOME_TOKEN" "${GOOGLE_HOME_TOKEN:-}"
success "Google Home settings saved to .env"

# ── Step 3: Build & Start ──────────────────────────────────────────────

step 3 "Building and starting Google Home extension"

# Ensure vehicle service is running
VS_RUNNING=$(docker ps --filter "name=uniclaw-vehicle" --format '{{.Names}}' 2>/dev/null || true)
if [[ -z "$VS_RUNNING" ]]; then
  info "Starting vehicle service..."
  docker compose up -d vehicle-service
  success "Vehicle service started"
fi

info "Building Google Home extension..."
docker compose --profile google-home build google-home
success "Google Home extension built"

info "Starting Google Home extension..."
docker compose --profile google-home up -d google-home
success "Google Home extension started on port 8444"

# ── Step 4: Verify & Next Steps ────────────────────────────────────────

step 4 "Verifying deployment"

info "Waiting for Google Home extension to start..."
HEALTHY=""
for _i in $(seq 1 15); do
  if curl -sf http://localhost:8444/health >/dev/null 2>&1; then
    HEALTHY=1
    break
  fi
  sleep 2
done

if [[ -n "$HEALTHY" ]]; then
  success "Google Home extension is healthy"
else
  warn "Health check did not respond — check logs: docker compose logs google-home"
fi

# Verify vehicle service is accessible
if curl -sf http://localhost:8100/health >/dev/null 2>&1; then
  success "Vehicle service is accessible"
else
  warn "Vehicle service not responding on port 8100"
fi

printf "\n"
printf "  ${GREEN}${BOLD}Google Home extension is running!${NC}\n"
printf "\n"
printf "  ${BOLD}Next steps:${NC}\n"
printf "\n"
printf "  1. ${BOLD}Set the fulfillment URL${NC} in the Google Actions Console:\n"
printf "     ${DIM}https://your-domain:8444/fulfillment${NC}\n"
printf "\n"

if [[ -n "${GOOGLE_HOME_TOKEN:-}" ]]; then
  printf "  2. ${BOLD}Configure the bearer token${NC} in the Actions Console:\n"
  printf "     ${DIM}Use this token for account linking / fulfillment auth:${NC}\n"
  printf "     ${DIM}%s${NC}\n" "$GOOGLE_HOME_TOKEN"
  printf "\n"
  printf "  3. ${BOLD}Test locally${NC} (without token verification):\n"
else
  printf "  2. ${BOLD}Test locally${NC} (without token verification):\n"
fi

printf "     ${DIM}# Discover vehicles${NC}\n"
printf "     ${DIM}curl -X POST http://localhost:8444/fulfillment/dev \\${NC}\n"
printf "     ${DIM}  -H 'Content-Type: application/json' \\${NC}\n"
printf "     ${DIM}  -d '{\"requestId\": \"test\", \"inputs\": [{\"intent\": \"action.devices.SYNC\"}]}'${NC}\n"
printf "\n"

NEXT=$([[ -n "${GOOGLE_HOME_TOKEN:-}" ]] && echo "4" || echo "3")
printf "  %s. ${BOLD}View logs:${NC}\n" "$NEXT"
printf "     ${DIM}docker compose logs -f google-home${NC}\n"
printf "\n"
printf "  ${DIM}Note: For production, your server needs a valid SSL certificate${NC}\n"
printf "  ${DIM}and must be reachable from the internet on port 8444.${NC}\n"
printf "\n"
