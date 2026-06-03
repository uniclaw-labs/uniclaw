# UniClaw Extensions

Extensions are standalone services that integrate with the UniClaw Vehicle API
to provide additional interfaces beyond ZeroClaw's native messaging channels.

## Architecture

Unlike ZeroClaw channels (WhatsApp, Telegram, Discord, etc.) which are native Rust integrations
configured via TOML, extensions are separate services — typically Python — that call
the Vehicle API over HTTP.

```
[Extension Service] --HTTP--> [Vehicle API :8100] ---> [Vehicle Provider]
```

Each extension:
- Runs as its own Docker service via Docker Compose profiles
- Authenticates via OAuth2 client credentials (its own `OAUTH_<NAME>_CLIENT_ID` / `OAUTH_<NAME>_CLIENT_SECRET`)
- Auto-discovers all vehicles from `/vehicles` regardless of provider
- Has its own dependencies and configuration
- Can be started independently: `docker compose --profile <name> up -d`

## Available Extensions

| Extension | Status | Port | Description |
|-----------|--------|------|-------------|
| `alexa/` | Implemented | 8443 | Amazon Alexa skill (voice commands) |
| `google_home/` | Implemented | 8444 | Google Home Smart Home action (voice commands) |

## Quick Start

Each extension has an interactive setup script that handles configuration, building, and deployment:

```bash
# Alexa — guided setup
./extensions/alexa/setup.sh

# Google Home — guided setup
./extensions/google_home/setup.sh
```

Or start manually if already configured:

```bash
# Start with Alexa
docker compose --profile alexa up -d

# Start with Google Home
docker compose --profile google-home up -d

# Start with both
docker compose --profile alexa --profile google-home up -d
```

## Creating a New Extension

1. Create a subdirectory: `extensions/myext/`
2. Add a Dockerfile and source code (typically a FastAPI app)
3. Add a service block in `docker-compose.yml` under a Docker Compose profile
4. The extension calls the Vehicle API at `http://vehicle-service:8100`
5. Include `OAUTH_<NAME>_CLIENT_ID` / `OAUTH_<NAME>_CLIENT_SECRET` and `VEHICLE_SERVICE_URL` in the service's environment; the extension exchanges them for a scoped JWT at `POST /oauth/token`

Example `docker-compose.yml` service block:

```yaml
myext:
  build: extensions/myext
  container_name: uniclaw-myext
  env_file: .env
  environment:
    - OAUTH_MYEXT_CLIENT_ID=${OAUTH_MYEXT_CLIENT_ID}
    - OAUTH_MYEXT_CLIENT_SECRET=${OAUTH_MYEXT_CLIENT_SECRET}
    - VEHICLE_SERVICE_URL=http://vehicle-service:8100
  depends_on:
    vehicle-service:
      condition: service_started
  profiles:
    - myext
  restart: unless-stopped
```

See `alexa/` and `google_home/` for complete implementations.
