#!/bin/sh
set -e

# ── Build config.toml from base + enabled channel fragments ─────────
# Base config (no channel-specific variables to substitute)
envsubst '' < /templates/config.base.toml > /home/zeroclaw/.zeroclaw/config.toml

# Conditionally append channel configs
if [ "${ENABLE_WHATSAPP:-false}" = "true" ]; then
  envsubst '$WHATSAPP_PHONE $WHATSAPP_ALLOWED' \
    < /templates/config.whatsapp.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

if [ "${ENABLE_TELEGRAM:-false}" = "true" ]; then
  envsubst '$TELEGRAM_BOT_TOKEN $TELEGRAM_ALLOWED_USER' \
    < /templates/config.telegram.toml >> /home/zeroclaw/.zeroclaw/config.toml
fi

# ── Render agent personality and tool reference ──────────────────────
envsubst '$VEHICLE_API_TOKEN' \
  < /templates/SOUL.md > /home/zeroclaw/.zeroclaw/workspace/SOUL.md

cp /templates/AGENTS.md /home/zeroclaw/.zeroclaw/workspace/AGENTS.md

exec zeroclaw "$@"
