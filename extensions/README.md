# UniClaw Extensions

Extensions are standalone services that integrate with the UniClaw Vehicle API
to provide additional interfaces beyond ZeroClaw's native messaging channels.

## Architecture

Unlike ZeroClaw channels (WhatsApp, Telegram) which are native Rust integrations
configured via TOML, extensions are separate services — typically Python — that call
the Vehicle API over HTTP.

```
[Extension Service] --HTTP--> [Vehicle API :8100] ---> [Vehicle Provider]
```

Each extension:
- Runs as its own Docker service
- Authenticates via Bearer token (same `VEHICLE_API_TOKEN`)
- Can be added to `docker-compose.yml` independently
- Has its own dependencies and configuration

## Available Extensions

| Extension | Status | Description |
|-----------|--------|-------------|
| `alexa/` | Planned | Amazon Alexa Skills Kit integration |
| `google_home/` | Planned | Google Home Actions integration |

## Creating a New Extension

1. Create a subdirectory: `extensions/myext/`
2. Add a Dockerfile and any source code
3. Add a service block in `docker-compose.yml` under a profile
4. The extension calls the Vehicle API at `http://vehicle-service:8100`
5. Include `VEHICLE_API_TOKEN` in the service's environment

See `alexa/README.md` or `google_home/README.md` for platform-specific guidance.
