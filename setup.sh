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
step()    { printf "\n${BOLD}[%s/6] %s${NC}\n" "$1" "$2"; }

# If stdin is piped (curl | bash), reattach to terminal for prompts
if [[ ! -t 0 ]] && [[ -e /dev/tty ]]; then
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

# ── Provider: Kia Connect USA ──────────────────────────────────────

configure_kia() {
  printf "\n  ${DIM}── Kia Connect USA credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "OTP delivery (EMAIL or SMS)" "EMAIL"; PROVIDER_OTP="$REPLY"
}

write_kia_env() {
  printf '# ── Vehicle Provider: Kia Connect USA ─────────────────────────────\n'
  printf 'KIA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'KIA_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'KIA_VEHICLE_ID=\n'
  printf 'KIA_OTP_NOTIFY_TYPE=%s\n' "$PROVIDER_OTP"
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

  # ── Clean up any existing containers ─────────────────────────
  RUNNING=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -E 'vehicle-api|zeroclaw-uniclaw' || true)
  if [[ -n "$RUNNING" ]]; then
    warn "Found running UniClaw containers: $(echo $RUNNING | tr '\n' ' ')"
    ask "Stop and remove them?" "Y"
    if [[ "$REPLY" == [yY]* ]]; then
      for c in $RUNNING; do
        docker stop "$c" >/dev/null 2>&1 && docker rm "$c" >/dev/null 2>&1 && success "Removed $c" || warn "Could not remove $c"
      done
    else
      die "Cannot proceed with existing containers running — stop them manually first"
    fi
  fi

  # Check if required ports are free
  for port in 8100 3000; do
    if lsof -i :"$port" -P -n >/dev/null 2>&1; then
      PID=$(lsof -ti :"$port" 2>/dev/null | head -1)
      PNAME=$(ps -p "$PID" -o comm= 2>/dev/null || echo "unknown")
      die "Port $port is already in use by $PNAME (PID $PID) — free it before continuing"
    fi
  done
  success "Ports 8100 and 3000 are available"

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
    # Vehicle provider selection
    printf "\n  ${DIM}── Vehicle provider ──${NC}\n"
    printf "    1) Kia Connect USA (Kia/Hyundai EVs)\n"
    printf "    2) Demo mode (fake vehicles for testing)\n"
    printf "    ${DIM}   More providers coming soon${NC}\n"
    ask "Choice" "1"; PROVIDER="$REPLY"

    DEMO_ENABLED=false
    case "$PROVIDER" in
      1) configure_kia ;;
      2) DEMO_ENABLED=true ;;
      *) configure_kia ;;  # Default to Kia for now
    esac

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
      # Provider-specific section
      case "$PROVIDER" in
        2) ;;  # Demo mode — no provider credentials needed
        *) write_kia_env ;;
      esac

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
      printf '\n'
      printf '# ── Demo Provider (for testing) ────────────────────────────────────\n'
      printf 'DEMO_ENABLED=%s\n' "$DEMO_ENABLED"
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
    docker compose build --quiet encrypt-decrypt 2>/dev/null
    docker compose run --rm encrypt-decrypt
    success "Secrets encrypted and runtime.env generated in secrets/"
  fi

  # ── Step 4: Build containers ──────────────────────────────────
  step 4 "Building containers (first build takes ~20 min for ZeroClaw)"

  docker compose build
  success "All containers built"

  # ── Step 5: Start services ────────────────────────────────────
  step 5 "Starting services"

  docker compose up -d
  success "Services started"

  # ── Step 6: Vehicle authentication (OTP) ─────────────────────
  step 6 "Authenticating with vehicle provider"

  # Skip OTP if demo-only mode
  if [[ "${DEMO_ENABLED:-false}" == "true" ]] && [[ -z "${PROVIDER_EMAIL:-}" ]]; then
    success "Demo mode — no vehicle authentication needed"
    API_TOKEN=""  # Skip the OTP block
  fi

  # Read the API token (handles both fresh and existing/encrypted configs)
  if [[ -z "${API_TOKEN:-}" ]]; then
    # Try runtime.env first (has decrypted values), then fall back to .env
    API_TOKEN=$(grep -E '^VEHICLE_API_TOKEN=' secrets/runtime.env 2>/dev/null | head -1 | cut -d= -f2-)
    if [[ -z "$API_TOKEN" ]]; then
      API_TOKEN=$(grep -E '^VEHICLE_API_TOKEN=' .env | head -1 | cut -d= -f2-)
    fi
  fi

  if [[ -z "$API_TOKEN" ]]; then
    warn "Could not read VEHICLE_API_TOKEN from .env — skipping OTP step"
  else
    AUTH_HEADER="Authorization: Bearer $API_TOKEN"
    API_BASE="http://localhost:8100"

    # Wait for the vehicle service to become healthy
    info "Waiting for vehicle service to start..."
    for i in $(seq 1 30); do
      if curl -sf "$API_BASE/health" >/dev/null 2>&1; then
        break
      fi
      sleep 2
    done

    if ! curl -sf "$API_BASE/health" >/dev/null 2>&1; then
      warn "Vehicle service not responding — check logs with: docker compose logs vehicle-service"
    else
      success "Vehicle service is up"

      # Poll auth status — the background login may need a moment
      info "Checking authentication status..."
      OTP_DONE=""
      for i in $(seq 1 15); do
        STATUS_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/providers/kia/auth/status" 2>/dev/null || echo "{}")
        IS_AUTH=$(echo "$STATUS_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin).get('authenticated', False))" 2>/dev/null || echo "False")
        IS_OTP=$(echo "$STATUS_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin).get('otp_pending', False))" 2>/dev/null || echo "False")
        OTP_DEST=$(echo "$STATUS_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin).get('otp_destination', '') or '')" 2>/dev/null || echo "")

        if [[ "$IS_AUTH" == "True" ]]; then
          success "Already authenticated (session resumed — no OTP needed)"
          OTP_DONE=1
          break
        fi

        if [[ "$IS_OTP" == "True" ]]; then
          break
        fi
        sleep 2
      done

      if [[ -z "$OTP_DONE" ]]; then
        if [[ "$IS_OTP" == "True" ]]; then
          info "OTP code sent via ${OTP_DEST:-EMAIL} — check your inbox"
          printf "\n"

          # Prompt for OTP with up to 3 attempts
          OTP_ATTEMPTS=0
          while [[ $OTP_ATTEMPTS -lt 3 ]]; do
            ask "Enter OTP code"; OTP_CODE="$REPLY"

            if [[ -z "$OTP_CODE" ]]; then
              warn "No code entered"
              OTP_ATTEMPTS=$((OTP_ATTEMPTS + 1))
              continue
            fi

            # Submit the OTP code
            OTP_RESPONSE=$(curl -sf -X POST "$API_BASE/providers/kia/auth/otp" \
              -H "$AUTH_HEADER" \
              -H "Content-Type: application/json" \
              -d "{\"code\": \"$OTP_CODE\"}" 2>/dev/null || echo "{}")

            # Wait a moment for the auth flow to complete
            sleep 3

            # Check if authentication succeeded
            STATUS_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/providers/kia/auth/status" 2>/dev/null || echo "{}")
            IS_AUTH=$(echo "$STATUS_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin).get('authenticated', False))" 2>/dev/null || echo "False")

            if [[ "$IS_AUTH" == "True" ]]; then
              success "Vehicle authenticated successfully"
              OTP_DONE=1
              break
            fi

            OTP_ATTEMPTS=$((OTP_ATTEMPTS + 1))
            if [[ $OTP_ATTEMPTS -lt 3 ]]; then
              warn "Authentication not confirmed — try again ($((3 - OTP_ATTEMPTS)) attempts left)"
            fi
          done

          if [[ -z "$OTP_DONE" ]]; then
            warn "OTP verification did not complete — you can retry manually:"
            printf "     ${DIM}curl -s -X POST localhost:8100/providers/kia/auth/otp -H \"Authorization: Bearer \$VEHICLE_API_TOKEN\" -H \"Content-Type: application/json\" -d '{\"code\": \"YOUR_CODE\"}'${NC}\n"
          fi
        else
          warn "Could not determine auth status — the service may still be initializing"
          info "Check status manually: curl -s localhost:8100/providers/kia/auth/status -H \"Authorization: Bearer \$VEHICLE_API_TOKEN\""
        fi
      fi
    fi

    # ── Auto-discover vehicle ID ───────────────────────────────
    CURRENT_VID=$(grep -E '^KIA_VEHICLE_ID=' .env | head -1 | cut -d= -f2-)
    if [[ -n "$OTP_DONE" ]] && [[ -z "$CURRENT_VID" ]]; then
      info "Discovering vehicles on your account..."
      VEHICLES_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/vehicles" 2>/dev/null || echo "{}")
      VEHICLE_COUNT=$(echo "$VEHICLES_JSON" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('vehicles', [])))" 2>/dev/null || echo "0")

      if [[ "$VEHICLE_COUNT" == "0" ]]; then
        warn "No vehicles found on account"
      elif [[ "$VEHICLE_COUNT" == "1" ]]; then
        VID=$(echo "$VEHICLES_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)['vehicles'][0]['id'])" 2>/dev/null)
        VNAME=$(echo "$VEHICLES_JSON" | python3 -c "import sys,json; v=json.load(sys.stdin)['vehicles'][0]; print(f\"{v.get('year','')} {v.get('model','')} ({v.get('name','')})\")" 2>/dev/null)
        success "Found vehicle: $VNAME (ID: $VID)"

        # Update .env with the discovered vehicle ID
        if [[ -n "$VID" ]]; then
          sed -i.bak "s/^KIA_VEHICLE_ID=.*/KIA_VEHICLE_ID=$VID/" .env && rm -f .env.bak
          success "Set KIA_VEHICLE_ID=$VID in .env"

          # Recreate the container so it picks up the new env var
          info "Restarting vehicle service with vehicle ID..."
          docker compose up -d vehicle-service >/dev/null 2>&1
          sleep 3
          success "Vehicle service restarted"
        fi
      else
        # Multiple vehicles — let the user choose
        printf "\n"
        info "Found $VEHICLE_COUNT vehicles:"
        echo "$VEHICLES_JSON" | python3 -c "
import sys, json
vehicles = json.load(sys.stdin).get('vehicles', [])
for i, v in enumerate(vehicles, 1):
    print(f\"    {i}) {v.get('year','')} {v.get('model','')} \\\"{v.get('name','')}\\\" (ID: {v.get('id','')})\")" 2>/dev/null
        ask "Select vehicle number" "1"
        VINDEX=$((REPLY - 1))

        VID=$(echo "$VEHICLES_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)['vehicles'][$VINDEX]['id'])" 2>/dev/null || echo "")

        if [[ -n "$VID" ]]; then
          sed -i.bak "s/^KIA_VEHICLE_ID=.*/KIA_VEHICLE_ID=$VID/" .env && rm -f .env.bak
          success "Set KIA_VEHICLE_ID=$VID in .env"

          info "Restarting vehicle service with vehicle ID..."
          docker compose up -d vehicle-service >/dev/null 2>&1
          sleep 3
          success "Vehicle service restarted"
        else
          warn "Could not determine vehicle ID — set KIA_VEHICLE_ID manually in .env"
        fi
      fi
    elif [[ -n "$CURRENT_VID" ]]; then
      success "Vehicle ID already configured: $CURRENT_VID"
    fi
  fi

  # ── Done ──────────────────────────────────────────────────────
  printf "\n"
  printf "  ${GREEN}${BOLD}UniClaw is running!${NC}\n"
  printf "\n"
  printf "  ${DIM}Next steps:${NC}\n"
  printf "  1. Watch the logs:\n"
  printf "     ${DIM}docker compose logs -f zeroclaw${NC}\n"
  if [[ "${ENABLE_WA:-}" == "true" ]] 2>/dev/null; then
    printf "  2. Pair WhatsApp: look for the pair code in the logs, then\n"
    printf "     WhatsApp > Linked Devices > Link with phone number\n"
  fi
  if [[ -z "${OTP_DONE:-}" ]]; then
    printf "  3. Complete OTP authentication if not done above\n"
  fi
  FINAL_VID=$(grep -E '^KIA_VEHICLE_ID=' .env 2>/dev/null | head -1 | cut -d= -f2-)
  if [[ -z "$FINAL_VID" ]]; then
    printf "  4. Set your vehicle ID:\n"
    printf "     ${DIM}curl -s localhost:8100/vehicles -H \"Authorization: Bearer \$VEHICLE_API_TOKEN\"${NC}\n"
    printf "     Then add KIA_VEHICLE_ID=<id> to .env and run: docker compose up -d vehicle-service\n"
  fi
  printf "\n"
  printf "  ${DIM}API docs: http://localhost:8100/docs${NC}\n"
  printf "\n"
}

main "$@"
