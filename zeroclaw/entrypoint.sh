#!/bin/sh
set -e

# Render config templates — only substitute the specific variables we need
# (prevents accidental expansion of $-signs in markdown/curl examples)
envsubst '$WHATSAPP_PHONE $WHATSAPP_ALLOWED' \
  < /templates/config.toml > /root/.zeroclaw/config.toml

envsubst '$KIA_API_TOKEN' \
  < /templates/SOUL.md > /root/.zeroclaw/workspace/SOUL.md

# Copy non-templated files as-is (AGENTS.md uses $ENV_VARS for shell expansion)
cp /templates/AGENTS.md /root/.zeroclaw/workspace/AGENTS.md

exec zeroclaw "$@"
