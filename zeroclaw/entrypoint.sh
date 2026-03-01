#!/bin/sh
set -e

# ── Build config.toml from base + enabled channel fragments ─────────
# Base config (substitute VEHICLE_API_TOKEN for http_request default_headers)
envsubst '$VEHICLE_API_TOKEN' < /templates/config.base.toml > /home/zeroclaw/.zeroclaw/config.toml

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
# SOUL.md no longer contains secrets — copy as-is (no envsubst needed)
cp /templates/SOUL.md /home/zeroclaw/.zeroclaw/workspace/SOUL.md

cp /templates/AGENTS.md /home/zeroclaw/.zeroclaw/workspace/AGENTS.md

exec zeroclaw "$@"
