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
- **Gitleaks scanning**: `.gitleaks.toml` is committed and enforced in CI. It allowlists
  known false positives (placeholder tokens in docs, protocol constants). The CI scan uses
  `--config .gitleaks.toml` exclusively — there is no fallback scan.
- **Pre-commit hook**: Run `gitleaks detect --verbose` before pushing any credential-related code.
- **Accidental commit recovery**: Use `git filter-repo --blob-callback` to rewrite all history
  and purge secrets, then immediately rotate the compromised credential on its provider platform.
- `.env` must be `chmod 600`; secrets directory `chmod 700`
- Bot tokens must never be echoed to logs
- `0.0.0.0` / `::` bind is rejected in local deploy mode
- See `docs/security-release-gates.md` before tagging a release

## AI Coding Guidelines

Behavioral rules derived from Andrej Karpathy's observations on LLM coding pitfalls.
These apply to every AI-assisted change in this repository.

### 1. Think Before Coding — Architectural Questions Are Mandatory

**This is a hard gate. No code is written until all applicable questions are answered.**

Before implementing anything, answer every applicable question out loud:

**Placement questions (required for every change):**
1. Where does this logic belong? (orchestrator vs service layer vs UI layer)
2. What happens when a second instance of this pattern arrives? (can it be added without touching this code?)
3. Can auto-discovery or convention make a central registry unnecessary?
4. Is this needed at setup time only, at runtime only, or both?
5. Do both deploy modes (local + Docker) share one implementation?
6. What is the minimal interface the caller needs to invoke?

If you cannot answer all six — stop. Name what's missing. Ask before writing.

**Surface tradeoffs before writing code:**
- State assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

**The test:** If a senior engineer would be surprised to find this logic where you placed it — it's in the wrong place. Answer question 1 again before proceeding.

### 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

Every changed line should trace directly to the user's request.

### 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

### 5. Change Validation Protocol

**Every change must be validated before declaring it done. No exceptions.**

After every code change:

1. **Trace ALL affected code paths** — not just the one you edited. For any
   function or feature, grep all call sites and verify each one handles the
   change correctly. A fix that works in one path but silently breaks another
   is not a fix.

2. **Shell scripts (`setup.sh`, CI scripts)**:
   - Run `bash -n <script>` for syntax validation
   - Grep every call site of changed functions (`grep -n "function_name"`)
   - Confirm `|| true` / `set -e` interactions are intentional at every call site
   - Trace: fresh setup path AND add-provider/add-channel paths independently

3. **Python scripts**:
   - Run the script in isolation with representative args before declaring it works
   - For `scripts/tesla_fleet_auth.py` and similar: test the "already done" fast-path
     AND the main flow path

4. **The "I tested it" bar**: Do not say a fix is complete unless you have either
   (a) run the affected code path end-to-end, or (b) traced every branch and
   confirmed the logic is correct with specific evidence (grep output, file
   reads, syntax checks). "Looks right" is not evidence.

5. **setup.sh specifically**: After any change, verify these four states work:
   - Fresh setup (option 1) with the affected provider
   - Add provider (option 2) with the affected provider
   - Already-configured re-run (idempotent)
   - Services not running (graceful degradation path)

6. **install-local.sh readiness specifically**: Never declare "ready" from
  process health alone. For local mode, setup completion must verify business-level
  readiness with live API checks:
  - Provider auth status endpoint succeeds and reports authenticated
  - Vehicles endpoint returns at least one discovered vehicle
  - For `AI_MODE=command`, command-router completion endpoint must return a valid response payload
  - For `ENABLE_TELEGRAM=true`, Telegram Bot API `getMe` must succeed with configured bot token
  - If these checks fail, setup must exit non-zero and report a clear failure reason

7. **Secrets and Credentials** (CRITICAL):
   - **NEVER hardcode**: API keys, OAuth tokens, client secrets, email addresses,
     phone numbers, or any personally identifiable information (PII) in source code.
   - **Use environment variables only**: All credentials must be loaded from `.env`
     via `os.environ.get()` (Python) or `process.env` (Node.js). `.env` is gitignored.
   - **Validation before commit**:
     - Run `gitleaks detect --verbose` to scan for leaked secrets before committing
     - Check `.gitleaks.toml` allowlist if you have legitimate placeholder constants
     - Grep suspicious files manually: `grep -E "secret|token|key|password|email|@" <file>`
   - **If secrets are accidentally committed**:
     - Use `git filter-repo --blob-callback` to purge from all history (not just HEAD)
     - Verify removal: `git log --all -p -- <file> | grep <secret>` should return 0 matches
     - Force push to all remotes: `git push <remote> <branch> --force --no-verify`
     - **Immediately rotate the compromised credential** on the provider's dashboard
       (e.g., Tesla developer.tesla.com, AWS console, etc.)
     - Update `.env.example` with placeholder showing the expected env var format
   - **Examples of correct patterns**:
     ```python
     # ✅ CORRECT: Load from environment
     client_id = os.environ.get('TESLA_CLIENT_ID', '')
     client_secret = os.environ.get('TESLA_CLIENT_SECRET', '')
     email = os.environ.get('IMAP_EMAIL', '')

     # ❌ WRONG: Hardcoded (will be rejected in code review)
     client_id = 'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'  # placeholder UUID
     client_secret = 'ta-secret.REDACTED'                # placeholder secret
     email = 'placeholder@example.invalid'               # RFC2606 reserved TLD
     ```

### UniClaw-Specific Rules

- **Every commit that changes behaviour must update all affected artefacts.**
  Before closing any task, check and update as needed:
  - `docs/development.md` — build commands, setup steps, env vars
  - `tests/README.md` — test structure, tier counts, run commands
  - `AGENTS.md` / `CLAUDE.md` — architecture decisions, gotchas, provider list
  - `.env.example` — new or removed env vars
  - `pyproject.toml` — new markers, addopts changes, dependency bumps
  - `docker-compose.yml` / `Dockerfile` — new services, build stages, pip deps
  - Provider-specific `README.md` (e.g. `src/providers/tesla/README.md`) for
    any auth-flow or setup changes
  If none of these need updating, that is fine — but the check must be deliberate,
  not skipped.

- **Every code change (feature, bug fix, or refactor) requires tests. No exceptions.**
  Choose the tier(s) that cover the change:

  | Tier | Where | Write when… |
  |---|---|---|
  | **Unit** | `tests/core/`, `tests/providers/`, `tests/extensions/` | Any new function, class, or logic branch |
  | **Functional** | `tests/functional/` | Any new or changed API endpoint (real FastAPI app, mocked HTTP) |
  | **Contract** | `tests/contract/` | Any new vehicle provider |
  | **Integration** | `tests/integration/` | Live OEM API flows (nightly only) |
  | **UI / E2E** | `desktop/e2e/` | Any new SetupWizard step or desktop auth flow |

  Mandatory rules:
  - **Every bug fix must have a failing test first.** Write the test, confirm it
    fails, then fix the bug.
  - **Every new API endpoint** → functional test in `tests/functional/`.
  - **Every new provider** → contract test in `tests/contract/`, added to
    `ALL_PROVIDERS` in `tests/contract/conftest.py`.
  - **Every new setup.sh code path** → structural test in `tests/core/test_scripts.py`
    (e.g. new functions, new PKCE call sites, new `|| true` guards).
  - **Every new standalone script** (`scripts/*.py`) → unit tests in
    `tests/core/test_<script_name>.py` covering: happy path, error/timeout paths,
    fast-path (already done), and any file-write side effects.

  Before marking any task done, answer:
  1. What tier(s) does this change belong to?
  2. What tests did I write?
  3. Did they fail before the fix and pass after?

- **Every new API endpoint must have a functional test** in `tests/functional/`.
- **Every new provider must pass the contract suite** in `tests/contract/` — add
  it to `ALL_PROVIDERS` in `tests/contract/conftest.py` before merging.
- **Commit messages** must follow Conventional Commits (enforced by commit-msg hook).
  Subject ≤72 chars. Body required. All body lines ≤100 chars.
