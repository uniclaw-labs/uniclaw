#!/bin/sh
# ShellCheck: envsubst requires single-quoted variable lists to prevent
# premature shell expansion — the literal $VAR names are intentional.
# shellcheck disable=SC2016
set -e

# ── Fetch OAuth2 access token (if client credentials are configured) ─
# Prefer OAuth2 client credentials over the legacy static VEHICLE_API_TOKEN
if [ -n "${OAUTH_ZEROCLAW_CLIENT_ID:-}" ] && [ -n "${OAUTH_ZEROCLAW_CLIENT_SECRET:-}" ]; then
  _token_resp=$(wget -qO- \
    --post-data "grant_type=client_credentials&client_id=${OAUTH_ZEROCLAW_CLIENT_ID}&client_secret=${OAUTH_ZEROCLAW_CLIENT_SECRET}&scope=vehicles%3Aread%20vehicles%3Awrite%20providers%3Aread%20providers%3Awrite" \
    --header "Content-Type: application/x-www-form-urlencoded" \
    "${VEHICLE_SERVICE_URL:-http://vehicle-service:8100}/oauth/token" 2>/dev/null) || true
  _oauth_token=$(printf '%s' "$_token_resp" | jq -r '.access_token // empty' 2>/dev/null)
  if [ -n "$_oauth_token" ]; then
    export VEHICLE_API_TOKEN="$_oauth_token"
    echo "ZeroClaw: OAuth2 token obtained"
  else
    echo "ZeroClaw: OAuth2 token fetch failed, falling back to static VEHICLE_API_TOKEN"
  fi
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
# Base config (substitute VEHICLE_API_TOKEN for http_request default_headers)
envsubst '$VEHICLE_API_TOKEN' < /templates/config.base.toml > /home/zeroclaw/.zeroclaw/config.toml

# Patch provider/model/temperature based on AI mode
# Both command and gemma route through command-router (custom: provider).
# - command: deterministic keyword matching, no LLM
# - gemma: command-router strips tool schemas and proxies to Ollama
case "$AI_MODE" in
  command)
    sed -i 's|^default_provider = .*|default_provider = "custom:http://command-router:8200/v1"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_model = .*/default_model = "command-router"/' /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_temperature = .*/default_temperature = 0.0/' /home/zeroclaw/.zeroclaw/config.toml
    sed -i '/^default_temperature/a api_key = "not-needed"' /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="not-needed"
    echo "ZeroClaw: LLM endpoint = command-router (deterministic)"
    ;;
  gemma)
    OLLAMA_MODEL="${OLLAMA_MODEL:-gemma2:2b}"
    sed -i 's|^default_provider = .*|default_provider = "custom:http://command-router:8200/v1"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${OLLAMA_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    sed -i 's/^default_temperature = .*/default_temperature = 0.1/' /home/zeroclaw/.zeroclaw/config.toml
    sed -i '/^default_temperature/a api_key = "not-needed"' /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="not-needed"
    echo "ZeroClaw: LLM endpoint = command-router → ollama (tool-schema proxy)"
    ;;
  openai)
    AI_MODEL="${AI_MODEL:-gpt-4o}"
    sed -i 's|^default_provider = .*|default_provider = "custom:https://api.openai.com/v1"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    sed -i '/^default_temperature/a api_key = "'"${OPENAI_API_KEY}"'"' /home/zeroclaw/.zeroclaw/config.toml
    export ZEROCLAW_API_KEY="${OPENAI_API_KEY}"
    echo "ZeroClaw: LLM endpoint = OpenAI (${AI_MODEL})"
    ;;
  google)
    AI_MODEL="${AI_MODEL:-gemini-2.0-flash}"
    sed -i 's|^default_provider = .*|default_provider = "custom:https://generativelanguage.googleapis.com/v1beta/openai"|' /home/zeroclaw/.zeroclaw/config.toml
    sed -i "s/^default_model = .*/default_model = \"${AI_MODEL}\"/" /home/zeroclaw/.zeroclaw/config.toml
    sed -i '/^default_temperature/a api_key = "'"${GOOGLE_AI_API_KEY}"'"' /home/zeroclaw/.zeroclaw/config.toml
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
envsubst '$VEHICLE_API_TOKEN $VEHICLE_SERVICE_URL' < "$ZC_SOUL_TMPL" > /home/zeroclaw/.zeroclaw/workspace/SOUL.md

envsubst '$VEHICLE_SERVICE_URL' < /templates/AGENTS.md > /home/zeroclaw/.zeroclaw/workspace/AGENTS.md

exec zeroclaw "$@"
