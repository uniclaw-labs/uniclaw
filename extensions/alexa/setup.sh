#!/usr/bin/env bash
#
# Alexa Extension — One-Click Setup
#
# Run from the repo root:
#   ./extensions/alexa/setup.sh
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

# ── Banner ──────────────────────────────────────────────────────────

printf "\n"
printf "${BOLD}  UniClaw — Alexa Skill Setup${NC}\n"
printf "  ${DIM}Voice control for your vehicle via Amazon Alexa${NC}\n"
printf "\n"

# ── Step 1: Prerequisites ────────────────────────────────────────────

step 1 "Checking prerequisites"

# Must run from repo root (docker-compose.yml present)
if [[ ! -f "docker-compose.yml" ]]; then
  die "Run this script from the repo root: ./extensions/alexa/setup.sh"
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
ALEXA_SECRET=$(grep -E '^OAUTH_ALEXA_CLIENT_SECRET=' secrets/runtime.env 2>/dev/null | head -1 | cut -d= -f2- || true)
if [[ -z "$ALEXA_SECRET" ]]; then
  ALEXA_SECRET=$(grep -E '^OAUTH_ALEXA_CLIENT_SECRET=' .env 2>/dev/null | head -1 | cut -d= -f2- || true)
fi
if [[ -z "$ALEXA_SECRET" ]]; then
  die "OAUTH_ALEXA_CLIENT_SECRET not found in .env — run ./setup.sh first"
fi
success "Vehicle service OAuth2 credentials found"

# Check port availability
if lsof -i :8443 -P -n >/dev/null 2>&1; then
  PID=$(lsof -ti :8443 2>/dev/null | head -1)
  PNAME=$(ps -p "$PID" -o comm= 2>/dev/null || echo "unknown")
  die "Port 8443 is already in use by $PNAME (PID $PID)"
fi
success "Port 8443 is available"

# ── Step 2: Configuration ─────────────────────────────────────────────

step 2 "Configuring Alexa skill"

CURRENT_SKILL_ID=$(grep -E '^ALEXA_SKILL_ID=' .env 2>/dev/null | head -1 | cut -d= -f2- || true)

if [[ -n "$CURRENT_SKILL_ID" ]]; then
  info "Existing Alexa Skill ID found: ${CURRENT_SKILL_ID:0:20}..."
  ask "Keep existing? (Y to keep, N to replace)" "Y"
  if [[ "$REPLY" == [yY]* ]]; then
    ALEXA_SKILL_ID="$CURRENT_SKILL_ID"
    success "Keeping existing Skill ID"
  else
    CURRENT_SKILL_ID=""
  fi
fi

if [[ -z "$CURRENT_SKILL_ID" ]]; then
  printf "\n"
  info "You need an Amazon Alexa Skill ID. To get one:"
  printf "    ${DIM}1. Go to https://developer.amazon.com/alexa/console/ask${NC}\n"
  printf "    ${DIM}2. Click 'Create Skill' > Custom > Start from Scratch${NC}\n"
  printf "    ${DIM}3. Copy the Skill ID from the skill's settings page${NC}\n"
  printf "    ${DIM}   (looks like: amzn1.ask.skill.xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)${NC}\n"
  printf "\n"
  ask "Alexa Skill ID"; ALEXA_SKILL_ID="$REPLY"

  if [[ -z "$ALEXA_SKILL_ID" ]]; then
    warn "No Skill ID entered — the extension will start in dev mode only"
    warn "You can add ALEXA_SKILL_ID to .env later and restart"
  fi
fi

# Update .env
if [[ -n "$ALEXA_SKILL_ID" ]]; then
  if grep -qE '^ALEXA_SKILL_ID=' .env 2>/dev/null; then
    sed -i.bak "s|^ALEXA_SKILL_ID=.*|ALEXA_SKILL_ID=$ALEXA_SKILL_ID|" .env && rm -f .env.bak
  else
    printf '\n# ── Alexa Skill ───────────────────────────────────────────────────\n' >> .env
    printf 'ALEXA_SKILL_ID=%s\n' "$ALEXA_SKILL_ID" >> .env
  fi
  success "ALEXA_SKILL_ID saved to .env"
fi

# ── Step 3: Build & Start ──────────────────────────────────────────────

step 3 "Building and starting Alexa extension"

# Ensure vehicle service is running
VS_RUNNING=$(docker ps --filter "name=uniclaw-vehicle" --format '{{.Names}}' 2>/dev/null || true)
if [[ -z "$VS_RUNNING" ]]; then
  info "Starting vehicle service..."
  docker compose up -d vehicle-service
  success "Vehicle service started"
fi

info "Building Alexa extension..."
docker compose --profile alexa build alexa
success "Alexa extension built"

info "Starting Alexa extension..."
docker compose --profile alexa up -d alexa
success "Alexa extension started on port 8443"

# ── Step 4: Verify & Next Steps ────────────────────────────────────────

step 4 "Verifying deployment"

info "Waiting for Alexa extension to start..."
HEALTHY=""
for _i in $(seq 1 15); do
  if curl -sf http://localhost:8443/health >/dev/null 2>&1; then
    HEALTHY=1
    break
  fi
  sleep 2
done

if [[ -n "$HEALTHY" ]]; then
  success "Alexa extension is healthy"
else
  warn "Health check did not respond — check logs: docker compose logs alexa"
fi

# Verify vehicle service is accessible
if curl -sf http://localhost:8100/health >/dev/null 2>&1; then
  success "Vehicle service is accessible"
else
  warn "Vehicle service not responding on port 8100"
fi

printf "\n"
printf "  ${GREEN}${BOLD}Alexa extension is running!${NC}\n"
printf "\n"
printf "  ${BOLD}Next steps:${NC}\n"
printf "\n"
printf "  1. ${BOLD}Set your skill endpoint${NC} in the Alexa Developer Console:\n"
printf "     ${DIM}https://your-domain:8443/alexa${NC}\n"
printf "\n"
printf "  2. ${BOLD}Import the intent schema${NC} from:\n"
printf "     ${DIM}extensions/alexa/skill.json${NC}\n"
printf "     Or configure intents manually in the Alexa Console\n"
printf "\n"
printf "  3. ${BOLD}Test locally${NC} (without Alexa signature verification):\n"
printf "     ${DIM}curl -X POST http://localhost:8443/alexa/dev \\${NC}\n"
printf "     ${DIM}  -H 'Content-Type: application/json' \\${NC}\n"
printf "     ${DIM}  -d '{\"request\": {\"type\": \"LaunchRequest\"}}'${NC}\n"
printf "\n"
printf "  4. ${BOLD}View logs:${NC}\n"
printf "     ${DIM}docker compose logs -f alexa${NC}\n"
printf "\n"
printf "  ${DIM}Note: For production, your server needs a valid SSL certificate${NC}\n"
printf "  ${DIM}and must be reachable from the internet on port 8443.${NC}\n"
printf "\n"
