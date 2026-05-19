# Release Notes — v0.1.0

## What's New

### Desktop App & Setup Scripts

The UniClaw desktop app (Tauri v2 + React 19) ships with a self-contained first-launch
experience. On first open the app prompts you to select your project directory, then
guides you through a step-by-step SetupWizard to configure your deploy mode, vehicle
providers, and messaging channels.

Both deploy modes are fully tested and working:

- **Docker mode** — `docker compose up` builds and starts all services from the local
  repo. Requires Docker Desktop. Credential storage uses inline auth in
  `~/.docker/config.json`.
- **Local mode** — `install-local.sh` installs a Python venv and generates
  `bin/start | stop | status | logs` helpers.

`setup.sh` handles provider credentials, OAuth secrets, and (for Tesla Fleet API)
automated PKCE key generation and app registration.

### LLM Integration

Three LLM backends are tested and working with ZeroClaw:

| Backend | Status |
|---|---|
| Anthropic Claude | ✅ Tested |
| OpenAI GPT | ✅ Tested |
| Local model (Gemma via Ollama) | ✅ Tested |

### Vehicle Providers

| Provider | Status | Notes |
|---|---|---|
| Kia Connect | ✅ Tested | Full lock / unlock / status / climate / charge |
| Tesla Fleet API | ✅ Tested | Powerwall control tested; PKCE OAuth2 registration automated via `register_app.py` |

All other OEM providers (BMW, Audi, Hyundai, Rivian, Volvo, etc.) have boilerplate
adapters implemented and registered — they follow the same `VehicleProvider` interface
but have not been tested end-to-end in this release.

### Messaging Channels

| Channel | Status |
|---|---|
| Telegram | ✅ Tested |

All other channel configs (WhatsApp Business, WhatsApp personal, Slack, Discord, Email,
IRC, Matrix, Mattermost, Lark, Webhook) have configuration templates in `zeroclaw/`
and are wired into ZeroClaw — they have not been tested in this release.

### Alexa Integration

The Alexa Smart Home skill extension (`extensions/alexa/`) was tested and functional
in an earlier development build. It has not been fully re-validated against the v0.1.0
stack; treat it as beta. Google Home is similarly at a boilerplate/untested stage.

---

## Known Issues / Limitations

- **macOS ad-hoc builds**: Local DMG builds use ad-hoc signing (`-`). macOS Gatekeeper
  will block the first launch — right-click → Open to bypass. Notarized binaries are
  produced by the CI release workflow for official releases.
- **Docker credential helper**: If `docker compose build` fails with
  `docker-credential-osxkeychain: executable file not found in $PATH`, remove
  `"credsStore": "osxkeychain"` from `~/.docker/config.json` and re-run
  `docker login ghcr.io`.
- **Alexa / Google Home**: Not validated against v0.1.0. Use at your own risk.
- **Untested OEM providers**: All providers outside Kia and Tesla Fleet are unverified.
  Community testing and PRs welcome.

---

## Testing Summary

| Area | Test tier | Count |
|---|---|---|
| Python backend (unit + functional) | pytest (Docker) | 4 300+ |
| Desktop frontend | Vitest | 325 |
| Desktop E2E | Playwright | 30 |
| Rust backend | cargo test | all targets |
