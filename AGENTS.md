# UniClaw — Agent Instructions

## Project Overview

UniClaw is a self-hosted vehicle control platform: a Python/FastAPI backend (the "vehicle
service") that abstracts 30+ OEM APIs behind a unified REST interface, a Tauri/React desktop
app, a ZeroClaw AI agent for natural-language control over messaging channels (Telegram,
WhatsApp, Slack, Discord, etc.), and an optional voice assistant layer (Alexa, Google Home).

## Repository Layout

```
src/uniclaw/      Core FastAPI service (routes, auth, registry, crypto, models)
src/providers/      Vehicle provider implementations (one subfolder per OEM)
extensions/         Alexa + Google Home extensions (separate FastAPI apps)
desktop/            Tauri v2 + React 19 desktop app
  src/              TypeScript/React frontend
  src-tauri/        Rust Tauri backend (commands, OAuth, Fernet decryption)
zeroclaw/           ZeroClaw config templates and agent personality files
tests/              pytest suite (4,300+ tests)
  core/             API, auth, config, models, registry
  providers/        Per-provider tests (29 files) + cross-provider contract tests
  extensions/       Alexa + Google Home tests
scripts/            Helper scripts (telegram_fallback.py, channel_suppression_monitor.py)
docs/               Development guide, security release gates
.github/workflows/  CI (ci.yml) and release (release.yml) pipelines
```

## Key Architecture Decisions

**Provider pattern**: Every OEM is a `VehicleProvider(ABC)` in `src/uniclaw/provider.py`.
All providers implement: `provider_type`, `authenticated`, `otp_pending`, `login_error`,
`authenticate()`, `do_login()`, `list_vehicles()`, `get_status()`, `lock()`, `unlock()`,
`start_climate()`, `stop_climate()`, `start_charge()`, `stop_charge()`.

**Tesla Fleet API**: Tesla is unique — it uses a two-provider pattern:
- `tesla_fleet` — official Fleet API via `FleetAPIAuthenticator` (PKCE OAuth2, requires
  developer.tesla.com app registration). Provider ID registered only when
  `TESLA_CLIENT_ID` + `TESLA_CLIENT_SECRET` are present.
- `tesla_personal` — TeslaPy reverse-engineered path. Registered when `TESLA_USERNAME`
  + `TESLA_PASSWORD` are present. Both can coexist.
  Fleet API routes live in `src/uniclaw/routes/providers.py` under the
  `/providers/tesla_fleet/auth/*` namespace. The one-time app registration script is
  `register_app.py` at the repo root. Full setup: `src/providers/tesla/README.md`.

**Crypto**: Fernet symmetric encryption via `src/uniclaw/crypto.py`. Credentials stored
in `.env` can be pre-encrypted with `python -m uniclaw.encrypt`. The `FERNET_KEY` env var
unlocks them at startup. Desktop (Rust) also uses Fernet for the tauri-plugin-store.

**OAuth**: `src/uniclaw/oauth.py` is a full OAuth2 authorization server (client credentials
grant). Desktop authenticates by calling `acquire_oauth_token` Tauri command → `POST /oauth/token`.
After the initial setup, credentials are stored in the Tauri store and retrieved via
`refreshFromStoredCredentials()` in `authStore.ts` — **never** call `authenticate()` directly
from App.tsx or Dashboard; always go through `refreshFromStoredCredentials()`.

**Deploy modes**: Two supported modes set via `UNICLAW_DEPLOY_MODE`:
- `docker` — services run in containers via `docker-compose.yml`
- `local` — bare-metal via `install-local.sh`; generates `bin/start|stop|status|logs`

## Build and Test Commands

### Python backend
```bash
# Run full test suite (CI-parity, recommended)
docker compose run --rm test

# Run locally (requires venv activated)
pytest -v

# Lint + format check
ruff check src/ tests/
ruff format --check src/ tests/

# Single provider
pytest tests/providers/test_kia.py -v
```

### Desktop (TypeScript + Rust)
```bash
cd desktop

# TypeScript check
npx tsc --noEmit

# Frontend unit tests (vitest)
npx vitest run

# Frontend tests with coverage
npx vitest run --coverage

# Rust tests (requires dist/ to exist — Tauri macro needs it)
mkdir -p dist && cd src-tauri && cargo test --all-targets

# Dev mode (hot reload)
npm run tauri dev
```

### Git hooks
Pre-commit runs ruff (Python) and ESLint (TypeScript, if config exists).
Commit-msg enforces max 100 chars per line.
```bash
git config core.hooksPath .githooks   # one-time setup
```

## Critical Gotchas

**`usedforsecurity=False` on `hashlib.md5`**: BYD and CUPRA providers use MD5 for
protocol-required signatures. Always pass `usedforsecurity=False`; never add `# noqa: S324`
(S324 is not in the ruff `select` list so noqa directives trigger RUF100).

**KiaAuthManager test fixtures**: `AuthManager.__new__` is used in some tests to bypass
`__init__`. Any fixture that does this must manually set `mgr._encryption_key = None`
or the attribute will be missing and tests will `AttributeError`.

**`tauri::generate_context!()`**: This macro reads `tauri.conf.json` and checks that
`frontendDist` (`../dist`) exists at **compile time**. Always run `npm run build` (or at
minimum `mkdir -p dist`) before `cargo test` or `cargo llvm-cov`. In CI the `if: always()`
coverage step includes `mkdir -p ../dist` for this reason.

**SetupWizard first step**: The wizard opens on `deploy_mode` (not `docker`). In vitest
tests, navigation helpers must click "Continue" to advance from `deploy_mode` → `docker`
before clicking "Next" to reach the provider step. See `goToDockerStep()` in
`desktop/src/pages/__tests__/SetupWizard.test.tsx`.

**Gitleaks**: `.gitleaks.toml` is committed and must always exist. It allowlists known
false positives (placeholder tokens in docs, protocol constants in provider clients).
The CI scan uses `--config .gitleaks.toml` exclusively — there is no fallback scan.

**Authentication** (all deploy modes): OAuth2 client credentials are the only
supported method. Orchestrators and clients exchange `OAUTH_<NAME>_CLIENT_ID` +
`OAUTH_<NAME>_CLIENT_SECRET` (decrypting the `*_ENCRYPTED` form with the Fernet
key when needed) for a scoped, short-lived JWT at `POST /oauth/token`. There is
no static `VEHICLE_API_TOKEN`. ZeroClaw is read-only (`vehicles:read`,
`providers:read`); Command Router owns command/gemma vehicle writes with its
separate `vehicles:read` + `vehicles:write` OAuth client and confirmation tokens.

## CI Pipeline

Two workflows: `ci.yml` (runs on every push to main) and `release.yml` (push `v*` tags
or manual dispatch).

Jobs in CI: Tests · Lint · Desktop Check · Security Gates · Docker Build · Coverage Report

**To release**:
```bash
git tag v0.2.0
git push origin v0.2.0
```
Or use GitHub Actions → Build → Run workflow (manual dispatch).

## Provider Development

To add a new provider:
1. Create `src/providers/<slug>/` with `__init__.py`, `adapter.py` (implements
   `VehicleProvider`), and `client.py` if needed.
2. Register in `src/uniclaw/registry.py`.
3. Add credentials to `.env.example` and `src/uniclaw/config.py`.
4. Add `tests/providers/test_<slug>.py`.
5. Add to `SetupWizard.tsx` `PROVIDER_GROUPS` array in the desktop.

Cross-provider contract is enforced by `tests/providers/test_contract.py` — all
providers are parametrized through the same interface assertions.

## Security Notes

- **Secrets must NEVER be hardcoded**. All credentials (API keys, tokens, client secrets,
  emails, phone numbers) belong in `.env` (gitignored) and loaded via `os.environ.get()`.
- **Gitleaks scanning**: `.gitleaks.toml` is committed and enforced in CI. Run `gitleaks detect --verbose`
  before committing credential-related code.
- **Accidental commit recovery**: Use `git filter-repo --blob-callback` to purge secrets from history,
  then immediately rotate the compromised credential on its provider platform.
- `.env` must be `chmod 600`; secrets directory `chmod 700`
- Bot tokens must never be echoed to logs
- `0.0.0.0` / `::` bind is rejected in local deploy mode
- See `docs/security-release-gates.md` before tagging a release

## Commit Checklist

**Every commit that changes behaviour must update all affected artefacts.**
Before marking a task done, check each item deliberately — not as a formality:

| Artefact | Update when… |
|---|---|
| `docs/development.md` | build commands, setup steps, or env vars change |
| `tests/README.md` | test tier counts, run commands, or structure change |
| `AGENTS.md` / `CLAUDE.md` | architecture decisions, gotchas, or provider list change |
| `.env.example` | env vars are added or removed |
| `pyproject.toml` | markers, addopts, or dependencies change |
| `docker-compose.yml` / `Dockerfile` | services, build stages, or pip deps change |
| Provider `README.md` | auth flow or setup steps for that provider change |

If none of these need updating that is fine — but the check must be deliberate, not
skipped. "I checked and nothing needs updating" is the acceptable outcome; skipping
the check is not.
