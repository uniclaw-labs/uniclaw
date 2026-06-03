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
# ShellCheck: ANSI color variables in printf format strings are intentional and safe
# (they contain only escape sequences, never user input).
# shellcheck disable=SC2059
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

# If stdin is piped (curl | bash), reattach to terminal for prompts.
# Guard the open with a dry-run redirect first: when run from a GUI app
# (e.g. Tauri) /dev/tty exists as a device file but returns ENXIO
# ("Device not configured"), which under set -e would kill the script.
if [[ ! -t 0 ]] && { : < /dev/tty; } 2>/dev/null; then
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
  printf "  ${DIM}Vehicle automation via voice, chat, and messaging${NC}\n"
  printf "\n"
}

# ══════════════════════════════════════════════════════════════════════
# PROVIDER CONFIGURATION FUNCTIONS
# Each configure_<provider>() prompts for credentials.
# Each write_<provider>_env() outputs the .env block to stdout.
# ══════════════════════════════════════════════════════════════════════

# ── Kia Connect USA ──────────────────────────────────────────────────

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

# ── Hyundai / Genesis ────────────────────────────────────────────────

configure_hyundai_kia() {
  printf "\n  ${DIM}── Hyundai / Genesis credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Brand (1=Kia, 2=Hyundai, 3=Genesis)" "2"; HK_BRAND="$REPLY"
  ask "Region (1=Europe, 2=Canada, 3=USA, 4=China, 5=Australia)" "3"; HK_REGION="$REPLY"
  ask_secret "PIN (for remote commands)"; PROVIDER_PIN="$REPLY"
}

write_hyundai_kia_env() {
  printf '# ── Vehicle Provider: Hyundai / Genesis ────────────────────────────\n'
  printf 'HYUNDAI_KIA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'HYUNDAI_KIA_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'HYUNDAI_KIA_BRAND=%s\n' "$HK_BRAND"
  printf 'HYUNDAI_KIA_REGION=%s\n' "$HK_REGION"
  printf 'HYUNDAI_KIA_PIN=%s\n' "$PROVIDER_PIN"
}

# ── Toyota ───────────────────────────────────────────────────────────

configure_toyota() {
  printf "\n  ${DIM}── Toyota credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Region (NA, EU, JP)" "NA"; TOYOTA_REGION="$REPLY"
}

write_toyota_env() {
  printf '# ── Vehicle Provider: Toyota ───────────────────────────────────────\n'
  printf 'TOYOTA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'TOYOTA_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'TOYOTA_REGION=%s\n' "$TOYOTA_REGION"
}

# ── Honda ────────────────────────────────────────────────────────────

configure_honda() {
  printf "\n  ${DIM}── Honda credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Region (NA, EU)" "NA"; HONDA_REGION="$REPLY"
}

write_honda_env() {
  printf '# ── Vehicle Provider: Honda ────────────────────────────────────────\n'
  printf 'HONDA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'HONDA_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'HONDA_REGION=%s\n' "$HONDA_REGION"
}

# ── Nissan ───────────────────────────────────────────────────────────

configure_nissan() {
  printf "\n  ${DIM}── Nissan credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Region (US, EU, JP, AU)" "US"; NISSAN_REGION="$REPLY"
}

write_nissan_env() {
  printf '# ── Vehicle Provider: Nissan ───────────────────────────────────────\n'
  printf 'NISSAN_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'NISSAN_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'NISSAN_REGION=%s\n' "$NISSAN_REGION"
}

# ── Mazda ────────────────────────────────────────────────────────────

configure_mazda() {
  printf "\n  ${DIM}── Mazda credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Region (MNAO=North America, MME=Europe, MJO=Japan)" "MNAO"; MAZDA_REGION="$REPLY"
}

write_mazda_env() {
  printf '# ── Vehicle Provider: Mazda ────────────────────────────────────────\n'
  printf 'MAZDA_EMAIL=%s\n' "$PROVIDER_EMAIL"
  printf 'MAZDA_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'MAZDA_REGION=%s\n' "$MAZDA_REGION"
}

# ── Subaru ───────────────────────────────────────────────────────────

configure_subaru() {
  printf "\n  ${DIM}── Subaru credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask_secret "PIN (for remote commands)"; PROVIDER_PIN="$REPLY"
  ask "Device name" "UniClaw"; SUBARU_DEVICE_NAME="$REPLY"
}

write_subaru_env() {
  printf '# ── Vehicle Provider: Subaru ───────────────────────────────────────\n'
  printf 'SUBARU_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'SUBARU_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'SUBARU_DEVICE_ID=\n'
  printf 'SUBARU_PIN=%s\n' "$PROVIDER_PIN"
  printf 'SUBARU_DEVICE_NAME=%s\n' "$SUBARU_DEVICE_NAME"
}

# ── BMW ──────────────────────────────────────────────────────────────

configure_bmw() {
  printf "\n  ${DIM}── BMW / Mini credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Region (NORTH_AMERICA, REST_OF_WORLD, CHINA)" "NORTH_AMERICA"; BMW_REGION="$REPLY"
}

write_bmw_env() {
  printf '# ── Vehicle Provider: BMW / Mini ───────────────────────────────────\n'
  printf 'BMW_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'BMW_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'BMW_REGION=%s\n' "$BMW_REGION"
}

# ── Mercedes-Benz ────────────────────────────────────────────────────

configure_mercedes() {
  printf "\n  ${DIM}── Mercedes-Benz credentials ──${NC}\n"
  info "Requires Mercedes Developer API credentials (developer.mercedes-benz.com)"
  ask "Client ID"; MERCEDES_CLIENT_ID="$REPLY"
  ask_secret "Client secret"; MERCEDES_CLIENT_SECRET="$REPLY"
  ask_secret "Access token"; MERCEDES_ACCESS_TOKEN="$REPLY"
  ask_secret "Refresh token (optional)"; MERCEDES_REFRESH_TOKEN="$REPLY"
}

write_mercedes_env() {
  printf '# ── Vehicle Provider: Mercedes-Benz ────────────────────────────────\n'
  printf 'MERCEDES_CLIENT_ID=%s\n' "$MERCEDES_CLIENT_ID"
  printf 'MERCEDES_CLIENT_SECRET=%s\n' "$MERCEDES_CLIENT_SECRET"
  printf 'MERCEDES_ACCESS_TOKEN=%s\n' "$MERCEDES_ACCESS_TOKEN"
  printf 'MERCEDES_REFRESH_TOKEN=%s\n' "$MERCEDES_REFRESH_TOKEN"
}

# ── Audi ─────────────────────────────────────────────────────────────

configure_audi() {
  printf "\n  ${DIM}── Audi credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Country code" "US"; AUDI_COUNTRY="$REPLY"
  ask_secret "S-PIN (for remote commands)"; PROVIDER_PIN="$REPLY"
}

write_audi_env() {
  printf '# ── Vehicle Provider: Audi ─────────────────────────────────────────\n'
  printf 'AUDI_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'AUDI_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'AUDI_COUNTRY=%s\n' "$AUDI_COUNTRY"
  printf 'AUDI_SPIN=%s\n' "$PROVIDER_PIN"
}

# ── Volkswagen ───────────────────────────────────────────────────────

configure_volkswagen() {
  printf "\n  ${DIM}── Volkswagen credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_volkswagen_env() {
  printf '# ── Vehicle Provider: Volkswagen ───────────────────────────────────\n'
  printf 'VOLKSWAGEN_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'VOLKSWAGEN_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── Porsche ──────────────────────────────────────────────────────────

configure_porsche() {
  printf "\n  ${DIM}── Porsche credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_porsche_env() {
  printf '# ── Vehicle Provider: Porsche ──────────────────────────────────────\n'
  printf 'PORSCHE_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'PORSCHE_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── Volvo ────────────────────────────────────────────────────────────

configure_volvo() {
  printf "\n  ${DIM}── Volvo credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "VCC API key (from developer.volvocars.com, optional)" ""; VOLVO_VCC_API_KEY="$REPLY"
}

write_volvo_env() {
  printf '# ── Vehicle Provider: Volvo ────────────────────────────────────────\n'
  printf 'VOLVO_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'VOLVO_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'VOLVO_VCC_API_KEY=%s\n' "$VOLVO_VCC_API_KEY"
}

# ── Renault ──────────────────────────────────────────────────────────

configure_renault() {
  printf "\n  ${DIM}── Renault credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Locale" "en_US"; RENAULT_LOCALE="$REPLY"
  ask "Account ID (optional, found in My Renault app)" ""; RENAULT_ACCOUNT_ID="$REPLY"
}

write_renault_env() {
  printf '# ── Vehicle Provider: Renault ──────────────────────────────────────\n'
  printf 'RENAULT_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'RENAULT_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'RENAULT_LOCALE=%s\n' "$RENAULT_LOCALE"
  printf 'RENAULT_ACCOUNT_ID=%s\n' "$RENAULT_ACCOUNT_ID"
}

# ── Polestar ─────────────────────────────────────────────────────────

configure_polestar() {
  printf "\n  ${DIM}── Polestar credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_polestar_env() {
  printf '# ── Vehicle Provider: Polestar ─────────────────────────────────────\n'
  printf 'POLESTAR_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'POLESTAR_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── Skoda ────────────────────────────────────────────────────────────

configure_skoda() {
  printf "\n  ${DIM}── Skoda credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_skoda_env() {
  printf '# ── Vehicle Provider: Skoda ────────────────────────────────────────\n'
  printf 'SKODA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'SKODA_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── SEAT ─────────────────────────────────────────────────────────────

configure_seat() {
  printf "\n  ${DIM}── SEAT credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_seat_env() {
  printf '# ── Vehicle Provider: SEAT ─────────────────────────────────────────\n'
  printf 'SEAT_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'SEAT_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── CUPRA ────────────────────────────────────────────────────────────

configure_cupra() {
  printf "\n  ${DIM}── CUPRA credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_cupra_env() {
  printf '# ── Vehicle Provider: CUPRA ────────────────────────────────────────\n'
  printf 'CUPRA_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'CUPRA_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── Stellantis (Citroen/Peugeot/Fiat/Jeep) ──────────────────────────

configure_stellantis() {
  printf "\n  ${DIM}── Stellantis credentials ──${NC}\n"
  info "Covers Citroen, Peugeot, DS, Opel, Vauxhall, Fiat, Jeep, Alfa Romeo"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "Brand (citroen, peugeot, ds, opel, vauxhall, fiat, jeep, alfaromeo)" "peugeot"; STELLANTIS_BRAND="$REPLY"
  ask "Client ID (from Stellantis developer portal)" ""; STELLANTIS_CLIENT_ID="$REPLY"
  ask_secret "Client secret"; STELLANTIS_CLIENT_SECRET="$REPLY"
}

write_stellantis_env() {
  printf '# ── Vehicle Provider: Stellantis ───────────────────────────────────\n'
  printf 'STELLANTIS_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'STELLANTIS_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'STELLANTIS_BRAND=%s\n' "$STELLANTIS_BRAND"
  printf 'STELLANTIS_CLIENT_ID=%s\n' "$STELLANTIS_CLIENT_ID"
  printf 'STELLANTIS_CLIENT_SECRET=%s\n' "$STELLANTIS_CLIENT_SECRET"
}

# ── Tesla Fleet API ──────────────────────────────────────────────────

configure_tesla_fleet() {
  printf "\n  ${DIM}── Tesla Fleet API credentials ──${NC}\n"
  info "Prerequisites: app registered at developer.tesla.com"
  info "Client ID + Secret enable automatic token refresh and app domain registration."
  ask "Client ID (from developer.tesla.com)" ""; TESLA_CLIENT_ID="$REPLY"
  ask_secret "Client secret"; TESLA_CLIENT_SECRET="$REPLY"
  ask "Fleet region (NA, EU, CN)" "NA"; TESLA_FLEET_REGION="$REPLY"
  ask "App domain (from developer.tesla.com, without https://)"; TESLA_APP_DOMAIN="$REPLY"
  # Strip accidental https:// prefix
  TESLA_APP_DOMAIN="${TESLA_APP_DOMAIN#https://}"
  TESLA_APP_DOMAIN="${TESLA_APP_DOMAIN#http://}"

  # If the public key is already live at the Cloudflare Worker, the Worker is
  # already configured — skip key generation and the deploy prompt entirely.
  local _worker_url="https://${TESLA_APP_DOMAIN}/.well-known/appspecific/com.tesla.3p.public-key.pem"
  if curl -sf --max-time 5 "$_worker_url" 2>/dev/null | grep -q "BEGIN PUBLIC KEY"; then
    success "Public key already deployed at ${TESLA_APP_DOMAIN} — skipping"
  else
    # Not deployed yet. Public key cached locally; private key is ephemeral
    # (generated into a tmp file and deleted immediately — never persisted).
    local _pub="./secrets/tesla_public.pem"
    mkdir -p ./secrets 2>/dev/null || true
    if [[ ! -f "$_pub" ]]; then
      local _tmp_priv
      _tmp_priv=$(mktemp)
      if openssl ecparam -name prime256v1 -genkey -noout -out "$_tmp_priv" 2>/dev/null; then
        openssl ec -in "$_tmp_priv" -pubout -out "$_pub" 2>/dev/null || true
      fi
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
}

write_tesla_fleet_env() {
  printf '# ── Vehicle Provider: Tesla Fleet API ──────────────────────────────\n'
  printf 'TESLA_CLIENT_ID=%s\n' "$TESLA_CLIENT_ID"
  printf 'TESLA_CLIENT_SECRET=%s\n' "$TESLA_CLIENT_SECRET"
  printf 'TESLA_FLEET_REGION=%s\n' "${TESLA_FLEET_REGION:-NA}"
  printf 'TESLA_APP_DOMAIN=%s\n' "${TESLA_APP_DOMAIN:-}"
  printf 'TESLA_ACCESS_TOKEN=\n'
  printf 'TESLA_REFRESH_TOKEN=\n'
}

# ── OAuth2 bearer token (the only supported authentication method) ───────────
# Exchanges the zeroclaw OAuth client credentials for a short-lived JWT and
# prints the access token to stdout. Reads the client secret from
# secrets/oauth_zeroclaw_secret (written at generation time) or .env.
# Returns nothing on failure (callers degrade gracefully).
_setup_fetch_oauth_token() {
  local api_base="${1:-http://localhost:8100}"
  local cid csec
  cid=$(grep -E '^OAUTH_ZEROCLAW_CLIENT_ID=' .env 2>/dev/null | head -1 | cut -d= -f2-) || true
  cid="${cid:-zeroclaw}"
  csec=$(cat secrets/oauth_zeroclaw_secret 2>/dev/null) || true
  if [[ -z "$csec" ]]; then
    csec=$(grep -E '^OAUTH_ZEROCLAW_CLIENT_SECRET=' .env 2>/dev/null | head -1 | cut -d= -f2-) || true
  fi
  [[ -z "$cid" || -z "$csec" ]] && return 0
  local resp
  resp=$(curl -sf -X POST \
    --data-urlencode "grant_type=client_credentials" \
    --data-urlencode "client_id=${cid}" \
    --data-urlencode "client_secret=${csec}" \
    --data-urlencode "scope=vehicles:read vehicles:write providers:read providers:write" \
    "${api_base}/oauth/token" 2>/dev/null) || return 0
  printf '%s' "$resp" | python3 -c \
    'import sys,json; print(json.load(sys.stdin).get("access_token",""))' 2>/dev/null || true
}

# ── Tesla Fleet API: browser-based PKCE OAuth2 user authorization ────────────
# Starts a local listener on port 8085, opens the Tesla login URL in the browser,
# waits for the callback, then exchanges the code for access + refresh tokens.
# Returns 0 on success, 1 on failure/timeout (setup continues either way).
_tesla_fleet_pkce_auth() {
  local api_base="$1" api_token="$2"
  local auth_header="Authorization: Bearer $api_token"

  # Step 1 — Register the app with the Tesla Fleet API region (one-time, idempotent).
  # This must happen before user tokens can call Fleet API endpoints.
  local _app_domain="${TESLA_APP_DOMAIN:-}"
  _app_domain="${_app_domain#https://}"; _app_domain="${_app_domain#http://}"
  if [[ -z "$_app_domain" ]]; then
    warn "TESLA_APP_DOMAIN not set — skipping app registration (set it with setup.sh add-provider)"
  else
    info "Registering Tesla Fleet API app with Tesla (one-time, safe to re-run)..."
    if docker compose exec -T \
        -e TESLA_APP_DOMAIN="$_app_domain" \
        vehicle-service python3 /app/register_app.py 2>&1 | \
        grep -v "^$" | sed 's/^/  /'; then
      success "Tesla Fleet API app registered"
    else
      warn "App registration step failed — will attempt browser login anyway"
    fi
  fi

  # tesla_fleet_auth.py requires Python 3.9+
  if ! python3 --version 2>/dev/null | grep -qE "3\.(9|1[0-9])"; then
    warn "Python 3.9+ is required for Tesla Fleet auth — install it and re-run setup.sh"
    return 1
  fi

  while true; do
    # Run the browser PKCE flow + token exchange
    if ! python3 scripts/tesla_fleet_auth.py "$api_base" "$api_token" ".env"; then
      printf "\n"
      ask "Tesla sign-in did not complete. Try again? [Y/n]"
      case "${REPLY:-Y}" in
        [Nn]*) warn "Tesla Fleet API authorization skipped — run ./setup.sh to retry later"
               return 1 ;;
      esac
      continue
    fi

    # Token exchange succeeded — the service now has the token in memory.
    # Verify that Tesla vehicles are actually visible before declaring success.
    info "Verifying Tesla vehicles are visible..."
    local attempts=0 tesla_count=0
    while [[ $attempts -lt 15 ]]; do
      local vehicles_json
      vehicles_json=$(curl -sf -H "$auth_header" "$api_base/vehicles" 2>/dev/null || echo "{}")
      tesla_count=$(printf '%s' "$vehicles_json" | grep -o '"provider":"tesla_fleet"' | wc -l | tr -d ' ')
      if [[ "$tesla_count" -gt 0 ]]; then
        break
      fi
      sleep 2
      attempts=$((attempts + 1))
    done

    if [[ "$tesla_count" -gt 0 ]]; then
      success "Tesla Fleet API: authorized — $tesla_count vehicle(s) confirmed"
      OTP_DONE=1
      return 0
    fi

    # Token was exchanged but no vehicles discovered
    printf "\n"
    warn "Authorization succeeded but no Tesla vehicles found on this account"
    ask "Retry with a different Tesla account? [Y/n]"
    case "${REPLY:-Y}" in
      [Nn]*) warn "Tesla Fleet API setup incomplete — run ./setup.sh to retry later"
             return 1 ;;
    esac
  done
}

# ── Tesla Personal Account ────────────────────────────────────────────

configure_tesla_personal() {
  printf "\n  ${DIM}── Tesla Personal Account credentials ──${NC}\n"
  info "Uses your tesla.com account — enables Powerwall and vehicle control"
  ask "Email (tesla.com account)"; TESLA_USERNAME="$REPLY"
  ask_secret "Password"; TESLA_PASSWORD="$REPLY"
}

write_tesla_personal_env() {
  printf '# ── Vehicle Provider: Tesla Personal Account ───────────────────────\n'
  printf 'TESLA_USERNAME=%s\n' "$TESLA_USERNAME"
  printf 'TESLA_PASSWORD=%s\n' "$TESLA_PASSWORD"
}

# ── Ford ─────────────────────────────────────────────────────────────

configure_ford() {
  printf "\n  ${DIM}── Ford (FordPass) credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "VIN (optional, auto-discovered otherwise)" ""; FORD_VIN="$REPLY"
}

write_ford_env() {
  printf '# ── Vehicle Provider: Ford ─────────────────────────────────────────\n'
  printf 'FORD_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'FORD_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'FORD_VIN=%s\n' "$FORD_VIN"
}

# ── Chevrolet / GM (OnStar) ─────────────────────────────────────────

configure_onstar() {
  printf "\n  ${DIM}── Chevrolet / GM (OnStar) credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask_secret "PIN (for remote commands)"; PROVIDER_PIN="$REPLY"
  ask "VIN (optional, auto-discovered otherwise)" ""; ONSTAR_VIN="$REPLY"
}

write_onstar_env() {
  printf '# ── Vehicle Provider: Chevrolet / GM (OnStar) ──────────────────────\n'
  printf 'ONSTAR_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'ONSTAR_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'ONSTAR_PIN=%s\n' "$PROVIDER_PIN"
  printf 'ONSTAR_VIN=%s\n' "$ONSTAR_VIN"
}

# ── Rivian ───────────────────────────────────────────────────────────

configure_rivian() {
  printf "\n  ${DIM}── Rivian credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
  ask "OTP delivery (EMAIL or SMS)" "EMAIL"; PROVIDER_OTP="$REPLY"
}

write_rivian_env() {
  printf '# ── Vehicle Provider: Rivian ───────────────────────────────────────\n'
  printf 'RIVIAN_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'RIVIAN_PASSWORD=%s\n' "$PROVIDER_PASS"
  printf 'RIVIAN_OTP_NOTIFY_TYPE=%s\n' "$PROVIDER_OTP"
}

# ── Lucid ────────────────────────────────────────────────────────────

configure_lucid() {
  printf "\n  ${DIM}── Lucid Motors credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_lucid_env() {
  printf '# ── Vehicle Provider: Lucid Motors ─────────────────────────────────\n'
  printf 'LUCID_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'LUCID_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── Jaguar / Land Rover ─────────────────────────────────────────────

configure_jlr() {
  printf "\n  ${DIM}── Jaguar / Land Rover credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_jlr_env() {
  printf '# ── Vehicle Provider: Jaguar / Land Rover ──────────────────────────\n'
  printf 'JLR_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'JLR_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── BYD ──────────────────────────────────────────────────────────────

configure_byd() {
  printf "\n  ${DIM}── BYD credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_byd_env() {
  printf '# ── Vehicle Provider: BYD ──────────────────────────────────────────\n'
  printf 'BYD_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'BYD_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── NIO ──────────────────────────────────────────────────────────────

configure_nio() {
  printf "\n  ${DIM}── NIO credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_nio_env() {
  printf '# ── Vehicle Provider: NIO ────────────────────────────────────────\n'
  printf 'NIO_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'NIO_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ── XPeng ────────────────────────────────────────────────────────────

configure_xpeng() {
  printf "\n  ${DIM}── XPeng credentials ──${NC}\n"
  ask "Email"; PROVIDER_EMAIL="$REPLY"
  ask_secret "Password"; PROVIDER_PASS="$REPLY"
}

write_xpeng_env() {
  printf '# ── Vehicle Provider: XPeng ──────────────────────────────────────\n'
  printf 'XPENG_USERNAME=%s\n' "$PROVIDER_EMAIL"
  printf 'XPENG_PASSWORD=%s\n' "$PROVIDER_PASS"
}

# ══════════════════════════════════════════════════════════════════════
# CHANNEL CONFIGURATION FUNCTIONS
# Each configure_<channel>() prompts for channel-specific settings.
# Each write_<channel>_env() outputs the .env block to stdout.
# ══════════════════════════════════════════════════════════════════════

configure_whatsapp() {
  printf "\n  ${DIM}── WhatsApp Web ──${NC}\n"
  ask "Phone number (digits only, with country code, no +)"; WA_PHONE="$REPLY"
  WA_ALLOWED="+${WA_PHONE}"
}

write_whatsapp_env() {
  printf 'ENABLE_WHATSAPP=true\n'
  printf 'WHATSAPP_PHONE=%s\n' "$WA_PHONE"
  printf 'WHATSAPP_ALLOWED=%s\n' "$WA_ALLOWED"
  printf 'WHATSAPP_ALLOWED_CHAT=\n'
}

configure_telegram() {
  printf "\n  ${DIM}── Telegram ──${NC}\n"
  ask_secret "Bot token (from @BotFather)"; TG_TOKEN="$REPLY"
  ask "User ID or @username"; TG_USER="$REPLY"
}

write_telegram_env() {
  printf 'ENABLE_TELEGRAM=true\n'
  printf 'TELEGRAM_BOT_TOKEN=%s\n' "$TG_TOKEN"
  printf 'TELEGRAM_ALLOWED_USER=%s\n' "$TG_USER"
}

configure_discord() {
  printf "\n  ${DIM}── Discord ──${NC}\n"
  ask_secret "Bot token"; DISCORD_TOKEN="$REPLY"
  ask "Allowed user IDs (comma-separated)"; DISCORD_USERS="$REPLY"
}

write_discord_env() {
  printf 'ENABLE_DISCORD=true\n'
  printf 'DISCORD_BOT_TOKEN=%s\n' "$DISCORD_TOKEN"
  printf 'DISCORD_ALLOWED_USERS=%s\n' "$DISCORD_USERS"
}

configure_slack() {
  printf "\n  ${DIM}── Slack ──${NC}\n"
  ask_secret "Bot token (xoxb-...)"; SLACK_BOT_TOKEN="$REPLY"
  ask_secret "App token (xapp-...)"; SLACK_APP_TOKEN="$REPLY"
  ask "Allowed user IDs (comma-separated, optional)" ""; SLACK_USERS="$REPLY"
}

write_slack_env() {
  printf 'ENABLE_SLACK=true\n'
  printf 'SLACK_BOT_TOKEN=%s\n' "$SLACK_BOT_TOKEN"
  printf 'SLACK_APP_TOKEN=%s\n' "$SLACK_APP_TOKEN"
  printf 'SLACK_ALLOWED_USERS=%s\n' "$SLACK_USERS"
}

configure_matrix() {
  printf "\n  ${DIM}── Matrix ──${NC}\n"
  ask "Homeserver URL" "https://matrix.org"; MATRIX_HOMESERVER="$REPLY"
  ask_secret "Access token"; MATRIX_TOKEN="$REPLY"
  ask "Allowed users (@user:server, comma-separated)"; MATRIX_USERS="$REPLY"
}

write_matrix_env() {
  printf 'ENABLE_MATRIX=true\n'
  printf 'MATRIX_HOMESERVER=%s\n' "$MATRIX_HOMESERVER"
  printf 'MATRIX_ACCESS_TOKEN=%s\n' "$MATRIX_TOKEN"
  printf 'MATRIX_ALLOWED_USERS=%s\n' "$MATRIX_USERS"
}

configure_mattermost() {
  printf "\n  ${DIM}── Mattermost ──${NC}\n"
  ask "Server URL (https://your-mattermost.example.com)"; MATTERMOST_URL="$REPLY"
  ask_secret "Bot token"; MATTERMOST_TOKEN="$REPLY"
  ask "Allowed user IDs (comma-separated, optional)" ""; MATTERMOST_USERS="$REPLY"
}

write_mattermost_env() {
  printf 'ENABLE_MATTERMOST=true\n'
  printf 'MATTERMOST_URL=%s\n' "$MATTERMOST_URL"
  printf 'MATTERMOST_TOKEN=%s\n' "$MATTERMOST_TOKEN"
  printf 'MATTERMOST_ALLOWED_USERS=%s\n' "$MATTERMOST_USERS"
}

configure_irc() {
  printf "\n  ${DIM}── IRC ──${NC}\n"
  ask "Server" "irc.libera.chat"; IRC_SERVER="$REPLY"
  ask "Port" "6697"; IRC_PORT="$REPLY"
  ask "Nick" "uniclaw-bot"; IRC_NICK="$REPLY"
  ask "Channels (comma-separated)" "#uniclaw"; IRC_CHANNELS="$REPLY"
  ask "Allowed nicks (comma-separated, optional)" ""; IRC_USERS="$REPLY"
}

write_irc_env() {
  printf 'ENABLE_IRC=true\n'
  printf 'IRC_SERVER=%s\n' "$IRC_SERVER"
  printf 'IRC_PORT=%s\n' "$IRC_PORT"
  printf 'IRC_NICK=%s\n' "$IRC_NICK"
  printf 'IRC_CHANNELS=%s\n' "$IRC_CHANNELS"
  printf 'IRC_ALLOWED_USERS=%s\n' "$IRC_USERS"
}

configure_lark() {
  printf "\n  ${DIM}── Lark / Feishu ──${NC}\n"
  ask "App ID"; LARK_APP_ID="$REPLY"
  ask_secret "App secret"; LARK_APP_SECRET="$REPLY"
  ask "Allowed user IDs (comma-separated, optional)" ""; LARK_USERS="$REPLY"
}

write_lark_env() {
  printf 'ENABLE_LARK=true\n'
  printf 'LARK_APP_ID=%s\n' "$LARK_APP_ID"
  printf 'LARK_APP_SECRET=%s\n' "$LARK_APP_SECRET"
  printf 'LARK_ALLOWED_USERS=%s\n' "$LARK_USERS"
}

configure_email() {
  printf "\n  ${DIM}── Email (IMAP + SMTP) ──${NC}\n"
  ask "IMAP host" "imap.gmail.com"; EMAIL_IMAP_HOST="$REPLY"
  ask "SMTP host" "smtp.gmail.com"; EMAIL_SMTP_HOST="$REPLY"
  ask "Email address"; EMAIL_USERNAME="$REPLY"
  ask_secret "Password (or app password)"; EMAIL_PASSWORD="$REPLY"
  ask "Allowed sender addresses (comma-separated)"; EMAIL_SENDERS="$REPLY"
}

write_email_env() {
  printf 'ENABLE_EMAIL=true\n'
  printf 'EMAIL_IMAP_HOST=%s\n' "$EMAIL_IMAP_HOST"
  printf 'EMAIL_SMTP_HOST=%s\n' "$EMAIL_SMTP_HOST"
  printf 'EMAIL_USERNAME=%s\n' "$EMAIL_USERNAME"
  printf 'EMAIL_PASSWORD=%s\n' "$EMAIL_PASSWORD"
  printf 'EMAIL_ALLOWED_SENDERS=%s\n' "$EMAIL_SENDERS"
}

configure_webhook() {
  printf "\n  ${DIM}── Webhook ──${NC}\n"
  ask "Webhook port" "8080"; WEBHOOK_PORT="$REPLY"
  ask_secret "Webhook secret (for HMAC verification)"; WEBHOOK_SECRET="$REPLY"
}

write_webhook_env() {
  printf 'ENABLE_WEBHOOK=true\n'
  printf 'WEBHOOK_SECRET=%s\n' "$WEBHOOK_SECRET"
  printf 'WEBHOOK_PORT=%s\n' "$WEBHOOK_PORT"
}

configure_whatsapp_business() {
  printf "\n  ${DIM}── WhatsApp Business (Meta Cloud API) ──${NC}\n"
  ask_secret "Permanent access token"; WA_BIZ_TOKEN="$REPLY"
  ask "Phone number ID"; WA_BIZ_PHONE_ID="$REPLY"
  ask "Verify token (for webhook validation)"; WA_BIZ_VERIFY="$REPLY"
}

write_whatsapp_business_env() {
  printf 'ENABLE_WHATSAPP_BUSINESS=true\n'
  printf 'WHATSAPP_BUSINESS_TOKEN=%s\n' "$WA_BIZ_TOKEN"
  printf 'WHATSAPP_BUSINESS_PHONE_ID=%s\n' "$WA_BIZ_PHONE_ID"
  printf 'WHATSAPP_VERIFY_TOKEN=%s\n' "$WA_BIZ_VERIFY"
}

# ══════════════════════════════════════════════════════════════════════
# PROVIDER / CHANNEL LOOKUP TABLES
# Maps menu number -> (slug, configure function, write function, display name)
# ══════════════════════════════════════════════════════════════════════

# Single source of truth for provider number → slug → display name
# Format: "number:slug:Display Name"
_PROVIDERS=(
  "1:kia:Kia Connect"
  "2:hyundai_kia:Hyundai/Genesis"
  "3:toyota:Toyota"
  "4:honda:Honda"
  "5:nissan:Nissan"
  "6:mazda:Mazda"
  "7:subaru:Subaru"
  "8:bmw:BMW"
  "9:mercedes:Mercedes-Benz"
  "10:audi:Audi"
  "11:volkswagen:Volkswagen"
  "12:porsche:Porsche"
  "13:volvo:Volvo"
  "14:renault:Renault"
  "15:polestar:Polestar"
  "16:skoda:Skoda"
  "17:seat:SEAT"
  "18:cupra:CUPRA"
  "19:stellantis:Stellantis"
  "20:tesla_fleet:Tesla Fleet API"
  "21:ford:Ford"
  "22:onstar:Chevrolet/GM"
  "23:rivian:Rivian"
  "24:lucid:Lucid"
  "25:byd:BYD"
  "26:nio:NIO"
  "27:xpeng:XPeng"
  "28:jlr:Jaguar/Land Rover"
  "29:demo:Demo mode"
  "30:tesla_personal:Tesla Personal Account"
)

# Single source of truth for channel number → slug → display name
# Format: "number:slug:Display Name"
_CHANNELS=(
  "1:whatsapp:WhatsApp Web"
  "2:telegram:Telegram"
  "3:discord:Discord"
  "4:slack:Slack"
  "5:matrix:Matrix"
  "6:mattermost:Mattermost"
  "7:irc:IRC"
  "8:lark:Lark"
  "9:email:Email"
  "10:webhook:Webhook"
  "11:whatsapp_business:WhatsApp Business"
)

# Provider: number -> slug
provider_slug_for() {
  local num="$1"
  for _entry in "${_PROVIDERS[@]}"; do
    [[ "${_entry%%:*}" == "$num" ]] && { echo "${_entry#*:}" | cut -d: -f1; return; }
  done
  echo ""
}

# Provider: number -> display name
provider_name_for() {
  local num="$1"
  for _entry in "${_PROVIDERS[@]}"; do
    [[ "${_entry%%:*}" == "$num" ]] && { echo "${_entry#*:}" | cut -d: -f2-; return; }
  done
  echo "Unknown"
}

# Channel: number -> slug
channel_slug_for() {
  local num="$1"
  for _entry in "${_CHANNELS[@]}"; do
    [[ "${_entry%%:*}" == "$num" ]] && { echo "${_entry#*:}" | cut -d: -f1; return; }
  done
  echo ""
}

# Channel: number -> display name
channel_name_for() {
  local num="$1"
  for _entry in "${_CHANNELS[@]}"; do
    [[ "${_entry%%:*}" == "$num" ]] && { echo "${_entry#*:}" | cut -d: -f2-; return; }
  done
  echo "Unknown"
}

# ══════════════════════════════════════════════════════════════════════
# SHARED HELPERS — used by fresh setup AND add-provider / add-channel modes
# ══════════════════════════════════════════════════════════════════════

# ── Safely upsert KEY=VALUE in .env (updates in-place or appends) ────────────
# Any existing _ENCRYPTED variant is removed first so the encrypt service can
# re-encrypt the fresh plaintext value on next run.
# Usage: _upsert_env_line KEY VALUE [file]
_upsert_env_line() {
  local key="$1" val="$2" file="${3:-.env}"
  sed -i.bak "/^${key}_ENCRYPTED=/d" "$file" 2>/dev/null && rm -f "${file}.bak"
  if grep -qE "^${key}=" "$file" 2>/dev/null; then
    sed -i.bak "s|^${key}=.*|${key}=${val}|" "$file" && rm -f "${file}.bak"
  else
    printf '%s=%s\n' "$key" "$val" >> "$file"
  fi
}

# ── Re-encrypt .env via the Docker encrypt-decrypt service ───────────────────
_docker_reencrypt() {
  info "Migrating plaintext secrets..."
  docker compose build --quiet encrypt-decrypt 2>/dev/null || true
  docker compose run --rm --entrypoint python encrypt-decrypt -m uniclaw.migrate_secrets --mode docker
  info "Re-encrypting credentials..."
  docker compose run --rm encrypt-decrypt
  success "Credentials re-encrypted"
}

# ── Provider selection menu (sets PROVIDER, PROVIDER_SLUG, PROVIDER_NAME, DEMO_ENABLED) ──
_select_provider() {
  printf "\n  ${DIM}── Vehicle provider ──${NC}\n"
  printf "    ${BOLD}Asian brands:${NC}\n"
  printf "      1) Kia Connect          2) Hyundai/Genesis\n"
  printf "      3) Toyota               4) Honda\n"
  printf "      5) Nissan               6) Mazda\n"
  printf "      7) Subaru\n"
  printf "    ${BOLD}European brands:${NC}\n"
  printf "      8) BMW                  9) Mercedes-Benz\n"
  printf "     10) Audi                11) Volkswagen\n"
  printf "     12) Porsche             13) Volvo\n"
  printf "     14) Renault             15) Polestar\n"
  printf "     16) Skoda               17) SEAT\n"
  printf "     18) CUPRA               19) Stellantis\n"
  printf "    ${BOLD}American brands:${NC}\n"
  printf "     20) Tesla Fleet API    21) Ford\n"
  printf "     22) Chevrolet/GM        23) Rivian\n"
  printf "     24) Lucid               30) Tesla Personal (Powerwall)\n"
  printf "    ${BOLD}Chinese brands:${NC}\n"
  printf "     25) BYD                 26) NIO\n"
  printf "     27) XPeng\n"
  printf "    ${BOLD}Other:${NC}\n"
  printf "     28) Jaguar/Land Rover\n"
  printf "     29) Demo mode (fake vehicles)\n"
  ask "Choice" "1"; PROVIDER="$REPLY"

  PROVIDER_SLUG=$(provider_slug_for "$PROVIDER")
  PROVIDER_NAME=$(provider_name_for "$PROVIDER")

  if [[ -z "$PROVIDER_SLUG" ]]; then
    warn "Invalid choice — defaulting to Kia Connect"
    PROVIDER=1
    PROVIDER_SLUG="kia"
    PROVIDER_NAME="Kia Connect"
  fi

  DEMO_ENABLED=false
  case "$PROVIDER_SLUG" in
    demo) DEMO_ENABLED=true ;;
    *)    "configure_${PROVIDER_SLUG}" ;;
  esac

  success "Selected provider: $PROVIDER_NAME"
}

# ── Channel selection menu (sets SELECTED_CHANNELS, CHANNEL_NAMES, OAuth vars) ──
_select_channels_with_oauth() {
  printf "\n  ${DIM}── Messaging channels (select multiple) ──${NC}\n"
  printf "    ${BOLD}Chat apps:${NC}\n"
  printf "      1) WhatsApp Web        2) Telegram\n"
  printf "      3) Discord             4) Slack\n"
  printf "      5) Matrix              6) Mattermost\n"
  printf "      7) IRC                 8) Lark\n"
  printf "    ${BOLD}Other:${NC}\n"
  printf "      9) Email              10) Webhook\n"
  printf "     11) WhatsApp Business\n"
  ask "Enter channel numbers (comma-separated, e.g. 1,2)" "1"
  CHANNEL_INPUT="$REPLY"

  SELECTED_CHANNELS=()
  IFS=',' read -ra CHANNEL_PARTS <<< "$CHANNEL_INPUT"
  for part in "${CHANNEL_PARTS[@]}"; do
    num=$(echo "$part" | tr -d ' ')
    slug=$(channel_slug_for "$num")
    if [[ -n "$slug" ]]; then
      SELECTED_CHANNELS+=("$num")
    else
      warn "Ignoring invalid channel number: $num"
    fi
  done

  if [[ ${#SELECTED_CHANNELS[@]} -eq 0 ]]; then
    warn "No valid channels selected — defaulting to WhatsApp Web"
    SELECTED_CHANNELS=(1)
  fi

  CHANNEL_NAMES=""
  for ch in "${SELECTED_CHANNELS[@]}"; do
    name=$(channel_name_for "$ch")
    if [[ -n "$CHANNEL_NAMES" ]]; then
      CHANNEL_NAMES="$CHANNEL_NAMES, $name"
    else
      CHANNEL_NAMES="$name"
    fi
  done
  success "Selected channels: $CHANNEL_NAMES"

  for ch in "${SELECTED_CHANNELS[@]}"; do
    slug=$(channel_slug_for "$ch")
    "configure_${slug}"
  done

  SLACK_CLIENT_ID="" SLACK_CLIENT_SECRET=""
  DISCORD_CLIENT_ID=""
  META_APP_ID="" META_APP_SECRET=""
  CHANNEL_OAUTH_CONFIGURED=false

  for ch in "${SELECTED_CHANNELS[@]}"; do
    slug=$(channel_slug_for "$ch")
    case "$slug" in
      slack)
        printf "\n  ${DIM}── Slack OAuth2 (optional — enables browser-based bot token setup) ──${NC}\n"
        printf "  ${DIM}Register an app at https://api.slack.com/apps and add redirect URI:${NC}\n"
        printf "  ${DIM}http://localhost:8100/channels/slack/auth/oauth/callback${NC}\n"
        ask "Slack OAuth2 App Client ID (leave blank to skip)" ""; SLACK_CLIENT_ID="$REPLY"
        if [[ -n "$SLACK_CLIENT_ID" ]]; then
          ask_secret "Slack OAuth2 App Client Secret"; SLACK_CLIENT_SECRET="$REPLY"
          CHANNEL_OAUTH_CONFIGURED=true
        fi
        ;;
      discord)
        printf "\n  ${DIM}── Discord OAuth2 (optional — generates bot invite URL) ──${NC}\n"
        printf "  ${DIM}Register an app at https://discord.com/developers/applications${NC}\n"
        ask "Discord App Client ID (leave blank to skip)" ""; DISCORD_CLIENT_ID="$REPLY"
        if [[ -n "$DISCORD_CLIENT_ID" ]]; then
          CHANNEL_OAUTH_CONFIGURED=true
        fi
        ;;
      whatsapp_business)
        printf "\n  ${DIM}── WhatsApp Business OAuth2 (optional — enables browser-based token setup) ──${NC}\n"
        printf "  ${DIM}Register an app at https://developers.facebook.com and add redirect URI:${NC}\n"
        printf "  ${DIM}http://localhost:8100/channels/whatsapp_business/auth/oauth/callback${NC}\n"
        ask "Meta App ID (leave blank to skip)" ""; META_APP_ID="$REPLY"
        if [[ -n "$META_APP_ID" ]]; then
          ask_secret "Meta App Secret"; META_APP_SECRET="$REPLY"
          CHANNEL_OAUTH_CONFIGURED=true
        fi
        ;;
    esac
  done
}

# ── Add a vehicle provider to an existing Docker installation ────────────────
_mode_add_provider() {
  if [[ ! -f .env ]]; then
    die "No .env found — run a fresh setup first (option 1)"
  fi

  printf "\n${BOLD}  Adding a vehicle provider${NC}\n"
  _select_provider

  if [[ "$PROVIDER_SLUG" == "demo" ]]; then
    _upsert_env_line "DEMO_ENABLED" "true"
    success "Demo mode enabled in .env"
    _docker_reencrypt
    return
  fi

  local _tmp
  _tmp=$(mktemp)
  "write_${PROVIDER_SLUG}_env" > "$_tmp"
  while IFS= read -r _line; do
    [[ -z "$_line" || "$_line" =~ ^# ]] && continue
    _upsert_env_line "${_line%%=*}" "${_line#*=}"
  done < "$_tmp"
  rm -f "$_tmp"
  success "$PROVIDER_NAME credentials written to .env"

  _docker_reencrypt

  if docker compose ps vehicle-service 2>/dev/null | grep -qE "Up|running"; then
    info "Restarting vehicle service..."
    docker compose up -d vehicle-service >/dev/null 2>&1

    # Mint a short-lived OAuth2 bearer token (the only supported auth method)
    local _tok
    _tok=$(_setup_fetch_oauth_token "http://localhost:8100") || true

    if [[ "$PROVIDER_SLUG" == "tesla_fleet" ]]; then
      # Tesla Fleet API requires browser-based PKCE OAuth2 to obtain a user token.
      # Run the full flow now so setup does not exit until vehicles are confirmed.
      local _api_base="http://localhost:8100"
      info "Waiting for vehicle service to start..."
      local _hi
      for _hi in $(seq 1 15); do
        curl -sf "$_api_base/health" >/dev/null 2>&1 && break
        sleep 2
      done
      if ! curl -sf "$_api_base/health" >/dev/null 2>&1; then
        warn "Vehicle service did not start — run: docker compose logs vehicle-service"
        warn "Complete Tesla authorization later:"
        printf "     ${DIM}python3 scripts/tesla_fleet_auth.py http://localhost:8100 <ACCESS_TOKEN> .env${NC}\n"
      else
        success "Vehicle service is up"
        local _has_tok
        _has_tok=$(grep -E '^TESLA_ACCESS_TOKEN=.+' .env 2>/dev/null | head -1 | cut -d= -f2-) || true
        if [[ -z "$_has_tok" ]]; then
          # Loop until user completes login or explicitly gives up
          _tesla_fleet_pkce_auth "$_api_base" "$_tok" || true
          # Re-encrypt so any newly written tokens are encrypted at rest
          _docker_reencrypt
          info "Restarting vehicle service to load persisted tokens..."
          docker compose up -d vehicle-service >/dev/null 2>&1
          sleep 3
          success "Vehicle service restarted with Tesla tokens"
        else
          sleep 3
          success "Vehicle service restarted"
          info "TESLA_ACCESS_TOKEN already present — skipping browser login"
        fi
      fi
    else
      sleep 3
      success "Vehicle service restarted"
      # shellcheck disable=SC2016
      [[ -z "$_tok" ]] && _tok='<OAuth access token — see docs/development.md>'
      info "Check authentication:"
      printf "     ${DIM}curl -s localhost:8100/providers/%s/auth/status \\${NC}\n" "$PROVIDER_SLUG"
      printf "     ${DIM}  -H \"Authorization: Bearer %s\"${NC}\n" "$_tok"
    fi
  else
    info "Services not running — start with: docker compose up -d"
    if [[ "$PROVIDER_SLUG" == "tesla_fleet" ]]; then
      info "After starting, complete Tesla authorization with:"
      printf "     ${DIM}python3 scripts/tesla_fleet_auth.py http://localhost:8100 <ACCESS_TOKEN> .env${NC}\n"
    fi
  fi

  printf "\n  ${GREEN}${BOLD}Provider added!${NC}\n"
  printf "  ${DIM}API docs: http://localhost:8100/docs${NC}\n\n"
}

# ── Add a messaging channel to an existing Docker installation ───────────────
_mode_add_channel() {
  if [[ ! -f .env ]]; then
    die "No .env found — run a fresh setup first (option 1)"
  fi

  printf "\n${BOLD}  Adding a messaging channel${NC}\n"
  _select_channels_with_oauth

  local _tmp
  _tmp=$(mktemp)
  for ch in "${SELECTED_CHANNELS[@]}"; do
    slug=$(channel_slug_for "$ch")
    "write_${slug}_env" > "$_tmp"
    while IFS= read -r _line; do
      [[ -z "$_line" || "$_line" =~ ^# ]] && continue
      _upsert_env_line "${_line%%=*}" "${_line#*=}"
    done < "$_tmp"
  done
  rm -f "$_tmp"

  if [[ "$CHANNEL_OAUTH_CONFIGURED" == "true" ]]; then
    _upsert_env_line "UNICLAW_PUBLIC_URL" "http://localhost:8100"
    [[ -n "${SLACK_CLIENT_ID:-}" ]]     && _upsert_env_line "SLACK_CLIENT_ID"     "$SLACK_CLIENT_ID"
    [[ -n "${SLACK_CLIENT_SECRET:-}" ]] && _upsert_env_line "SLACK_CLIENT_SECRET" "$SLACK_CLIENT_SECRET"
    [[ -n "${DISCORD_CLIENT_ID:-}" ]]   && _upsert_env_line "DISCORD_CLIENT_ID"   "$DISCORD_CLIENT_ID"
    [[ -n "${META_APP_ID:-}" ]]         && _upsert_env_line "META_APP_ID"         "$META_APP_ID"
    [[ -n "${META_APP_SECRET:-}" ]]     && _upsert_env_line "META_APP_SECRET"     "$META_APP_SECRET"
  fi
  success "Channel configuration written to .env"

  _docker_reencrypt

  if docker compose ps 2>/dev/null | grep -qE "zeroclaw.+(Up|running)"; then
    info "Restarting ZeroClaw to activate new channel..."
    docker compose exec -T zeroclaw \
      sh -c 'find /home/zeroclaw/.zeroclaw/workspace/sessions -name "*.jsonl" \
             -exec truncate -s 0 {} \; 2>/dev/null' 2>/dev/null || true
    docker compose restart zeroclaw >/dev/null 2>&1
    success "ZeroClaw restarted"
  elif docker ps 2>/dev/null | grep -q "zeroclaw"; then
    info "ZeroClaw container present but stopped — start with: docker compose up -d"
  fi

  printf "\n  ${GREEN}${BOLD}Channel(s) added!${NC}\n"
  for ch in "${SELECTED_CHANNELS[@]}"; do
    slug=$(channel_slug_for "$ch")
    if [[ "$slug" == "whatsapp" ]]; then
      printf "  Pair WhatsApp: look for the pair code in the logs, then\n"
      printf "  WhatsApp > Linked Devices > Link with phone number\n"
    fi
  done
  printf "\n"
}

# ── Main ────────────────────────────────────────────────────────────

main() {
  banner

  # ── Deployment mode selection ─────────────────────────────────
  printf "\n  ${DIM}── Deployment mode ──${NC}\n"
  printf "    1) Docker  (recommended — requires Docker Desktop)\n"
  printf "    2) Local   (no Docker — Python + optional Rust)\n"
  ask "Select mode" "1"
  if [[ "${REPLY:-1}" == "2" ]]; then
    ask "Installation directory" "$HOME/uniclaw-local"
    INSTALL_DIR="$REPLY"
    printf "\n  ${DIM}── What would you like to do? ──${NC}\n"
    printf "    1) Fresh setup     ${DIM}(first-time install or full reconfigure)${NC}\n"
    printf "    2) Add a provider  ${DIM}(append a new vehicle to existing config)${NC}\n"
    printf "    3) Add a channel   ${DIM}(append a new messaging channel to existing config)${NC}\n"
    ask "Select" "1"
    case "${REPLY:-1}" in
      2) exec "$(dirname "${BASH_SOURCE[0]}")/install-local.sh" --dir "$INSTALL_DIR" --add-provider ;;
      3) exec "$(dirname "${BASH_SOURCE[0]}")/install-local.sh" --dir "$INSTALL_DIR" --add-channel ;;
      *) exec "$(dirname "${BASH_SOURCE[0]}")/install-local.sh" --dir "$INSTALL_DIR" --fresh ;;
    esac
  fi

  # ── Setup mode ────────────────────────────────────────────────
  printf "\n  ${DIM}── What would you like to do? ──${NC}\n"
  printf "    1) Fresh setup     ${DIM}(first-time install or full reconfigure)${NC}\n"
  printf "    2) Add a provider  ${DIM}(append a new vehicle to existing config)${NC}\n"
  printf "    3) Add a channel   ${DIM}(append a new messaging channel to existing config)${NC}\n"
  ask "Select" "1"
  case "${REPLY:-1}" in
    2) _mode_add_provider; return ;;
    3) _mode_add_channel;  return ;;
  esac

  # ── Step 1: Prerequisites ─────────────────────────────────────
  step 1 "Checking prerequisites"

  has docker || die "Docker not found — install from https://docker.com"
  success "Docker $(docker --version | awk '{print $3}' | tr -d ',')"

  docker compose version >/dev/null 2>&1 || die "Docker Compose v2 not found"
  success "Docker Compose $(docker compose version --short 2>/dev/null)"

  # ── Docker credential store check ─────────────────────────────
  # BuildKit runs in a subprocess with a restricted PATH.  If credsStore
  # names a helper binary that isn't on that PATH, every image build fails.
  # The safest fix is to remove credsStore entirely: when auths is empty
  # (no private-registry logins) Docker needs no credential helper at all.
  _DOCKER_CFG="$HOME/.docker/config.json"
  if [[ -f "$_DOCKER_CFG" ]]; then
    _CREDS_STORE=$(grep -o '"credsStore"[[:space:]]*:[[:space:]]*"[^"]*"' "$_DOCKER_CFG" \
                   | grep -o '"[^"]*"$' | tr -d '"' || true)
    if [[ -n "$_CREDS_STORE" ]]; then
      _HELPER_BIN="docker-credential-${_CREDS_STORE}"
      if ! command -v "$_HELPER_BIN" >/dev/null 2>&1; then
        warn "$_HELPER_BIN not found in PATH — removing credsStore from Docker config"
        python3 - <<'PYEOF'
import json, pathlib
p = pathlib.Path.home() / ".docker" / "config.json"
cfg = json.loads(p.read_text())
cfg.pop("credsStore", None)
p.write_text(json.dumps(cfg, indent="\t"))
PYEOF
        success "Docker credential store removed (auths section is empty — no helper needed)"
      fi
    fi
  fi

  has git || die "Git not found"
  success "Git $(git --version | cut -d' ' -f3)"

  # ── Clean up any existing containers ─────────────────────────
  RUNNING=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -E 'vehicle-api|zeroclaw-uniclaw' || true)
  if [[ -n "$RUNNING" ]]; then
    warn "Found running UniClaw containers: $(echo "$RUNNING" | tr '\n' ' ')"
    ask "Stop and remove them?" "Y"
    if [[ "$REPLY" == [yY]* ]]; then
      for c in $RUNNING; do
        if docker stop "$c" >/dev/null 2>&1 && docker rm "$c" >/dev/null 2>&1; then
          success "Removed $c"
        else
          warn "Could not remove $c"
        fi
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

    # ── Vehicle provider selection ─────────────────────────────
    _select_provider

    # ── Messaging channel selection ─────────────────────────────
    _select_channels_with_oauth

    # ── AI mode ──────────────────────────────────────────────────
    printf "\n  ${DIM}── AI mode ──${NC}\n"
    printf "    ${BOLD}Cloud AI:${NC}\n"
    printf "      1) ${BOLD}Anthropic Claude${NC}  ${DIM}(Recommended — natural language, requires API key)${NC}\n"
    printf "      2) ${BOLD}OpenAI${NC}            ${DIM}(GPT-4o and other models, requires API key)${NC}\n"
    printf "      3) ${BOLD}Google Gemini${NC}      ${DIM}(Gemini 2.0 Flash and other models, requires API key)${NC}\n"
    printf "    ${BOLD}Other:${NC}\n"
    printf "      4) ${BOLD}Command Mode${NC}      ${DIM}(Free — numbered menu, no LLM, zero cost)${NC}\n"
    printf "      5) ${BOLD}Local AI (Gemma)${NC}  ${DIM}(Private — Ollama Gemma 2B, ~1.5 GB download, ~4 GB RAM)${NC}\n"
    ask "Select AI mode" "1"
    AI_MODE_CHOICE="$REPLY"

    AI_MODE="anthropic"
    AI_MODEL=""
    ANTHROPIC_KEY=""
    OPENAI_KEY=""
    GOOGLE_AI_KEY=""
    OLLAMA_MODEL="gemma2:2b"

    case "$AI_MODE_CHOICE" in
      1)
        AI_MODE="anthropic"
        ask_secret "Anthropic API key (sk-ant-...)"; ANTHROPIC_KEY="$REPLY"
        ask "Model" "claude-sonnet-4-6"; AI_MODEL="$REPLY"
        ;;
      2)
        AI_MODE="openai"
        ask_secret "OpenAI API key (sk-...)"; OPENAI_KEY="$REPLY"
        ask "Model" "gpt-4o"; AI_MODEL="$REPLY"
        ;;
      3)
        AI_MODE="google"
        ask_secret "Google AI API key"; GOOGLE_AI_KEY="$REPLY"
        ask "Model" "gemini-2.0-flash"; AI_MODEL="$REPLY"
        ;;
      4)
        AI_MODE="command"
        success "Command mode selected — no API key needed"
        ;;
      5)
        AI_MODE="gemma"
        ask "Ollama model" "gemma2:2b"; OLLAMA_MODEL="$REPLY"
        success "Local AI mode — model will download on first start"
        ;;
      *)
        warn "Invalid choice — defaulting to Anthropic"
        AI_MODE="anthropic"
        ask_secret "Anthropic API key (sk-ant-...)"; ANTHROPIC_KEY="$REPLY"
        ask "Model" "claude-sonnet-4-6"; AI_MODEL="$REPLY"
        ;;
    esac

    success "AI mode: $AI_MODE"

    # Generate OAuth2 credentials (client-credentials grant is the only
    # supported authentication method — there is no static API token)
    if has openssl; then
      OAUTH_JWT_SECRET=$(openssl rand -hex 32)
      OAUTH_ZEROCLAW_SECRET=$(openssl rand -hex 32)
      OAUTH_ALEXA_SECRET=$(openssl rand -hex 32)
      OAUTH_GOOGLE_HOME_SECRET=$(openssl rand -hex 32)
      OAUTH_COMMAND_ROUTER_SECRET=$(openssl rand -hex 32)
      OAUTH_DESKTOP_SECRET=$(openssl rand -hex 32)
    else
      OAUTH_JWT_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      OAUTH_ZEROCLAW_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      OAUTH_ALEXA_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      OAUTH_GOOGLE_HOME_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      OAUTH_COMMAND_ROUTER_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      OAUTH_DESKTOP_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    fi

    # Write the zeroclaw OAuth client secret to secrets/ so setup.sh can mint
    # a bearer token later even after the encrypt-decrypt service replaces
    # .env's plaintext copy with the *_ENCRYPTED form.
    mkdir -p secrets
    printf '%s' "$OAUTH_ZEROCLAW_SECRET" > secrets/oauth_zeroclaw_secret
    chmod 600 secrets/oauth_zeroclaw_secret

    # ── Write .env ─────────────────────────────────────────────
    {
      # Provider-specific section
      case "$PROVIDER_SLUG" in
        demo) ;;  # Demo mode — no provider credentials needed
        *)    "write_${PROVIDER_SLUG}_env" ;;
      esac

      printf '\n'
      printf '# ── Vehicle Service ────────────────────────────────────────────────\n'
      printf 'VEHICLE_SERVICE_URL=http://vehicle-service:8100\n'
      printf 'VEHICLE_SERVICE_HOST=127.0.0.1\n'
      printf 'VEHICLE_SERVICE_PORT=8100\n'
      printf '\n'
      printf '# ── OAuth2 Authorization Server ─────────────────────────────────────\n'
      printf 'OAUTH_JWT_SECRET=%s\n' "$OAUTH_JWT_SECRET"
      printf 'OAUTH_ZEROCLAW_CLIENT_ID=zeroclaw\n'
      printf 'OAUTH_ZEROCLAW_CLIENT_SECRET=%s\n' "$OAUTH_ZEROCLAW_SECRET"
      printf 'OAUTH_ALEXA_CLIENT_ID=alexa\n'
      printf 'OAUTH_ALEXA_CLIENT_SECRET=%s\n' "$OAUTH_ALEXA_SECRET"
      printf 'OAUTH_GOOGLE_HOME_CLIENT_ID=google-home\n'
      printf 'OAUTH_GOOGLE_HOME_CLIENT_SECRET=%s\n' "$OAUTH_GOOGLE_HOME_SECRET"
      printf 'OAUTH_COMMAND_ROUTER_CLIENT_ID=command-router\n'
      printf 'OAUTH_COMMAND_ROUTER_CLIENT_SECRET=%s\n' "$OAUTH_COMMAND_ROUTER_SECRET"
      printf 'OAUTH_DESKTOP_CLIENT_ID=desktop\n'
      printf 'OAUTH_DESKTOP_CLIENT_SECRET=%s\n' "$OAUTH_DESKTOP_SECRET"
      printf '\n'
      printf '# ── AI Mode ────────────────────────────────────────────────────────\n'
      printf 'AI_MODE=%s\n' "$AI_MODE"
      if [[ -n "$AI_MODEL" ]]; then
        printf 'AI_MODEL=%s\n' "$AI_MODEL"
      fi
      if [[ "$AI_MODE" == "anthropic" ]]; then
        printf 'ANTHROPIC_API_KEY=%s\n' "$ANTHROPIC_KEY"
      fi
      if [[ "$AI_MODE" == "openai" ]]; then
        printf 'OPENAI_API_KEY=%s\n' "$OPENAI_KEY"
      fi
      if [[ "$AI_MODE" == "google" ]]; then
        printf 'GOOGLE_AI_API_KEY=%s\n' "$GOOGLE_AI_KEY"
      fi
      if [[ "$AI_MODE" == "gemma" ]]; then
        printf 'OLLAMA_MODEL=%s\n' "$OLLAMA_MODEL"
      fi
      printf '\n'
      printf '# ── Channels ───────────────────────────────────────────────────────\n'

      # Write enabled channels; disable all by default, then enable selected
      printf 'ENABLE_WHATSAPP=false\n'
      printf 'ENABLE_TELEGRAM=false\n'
      printf 'ENABLE_DISCORD=false\n'
      printf 'ENABLE_SLACK=false\n'
      printf 'ENABLE_MATRIX=false\n'
      printf 'ENABLE_MATTERMOST=false\n'
      printf 'ENABLE_IRC=false\n'
      printf 'ENABLE_LARK=false\n'
      printf 'ENABLE_EMAIL=false\n'
      printf 'ENABLE_WEBHOOK=false\n'
      printf 'ENABLE_WHATSAPP_BUSINESS=false\n'
      printf '\n'

      # Write channel-specific config (each write function sets ENABLE_*=true)
      for ch in "${SELECTED_CHANNELS[@]}"; do
        slug=$(channel_slug_for "$ch")
        "write_${slug}_env"
        printf '\n'
      done

      if [[ "$CHANNEL_OAUTH_CONFIGURED" == "true" ]]; then
        printf '# ── Channel OAuth2 ──────────────────────────────────────────────────\n'
        printf 'UNICLAW_PUBLIC_URL=http://localhost:8100\n'
        if [[ -n "$SLACK_CLIENT_ID" ]]; then
          printf 'SLACK_CLIENT_ID=%s\n' "$SLACK_CLIENT_ID"
          printf 'SLACK_CLIENT_SECRET=%s\n' "$SLACK_CLIENT_SECRET"
        fi
        if [[ -n "$DISCORD_CLIENT_ID" ]]; then
          printf 'DISCORD_CLIENT_ID=%s\n' "$DISCORD_CLIENT_ID"
        fi
        if [[ -n "$META_APP_ID" ]]; then
          printf 'META_APP_ID=%s\n' "$META_APP_ID"
          printf 'META_APP_SECRET=%s\n' "$META_APP_SECRET"
        fi
        printf '\n'
      fi

      printf '# ── Demo Provider (for testing) ────────────────────────────────────\n'
      printf 'DEMO_ENABLED=%s\n' "$DEMO_ENABLED"
    } > .env
    chmod 600 .env

    success "Created .env"
    success "Generated API token"
  fi

  # ── Step 3: Encrypt credentials ───────────────────────────────
  step 3 "Securing credentials"

  mkdir -p secrets
  chmod 700 secrets

  if [[ -n "$SKIP_CONFIG" ]]; then
    info "Skipping (using existing configuration)"
  else
    info "Building encryption tool..."
    _docker_reencrypt
    success "Secrets encrypted (encryption key saved to secrets/)"
  fi

  # ── Step 4: Build containers ──────────────────────────────────
  step 4 "Building containers (first build takes ~20 min for ZeroClaw)"

  # Determine Docker Compose profile flags from AI_MODE
  COMPOSE_PROFILE_FLAGS=""
  DETECTED_AI_MODE="${AI_MODE:-}"
  if [[ -z "$DETECTED_AI_MODE" ]] && [[ -f .env ]]; then
    DETECTED_AI_MODE=$(grep -E '^AI_MODE=' .env 2>/dev/null | cut -d= -f2 || echo "anthropic")
  fi
  case "${DETECTED_AI_MODE:-anthropic}" in
    command) COMPOSE_PROFILE_FLAGS="--profile command" ;;
    gemma)   COMPOSE_PROFILE_FLAGS="--profile gemma" ;;
  esac

  # shellcheck disable=SC2086
  docker compose $COMPOSE_PROFILE_FLAGS build
  success "All containers built"

  # ── Step 5: Start services ────────────────────────────────────
  step 5 "Starting services"

  # shellcheck disable=SC2086
  docker compose $COMPOSE_PROFILE_FLAGS up -d
  success "Services started"

  # ── Step 6: Vehicle authentication ────────────────────────────
  step 6 "Authenticating with vehicle provider"

  # Determine the provider slug for API calls (handles both fresh and existing configs)
  if [[ -z "${PROVIDER_SLUG:-}" ]]; then
    # Existing config — try to detect provider from .env
    PROVIDER_SLUG=""
    PROVIDER_NAME=""
    # Tesla Fleet API uses TESLA_ prefix but is registered as tesla_fleet
    if grep -qE '^TESLA_(CLIENT_ID|ACCESS_TOKEN)=.+' .env 2>/dev/null; then
      PROVIDER_SLUG="tesla_fleet"
      PROVIDER_NAME="Tesla Fleet API"
    fi
    if [[ -z "$PROVIDER_SLUG" ]]; then
      for slug in kia hyundai_kia toyota honda nissan mazda subaru bmw mercedes audi \
                  volkswagen porsche volvo renault polestar skoda seat cupra stellantis \
                  ford onstar rivian lucid byd nio xpeng jlr; do
        PREFIX=$(echo "$slug" | tr '[:lower:]' '[:upper:]')
        if grep -qE "^${PREFIX}_(USERNAME|EMAIL|ACCESS_TOKEN|CLIENT_ID)=.+" .env 2>/dev/null; then
          PROVIDER_SLUG="$slug"
          PROVIDER_NAME="$slug"
          break
        fi
      done
    fi
    # Tesla Personal Account uses TESLA_USERNAME (not TESLA_PERSONAL_* prefix)
    if [[ -z "$PROVIDER_SLUG" ]] && grep -qE '^TESLA_USERNAME=.+' .env 2>/dev/null; then
      PROVIDER_SLUG="tesla_personal"
      PROVIDER_NAME="Tesla Personal Account"
    fi
  fi

  # Skip auth if demo-only mode
  local _skip_auth=""
  if [[ "${DEMO_ENABLED:-false}" == "true" ]] && [[ -z "${PROVIDER_SLUG:-}" || "${PROVIDER_SLUG:-}" == "demo" ]]; then
    success "Demo mode — no vehicle authentication needed"
    _skip_auth="true"
  fi

  if [[ -n "$_skip_auth" ]]; then
    :  # nothing to authenticate
  else
    API_BASE="http://localhost:8100"
    AUTH_SLUG="${PROVIDER_SLUG:-kia}"

    # Wait for the vehicle service to become healthy
    info "Waiting for vehicle service to start..."
    for _i in $(seq 1 30); do
      if curl -sf "$API_BASE/health" >/dev/null 2>&1; then
        break
      fi
      sleep 2
    done

    if ! curl -sf "$API_BASE/health" >/dev/null 2>&1; then
      warn "Vehicle service not responding — check logs with: docker compose logs vehicle-service"
    else
      success "Vehicle service is up"

      # Mint a short-lived OAuth2 bearer token (the only supported auth method)
      API_TOKEN=$(_setup_fetch_oauth_token "$API_BASE") || true
      if [[ -z "$API_TOKEN" ]]; then
        warn "Could not obtain OAuth2 token — skipping authentication step"
      fi
      AUTH_HEADER="Authorization: Bearer $API_TOKEN"

      # Tesla Fleet API uses browser-based PKCE OAuth2 — handle it separately
      if [[ "${AUTH_SLUG:-}" == "tesla_fleet" ]]; then
        OTP_DONE=""
        _tesla_fleet_pkce_auth "$API_BASE" "$API_TOKEN" || true
      else

      # Poll auth status — the background login may need a moment
      info "Checking authentication status for $PROVIDER_NAME..."
      OTP_DONE=""
      for _i in $(seq 1 15); do
        STATUS_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/providers/$AUTH_SLUG/auth/status" 2>/dev/null || echo "{}")
        IS_AUTH="False"
        printf '%s' "$STATUS_JSON" | grep -q '"authenticated":true' && IS_AUTH="True"
        IS_OTP="False"
        printf '%s' "$STATUS_JSON" | grep -q '"otp_pending":true' && IS_OTP="True"
        OTP_DEST=$(printf '%s' "$STATUS_JSON" | grep -o '"otp_destination":"[^"]*"' | cut -d'"' -f4)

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

            # Submit the OTP code (response not needed — we poll status below)
            curl -sf -X POST "$API_BASE/providers/$AUTH_SLUG/auth/otp" \
              -H "$AUTH_HEADER" \
              -H "Content-Type: application/json" \
              -d "{\"code\": \"$OTP_CODE\"}" >/dev/null 2>&1 || true

            # Wait a moment for the auth flow to complete
            sleep 3

            # Check if authentication succeeded
            STATUS_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/providers/$AUTH_SLUG/auth/status" 2>/dev/null || echo "{}")
            IS_AUTH="False"
            printf '%s' "$STATUS_JSON" | grep -q '"authenticated":true' && IS_AUTH="True"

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
            printf "     ${DIM}curl -s -X POST localhost:8100/providers/%s/auth/otp -H \"Authorization: Bearer \$ACCESS_TOKEN\" -H \"Content-Type: application/json\" -d '{\"code\": \"YOUR_CODE\"}'${NC}\n" "$AUTH_SLUG"
          fi
        else
          # Not all providers need OTP — check if already authenticated
          if [[ "$IS_AUTH" == "True" ]]; then
            success "Authenticated with $PROVIDER_NAME"
            OTP_DONE=1
          else
            warn "Could not determine auth status — the service may still be initializing"
            info "Check status manually: curl -s localhost:8100/providers/$AUTH_SLUG/auth/status -H \"Authorization: Bearer \$ACCESS_TOKEN\""
          fi
        fi
      fi
      fi   # end of non-Tesla-Fleet auth branch
    fi

    # ── Auto-discover vehicle ID ───────────────────────────────
    # Check for any provider-specific VEHICLE_ID or VIN already set
    CURRENT_VID=""
    VEHICLE_ID_VAR=""
    AUTH_SLUG_UPPER=$(echo "$AUTH_SLUG" | tr '[:lower:]' '[:upper:]')
    for suffix in VEHICLE_ID VIN; do
      VAL=$(grep -E "^${AUTH_SLUG_UPPER}_${suffix}=" .env 2>/dev/null | head -1 | cut -d= -f2-)
      if [[ -n "$VAL" ]]; then
        CURRENT_VID="$VAL"
        VEHICLE_ID_VAR="${AUTH_SLUG_UPPER}_${suffix}"
        break
      fi
    done
    # Also check the legacy KIA_VEHICLE_ID for backward compatibility
    if [[ -z "$CURRENT_VID" ]]; then
      VAL=$(grep -E '^KIA_VEHICLE_ID=' .env 2>/dev/null | head -1 | cut -d= -f2-)
      if [[ -n "$VAL" ]]; then
        CURRENT_VID="$VAL"
        VEHICLE_ID_VAR="KIA_VEHICLE_ID"
      fi
    fi

    # Determine which env var to write the vehicle ID to
    if [[ -z "$VEHICLE_ID_VAR" ]]; then
      # Pick the right var based on provider
      case "$AUTH_SLUG" in
        kia)    VEHICLE_ID_VAR="KIA_VEHICLE_ID" ;;
        ford)   VEHICLE_ID_VAR="FORD_VIN" ;;
        onstar) VEHICLE_ID_VAR="ONSTAR_VIN" ;;
        *)      VEHICLE_ID_VAR="${AUTH_SLUG_UPPER}_VEHICLE_ID" ;;
      esac
    fi

    if [[ -n "${OTP_DONE:-}" ]] && [[ -z "$CURRENT_VID" ]]; then
      info "Discovering vehicles on your account..."
      VEHICLES_JSON=$(curl -sf -H "$AUTH_HEADER" "$API_BASE/vehicles" 2>/dev/null || echo "{}")
      VEHICLE_COUNT=$(printf '%s' "$VEHICLES_JSON" | grep -o '"id":"[^"]*"' | wc -l | tr -d ' ')

      if [[ "$VEHICLE_COUNT" == "0" ]]; then
        warn "No vehicles found on account"
      elif [[ "$VEHICLE_COUNT" == "1" ]]; then
        VID=$(printf '%s' "$VEHICLES_JSON" | grep -o '"id":"[^"]*"' | head -1 | cut -d'"' -f4)
        _vyear=$(printf '%s' "$VEHICLES_JSON" | grep -o '"year":[0-9]*' | head -1 | cut -d: -f2)
        _vmodel=$(printf '%s' "$VEHICLES_JSON" | grep -o '"model":"[^"]*"' | head -1 | cut -d'"' -f4)
        _vname=$(printf '%s' "$VEHICLES_JSON" | grep -o '"name":"[^"]*"' | head -1 | cut -d'"' -f4)
        VNAME="$_vyear $_vmodel ($_vname)"
        success "Found vehicle: $VNAME (ID: $VID)"

        # Update .env with the discovered vehicle ID
        if [[ -n "$VID" ]]; then
          _upsert_env_line "$VEHICLE_ID_VAR" "$VID"
          success "Set ${VEHICLE_ID_VAR}=$VID in .env"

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
        _n=1
        while IFS= read -r _vid; do
          _vyr=$(printf '%s' "$VEHICLES_JSON" | grep -o '"year":[0-9]*' | sed -n "${_n}p" | cut -d: -f2)
          _vmd=$(printf '%s' "$VEHICLES_JSON" | grep -o '"model":"[^"]*"' | sed -n "${_n}p" | cut -d'"' -f4)
          _vnm=$(printf '%s' "$VEHICLES_JSON" | grep -o '"name":"[^"]*"' | sed -n "${_n}p" | cut -d'"' -f4)
          printf '    %d) %s %s "%s" (ID: %s)\n' "$_n" "$_vyr" "$_vmd" "$_vnm" "$_vid"
          _n=$((_n + 1))
        done < <(printf '%s' "$VEHICLES_JSON" | grep -o '"id":"[^"]*"' | cut -d'"' -f4)
        ask "Select vehicle number" "1"
        VINDEX=$((REPLY - 1))

        VID=$(printf '%s' "$VEHICLES_JSON" | grep -o '"id":"[^"]*"' | sed -n "$((VINDEX + 1))p" | cut -d'"' -f4)

        if [[ -n "$VID" ]]; then
          _upsert_env_line "$VEHICLE_ID_VAR" "$VID"
          success "Set ${VEHICLE_ID_VAR}=$VID in .env"

          info "Restarting vehicle service with vehicle ID..."
          docker compose up -d vehicle-service >/dev/null 2>&1
          sleep 3
          success "Vehicle service restarted"
        else
          warn "Could not determine vehicle ID — set ${VEHICLE_ID_VAR} manually in .env"
        fi
      fi
    elif [[ -n "$CURRENT_VID" ]]; then
      success "Vehicle ID already configured: $CURRENT_VID"
    fi
  fi

  # ── Tesla Personal Account Authentication (Optional) ──────────
  if grep -qE '^TESLA_USERNAME=' .env 2>/dev/null; then
    info "Tesla Personal Account credentials detected in .env"
    ask "Authenticate Tesla Personal Account now? (requires browser)" "y"
    if [[ "${REPLY:-y}" =~ ^[Yy]$ ]]; then
      info "Opening browser for Tesla OAuth2 authentication..."

      # Get vehicle service URL and mint an OAuth2 bearer token
      VEHICLE_URL="http://localhost:8100"
      TOKEN=$(_setup_fetch_oauth_token "$VEHICLE_URL") || true

      if [[ -z "$TOKEN" ]]; then
        warn "Could not obtain OAuth2 token — cannot authenticate"
      else
        # Trigger Tesla authentication
        AUTH_RESPONSE=$(curl -s -X POST "$VEHICLE_URL/providers/tesla_personal/auth/authenticate" \
          -H "Content-Type: application/json" \
          -H "Authorization: Bearer $TOKEN" 2>/dev/null || echo "{}")

        if echo "$AUTH_RESPONSE" | grep -q '"status":"authenticated"'; then
          success "Tesla authentication successful!"
        elif echo "$AUTH_RESPONSE" | grep -q '"detail"'; then
          ERROR=$(echo "$AUTH_RESPONSE" | grep -o '"detail":"[^"]*"' | cut -d'"' -f4)
          warn "Tesla authentication: $ERROR"
        else
          info "Tesla authentication in progress — watch the logs for completion"
        fi
      fi
    fi
  fi

  # ── Run readiness validation ──────────────────────────────────
  info "Running readiness validation"
  if ! docker compose exec vehicle-service python -m uniclaw.readiness >/dev/null 2>&1; then
    warn "Some readiness checks failed — see logs with: docker compose logs -f"
  fi

  # ── Clear ZeroClaw session files ──────────────────────────────
  # Stale sessions cause the LLM to replay a cached vehicle list that was
  # captured before all providers finished authenticating (e.g. Tesla Fleet
  # API token refresh takes a few seconds after startup). Clear first, then
  # restart so ZeroClaw loads the empty sessions from disk on startup.
  if docker compose ps 2>/dev/null | grep -qE "zeroclaw.+(Up|running)"; then
    docker compose exec -T zeroclaw \
      sh -c 'find /home/zeroclaw/.zeroclaw/workspace/sessions -name "*.jsonl" \
             -exec truncate -s 0 {} \; 2>/dev/null' 2>/dev/null || true
    docker compose restart zeroclaw >/dev/null 2>&1
    success "ZeroClaw sessions cleared and restarted — fresh start for all users"
  fi

  # ── Done ──────────────────────────────────────────────────────
  printf "\n"
  printf "  ${GREEN}${BOLD}UniClaw is running!${NC}\n"
  printf "\n"
  printf "  ${DIM}Next steps:${NC}\n"
  printf "  1. Watch the logs:\n"
  printf "     ${DIM}docker compose logs -f zeroclaw${NC}\n"

  # Check if WhatsApp was selected (either flavor)
  HAS_WA=""
  if grep -qE '^ENABLE_WHATSAPP=true' .env 2>/dev/null; then
    HAS_WA=1
  fi
  if [[ -n "$HAS_WA" ]]; then
    printf "  2. Pair WhatsApp: look for the pair code in the logs, then\n"
    printf "     WhatsApp > Linked Devices > Link with phone number\n"
  fi

  if [[ -z "${OTP_DONE:-}" ]]; then
    printf "  3. Complete OTP authentication if not done above\n"
  fi

  # Check for vehicle ID
  FINAL_VID=""
  if [[ -n "${VEHICLE_ID_VAR:-}" ]]; then
    FINAL_VID=$(grep -E "^${VEHICLE_ID_VAR}=" .env 2>/dev/null | head -1 | cut -d= -f2-)
  fi
  # Also check legacy KIA_VEHICLE_ID
  if [[ -z "$FINAL_VID" ]]; then
    FINAL_VID=$(grep -E '^KIA_VEHICLE_ID=' .env 2>/dev/null | head -1 | cut -d= -f2-)
  fi
  if [[ -z "$FINAL_VID" ]]; then
    printf "  4. Set your vehicle ID:\n"
    printf "     ${DIM}curl -s localhost:8100/vehicles -H \"Authorization: Bearer \$ACCESS_TOKEN\"${NC}\n"
    printf "     Then add the vehicle ID to .env and run: docker compose up -d vehicle-service\n"
  fi
  printf "\n"
  printf "  ${DIM}API docs: http://localhost:8100/docs${NC}\n"
  printf "\n"
}

# Non-interactive local entrypoint for app integrations.
# Example: ./setup.sh --local --dir ~/uniclaw-local --skip-config
if [[ "${1:-}" == "--local" ]]; then
  shift
  exec "$(dirname "${BASH_SOURCE[0]}")/install-local.sh" "$@"
fi

main "$@"
