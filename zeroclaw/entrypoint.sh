#!/bin/sh
# ShellCheck: envsubst requires single-quoted variable lists to prevent
# premature shell expansion — the literal $VAR names are intentional.
# shellcheck disable=SC2016
set -e

# Safe injection of an `api_key = "..."` line into config.toml.  Replaces
# `sed -i '/^default_temperature/a api_key = "..."'` which corrupts the TOML
# (or injects extra directives) when the key contains ", \, &, /, or newlines.
_inject_api_key() {
  python3 - "$1" "$2" <<'PY'
import json
import pathlib
import sys

key, path = sys.argv[1], pathlib.Path(sys.argv[2])
lines = path.read_text().splitlines()
quoted = json.dumps(key)  # JSON string is a valid TOML basic string
out = []
for line in lines:
    out.append(line)
    if line.startswith("default_temperature"):
        out.append(f"api_key = {quoted}")
path.write_text("\n".join(out) + "\n")
PY
}

# ── Fetch OAuth2 access token ────────────────────────────────────────
# OAuth2 client credentials are the ONLY supported authentication method.
# The bearer token obtained here is exported as VEHICLE_BEARER_TOKEN and
# substituted into the rendered SOUL.md / config.toml via envsubst.
if [ -n "${OAUTH_ZEROCLAW_CLIENT_ID:-}" ] && [ -n "${OAUTH_ZEROCLAW_CLIENT_SECRET:-}" ]; then
  # Pass client_secret via a tmpfs file rather than the curl command line so
  # it does not appear in /proc/<pid>/cmdline visible to other processes in
  # the same PID namespace.  client_id is a non-sensitive identifier.
  _secret_file=$(mktemp)
  # shellcheck disable=SC2064  # intentional early expansion of $_secret_file
  trap "rm -f '$_secret_file'" EXIT INT TERM
  chmod 600 "$_secret_file"
  printf '%s' "${OAUTH_ZEROCLAW_CLIENT_SECRET}" > "$_secret_file"

  _token_resp=$(curl -sf -X POST \
    --data-urlencode "grant_type=client_credentials" \
    --data-urlencode "client_id=${OAUTH_ZEROCLAW_CLIENT_ID}" \
    --data-urlencode "client_secret@${_secret_file}" \
    --data-urlencode "scope=vehicles:read vehicles:write providers:read providers:write" \
    "${VEHICLE_SERVICE_URL:-http://vehicle-service:8100}/oauth/token" 2>/dev/null) || true

  rm -f "$_secret_file"
  trap - EXIT INT TERM

  _oauth_token=$(printf '%s' "$_token_resp" | jq -r '.access_token // empty' 2>/dev/null)
  if [ -n "$_oauth_token" ]; then
    export VEHICLE_BEARER_TOKEN="$_oauth_token"
    echo "ZeroClaw: OAuth2 token obtained"
  else
    echo "ZeroClaw: ERROR — OAuth2 token fetch failed; no valid credentials" >&2
    echo "ZeroClaw: vehicle commands will be rejected with 401 until OAuth2 succeeds" >&2
  fi
else
  echo "ZeroClaw: ERROR — OAUTH_ZEROCLAW_CLIENT_ID/SECRET not set; cannot authenticate" >&2
fi

# ── Load channel OAuth2 tokens if available ──────────────────────────
# Written by vehicle-service when a channel is connected via the OAuth2 flow
if [ -f "/app/channel-data/channel_tokens.env" ]; then
  # shellcheck disable=SC1091
  . /app/channel-data/channel_tokens.env
  echo "ZeroClaw: Channel OAuth2 tokens loaded"
fi

# ── Configure LLM provider based on AI_MODE ──────────────────────────
AI_MODE="${AI_MODE:-anthropic}"
echo "ZeroClaw: AI mode = ${AI_MODE}"

case "$AI_MODE" in
  command) ZC_SOUL_TMPL="/templates/SOUL.command.md" ;;
  gemma)   ZC_SOUL_TMPL="/templates/SOUL.gemma.md" ;;
  *)       ZC_SOUL_TMPL="/templates/SOUL.md" ;;
esac

# ── Build config.toml from base + enabled channel fragments ─────────
# Base config (substitute VEHICLE_BEARER_TOKEN for http_request default_headers)
envsubst '$VEHICLE_BEARER_TOKEN' < /templates/config.base.toml > /home/zeroclaw/.zeroclaw/config.toml

# Patch provider/model/temperature based on AI mode
# Both command and gemma route through command-router (custom: provider).
# - command: deterministic keyword matching, no LLM
# - gemma: command-router strips tool schemas and proxies to Ollama
_CMD_ROUTER_URL="${COMMAND_ROUTER_URL:-http://command-router:8200}"
case "$AI_MODE" in
  command)
    sed -i "s|^default_provider = .*|default_provider = \"custom:${_CMD_ROUTER_URL}/v1\"|" /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_model = .*/default_model = "command-router"/' /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_temperature = .*/default_temperature = 0.0/' /home/zeroclaw/.zeroclaw/config.toml
    _inject_api_key "not-needed" /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="not-needed"
    echo "ZeroClaw: LLM endpoint = command-router (deterministic)"
    ;;
  gemma)
    OLLAMA_MODEL="${OLLAMA_MODEL:-gemma2:2b}"
    sed -i "s|^default_provider = .*|default_provider = \"custom:${_CMD_ROUTER_URL}/v1\"|" /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${OLLAMA_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_temperature = .*/default_temperature = 0.1/' /home/zeroclaw/.zeroclaw/config.toml
    _inject_api_key "not-needed" /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="not-needed"
    echo "ZeroClaw: LLM endpoint = command-router → ollama (tool-schema proxy)"
    ;;
  openai)
    AI_MODEL="${AI_MODEL:-gpt-4o}"
    sed -i 's|^default_provider = .*|default_provider = "custom:https://api.openai.com/v1"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    _inject_api_key "${OPENAI_API_KEY}" /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="${OPENAI_API_KEY}"
    echo "ZeroClaw: LLM endpoint = OpenAI (${AI_MODEL})"
    ;;
  google)
    AI_MODEL="${AI_MODEL:-gemini-2.0-flash}"
    sed -i 's|^default_provider = .*|default_provider = "custom:https://generativelanguage.googleapis.com/v1beta/openai"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    _inject_api_key "${GOOGLE_AI_API_KEY}" /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="${GOOGLE_AI_API_KEY}"
    echo "ZeroClaw: LLM endpoint = Google Gemini (${AI_MODEL})"
    ;;
  *)
    # Default: Anthropic (native provider, reads ANTHROPIC_API_KEY env var)
    if [ -n "${AI_MODEL:-}" ]; then
      sed -i "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    fi
    echo "ZeroClaw: LLM endpoint = Anthropic (${AI_MODEL:-claude-sonnet-4-6})"
    ;;
esac

# CLI channel (toggle in base config)
if [ "${ENABLE_CLI:-false}" = "true" ]; then
  sed -i 's/^cli = false$/cli = true/' /home/zeroclaw/.zeroclaw/config.toml
fi

# Conditionally append channel configs
if [ "${ENABLE_WHATSAPP:-false}" = "true" ]; then
  envsubst '$WHATSAPP_PHONE $WHATSAPP_ALLOWED' \
    < /templates/config.whatsapp.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_TELEGRAM:-false}" = "true" ]; then
  envsubst '$TELEGRAM_BOT_TOKEN $TELEGRAM_ALLOWED_USER' \
    < /templates/config.telegram.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_DISCORD:-false}" = "true" ]; then
  envsubst '$DISCORD_BOT_TOKEN $DISCORD_ALLOWED_USERS' \
    < /templates/config.discord.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_SLACK:-false}" = "true" ]; then
  envsubst '$SLACK_BOT_TOKEN $SLACK_APP_TOKEN $SLACK_ALLOWED_USERS' \
    < /templates/config.slack.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_MATTERMOST:-false}" = "true" ]; then
  envsubst '$MATTERMOST_URL $MATTERMOST_TOKEN $MATTERMOST_ALLOWED_USERS' \
    < /templates/config.mattermost.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_MATRIX:-false}" = "true" ]; then
  envsubst '$MATRIX_HOMESERVER $MATRIX_ACCESS_TOKEN $MATRIX_ALLOWED_USERS' \
    < /templates/config.matrix.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_IRC:-false}" = "true" ]; then
  envsubst '$IRC_SERVER $IRC_PORT $IRC_NICK $IRC_CHANNELS $IRC_ALLOWED_USERS' \
    < /templates/config.irc.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_WEBHOOK:-false}" = "true" ]; then
  envsubst '$WEBHOOK_SECRET $WEBHOOK_PORT $WEBHOOK_ALLOWED_IPS' \
    < /templates/config.webhook.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_EMAIL:-false}" = "true" ]; then
  envsubst '$EMAIL_IMAP_HOST $EMAIL_SMTP_HOST $EMAIL_USERNAME $EMAIL_PASSWORD $EMAIL_ALLOWED_SENDERS' \
    < /templates/config.email.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_WHATSAPP_BUSINESS:-false}" = "true" ]; then
  envsubst '$WHATSAPP_BUSINESS_TOKEN $WHATSAPP_BUSINESS_PHONE_ID $WHATSAPP_VERIFY_TOKEN $WHATSAPP_BUSINESS_ALLOWED_NUMBERS' \
    < /templates/config.whatsapp_business.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_LARK:-false}" = "true" ]; then
  envsubst '$LARK_APP_ID $LARK_APP_SECRET $LARK_ALLOWED_USERS' \
    < /templates/config.lark.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

# ── Render agent personality and tool reference ──────────────────────
envsubst '$VEHICLE_BEARER_TOKEN $VEHICLE_SERVICE_URL' < "$ZC_SOUL_TMPL" > /home/zeroclaw/.zeroclaw/workspace/SOUL.md

envsubst '$VEHICLE_SERVICE_URL' < /templates/AGENTS.md > /home/zeroclaw/.zeroclaw/workspace/AGENTS.md

# ── Background OAuth2 token refresh ──────────────────────────────────
# Runs every 5 minutes. Handles both natural JWT expiry (1h TTL) and
# vehicle-service restarts which immediately invalidate all existing tokens.
# Updates SOUL.md (LLM instructions) and config.toml (http_request default
# headers) in-place so ZeroClaw never needs a restart to recover from a 401.
if [ -n "${OAUTH_ZEROCLAW_CLIENT_ID:-}" ] && [ -n "${OAUTH_ZEROCLAW_CLIENT_SECRET:-}" ]; then
  _bg_refresh_token() {
    _zc_id="${OAUTH_ZEROCLAW_CLIENT_ID}"
    _zc_secret="${OAUTH_ZEROCLAW_CLIENT_SECRET}"
    _svc_url="${VEHICLE_SERVICE_URL:-http://vehicle-service:8100}"
    _soul_path="/home/zeroclaw/.zeroclaw/workspace/SOUL.md"
    _cfg_path="/home/zeroclaw/.zeroclaw/config.toml"
    while true; do
      sleep 300
      _sf=$(mktemp)
      chmod 600 "$_sf"
      printf '%s' "${_zc_secret}" > "$_sf"
      _resp=$(curl -sf -X POST \
        --data-urlencode "grant_type=client_credentials" \
        --data-urlencode "client_id=${_zc_id}" \
        --data-urlencode "client_secret@${_sf}" \
        --data-urlencode "scope=vehicles:read vehicles:write providers:read providers:write" \
        "${_svc_url}/oauth/token" 2>/dev/null) || true
      rm -f "$_sf"
      _new=$(printf '%s' "$_resp" | jq -r '.access_token // empty' 2>/dev/null)
      if [ -n "$_new" ]; then
        NEW_TOKEN="$_new" \
        SOUL_PATH="$_soul_path" \
        CFG_PATH="$_cfg_path" \
        python3 -c "
import os, re
new = os.environ['NEW_TOKEN']
for path in [os.environ['SOUL_PATH'], os.environ['CFG_PATH']]:
    try:
        text = open(path).read()
        m = re.search(r'Bearer ([A-Za-z0-9._-]+)', text)
        if m and m.group(1) != new:
            open(path, 'w').write(text.replace(m.group(1), new))
            print('ZeroClaw: OAuth2 token refreshed (' + path.split('/')[-1] + ')', flush=True)
    except OSError:
        pass
"
      fi
    done
  }
  _bg_refresh_token &
fi

exec zeroclaw "$@"
