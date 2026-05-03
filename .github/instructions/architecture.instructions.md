---
description: >
  Use before writing or reviewing any code that touches orchestrators (install-local.sh,
  setup.sh, CI scripts, generated bin/ helpers) or any cross-cutting concern
  (readiness, validation, health, post-setup gates). Enforces the principle that
  orchestrators are clean and business logic lives in the service layer.
applyTo: "**"
---

# Architecture Discipline

## Orchestrators Are Dumb Pipes

`install-local.sh`, `setup.sh`, CI scripts, and generated `bin/` helpers are
**orchestrators**. Their job is: start things, call one validator, check the exit code.

They must NOT contain:
- Per-channel API logic (Telegram `getMe`, Discord auth check, etc.)
- Provider-specific curl patterns
- Python heredocs performing domain work
- Logic that grows with every new provider or channel

The correct shape for any post-setup or runtime health check in an orchestrator:
```bash
# local
python scripts/check_readiness.py "$SERVICE_URL"

# docker
docker compose exec vehicle-service python -m uniclaw.check_readiness
```
One delegation. The orchestrator knows nothing about what the checks contain.

## Validation Lives in the Service Layer

Business-level readiness (provider authenticated? vehicles discovered? channel
reachable?) belongs in `src/uniclaw/validators/`. It is:
- Exposed as `GET /readiness` on the FastAPI vehicle service
- Callable directly as `python -m uniclaw.check_readiness` (no service needed)
- Auto-discovered — adding a new channel file is sufficient, no registry edit required
- Used identically at setup time and at runtime (`bin/status --deep`)

## Auto-Discovery Contract

A file placed at `src/uniclaw/validators/channels/<slug>.py` that exports a
`ReadinessCheck` subclass is automatically included. The check declares:
- `name` — human-readable identifier
- `is_applicable(env)` — returns True only when the relevant env vars are present
- `check(env) -> CheckResult` — performs the actual validation

This means: adding WhatsApp Business validation = adding one file. Nothing else changes.

## Deploy Mode Split

| Layer | Local mode | Docker mode |
|---|---|---|
| Service | Python process in venv | Container |
| Validation call | `python scripts/check_readiness.py http://127.0.0.1:8100` | `docker compose exec vehicle-service python -m uniclaw.check_readiness` |
| Script execution | Direct call | Always inside a container — never run Python scripts on the host |

## Questions to Ask Before Writing Any Code

**These are mandatory. No code is written until all six are answered.**

1. Does this logic belong in the orchestrator, or in the service layer?
2. What happens when a second instance of this pattern arrives?
3. Can auto-discovery make a central registry unnecessary?
4. Is this needed at setup time only, or also at runtime?
5. Do both deploy modes (local + Docker) share one implementation?
6. What is the minimal interface the orchestrator needs to call?

If you cannot answer all six — **stop. Ask before writing.**

This applies to every task, not just orchestrator changes. A feature request,
a bug fix, a new provider, a new channel — all must pass this gate first.

## The Test

Read the shell installer in isolation. If a senior engineer would be surprised
to find per-channel API logic in it — the logic is in the wrong place. Fix it.

## The Commitment

> "The implementation follows elite engineering discipline with architectural
> questions asked and answered before implementation."

This is the standard every change in this repository must meet. If a PR skips
the architectural questions, it is not done — regardless of whether tests pass.
