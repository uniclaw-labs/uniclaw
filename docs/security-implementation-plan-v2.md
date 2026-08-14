# UniClaw Security Hardening — Implementation Plan v2

> Supersedes the original 4-phase plan. This version reflects what has **actually**
> shipped (audited commit-by-commit), corrects the phase labelling, folds in the
> new requirement to **make all service endpoints configurable**, and lays out the
> remaining work commit-by-commit so each phase is "done to the point".
>
> Branch: `feature/security-gates` (local-only, no upstream — safe to reshape).

---

## 1. Where we actually are (audited)

Baseline: `3cdada1`. Commits since, after the message rewording:

| Commit | Phase | State |
|---|---|---|
| `5f83ead` docs: security design | 1.1 | ✅ |
| `f3aa3bc` jti + revocation | 1.2 | ✅ |
| `2047608` 15-min token expiry | 1.3 | ✅ |
| `200193d` hash-chained audit log | 1.4 | ✅ |
| `c0ce43c` out-of-band write notify | 1.5 | ✅ |
| `6b7ff14` keyring-first secret resolver | 1.6 | ✅ |
| `351ac3c` fail readiness on plaintext secrets | 1.x | ✅ |
| `94843c5` migrate plaintext env secrets | 1.x | ✅ |
| `9e3dce4` + `b920cfe` OAuth-only purge | 1.7 | ✅ (exceeded plan) |
| `b7a262a` PyJWT 2.13.0 bump | 4 (partial) | ◑ only this Phase-4 item landed |
| `f97e5fc` X-Confirm-Token flow + route gating | 2.1 / 2.3 | ✅ |
| `cced2dd` write-endpoint test alignment | 2.x | ✅ |
| `a36cd8b` ZeroClaw read-only / router writes | 3.2 | ✅ |
| `20aa826` agent-containment readiness validator | 3.4-ish | ✅ (was mislabeled "Phase 4") |

**Not built yet:** Phase 2.2, 2.4, 2.5 · Phase 3.1 (hardening), 3.3, 3.4 (network) ·
Phase 4.1, 4.2, 4.3, 4.4 · the new configurable-endpoints requirement.

**History decision (D0 = HARD RESET):** We reset to `b7a262a` — keeping all of
Phase 1 and the PyJWT security bump — and **rebuild Phase 2 onward from scratch**
with configurable endpoints baked in from the first commit. The four dropped
commits (`f97e5fc`, `cced2dd`, `a36cd8b`, `20aa826`) were correct and tested; their
logic is **reused**, not discarded — re-committed cleanly on top of the new
endpoint foundation so Phase 2/3 are coherent end-to-end.

Reset target: `b7a262a` (`fix(deps): upgrade PyJWT to 2.13.0 and format stray files`).
A safety tag `pre-reset/security-gates-v1` is created on the current `20aa826`
**before** the reset so nothing is unrecoverable. Local-only branch; no remote is
ever touched.

---

## 2. Guiding principles (every commit)

- Tests-first for any behaviour change; new endpoint → functional test; new module
  → unit tests (happy + error + edge). Contract suite for any provider touch.
- Conventional Commits, subject ≤72, body required, body lines ≤100.
- Orchestrators stay dumb pipes; business logic lives in the service layer;
  validators auto-discover by file presence.
- No hardcoded secrets or URLs; everything resolvable from env with safe defaults.
- `ruff` + `tsc`/`vitest`/`cargo` green; `gitleaks detect` before each commit.
- Run the doc-update checklist (AGENTS.md table) deliberately each commit.

---

## 3. Workstream A — Configurable endpoints (cross-cutting, do first)

**Why first:** the policy engine, channel buttons, mTLS, and readiness validators
all need one authoritative way to resolve service URLs. Today URLs are partially in
`config.py` (`vehicle_service_host/port`, `uniclaw_public_url`) and partially
hardcoded/env-scattered in extensions, scripts, and templates.

**Architectural answers (the 6 questions):**
1. Belongs in the **config/service layer** (`src/uniclaw/endpoints.py` + `config.py`),
   never in orchestrators.
2. Second instance (new service/channel base URL) = add one settings field + one
   `.env.example` line; no call-site edits.
3. A single resolver module makes a registry unnecessary; callers ask by name.
4. Needed at **setup time and runtime** — one implementation.
5. Local + Docker share it (env-driven; compose passes the same vars).
6. Minimal interface: `endpoints.vehicle_service_url()`, `endpoints.command_router_url()`,
   `endpoints.channel_api_base("telegram")`, etc.

**Commit A.1 — `feat(config): centralize service + channel endpoint resolution`**
- New `src/uniclaw/endpoints.py`: resolves every URL from settings/env with defaults:
  - `VEHICLE_SERVICE_URL` (derived from host/port if unset), `COMMAND_ROUTER_URL`,
    `ZEROCLAW_URL`, `UNICLAW_PUBLIC_URL`.
  - Channel API bases (overridable for self-host/testing): `TELEGRAM_API_BASE`
    (default `https://api.telegram.org`), `SLACK_API_BASE`, `DISCORD_API_BASE`,
    `WHATSAPP_API_BASE`.
  - Bind host/port for the service; keep the existing `0.0.0.0`/`::` local-mode guard.
- Extend `config.py` with the matching fields + `AliasChoices` for back-compat.
- Replace hardcoded URLs in: `extensions/command_router/src/*`, `scripts/telegram_fallback.py`,
  `scripts/check_readiness.py`, validators, and the zeroclaw templates (already use
  `${VEHICLE_SERVICE_URL}` — confirm and extend to command-router URL).
- `.env.example` documents every new var.
- Tests: `tests/core/test_endpoints.py` (defaults, overrides, derivation, guard).

---

## 4. Phase 2 (complete) — Per-action confirmation, done right

### Commit 2.2 — `feat(policy): policy engine with auto-approve, limits, quiet hours, geofence`
New `src/uniclaw/policy.py` — single decision point consumed by `confirmations.py`
(this merges original 2.2 **and** 3.3):
- **Policy table:** action → `auto | owner_confirm | step_up` (replaces the static
  `OWNER_CONFIRM_ACTIONS`/`STEP_UP_ACTIONS` constants; those become defaults).
- **Auto-approve windows:** after a successful `owner_confirm` for (client, vehicle,
  action), repeats within `CONFIRM_AUTO_APPROVE_WINDOW_SECONDS` (default `0` = off)
  are auto-approved. Cuts confirmation fatigue.
- **Rate limits:** fixed-window counters per (client, action, vehicle);
  `POLICY_RATE_LIMITS_JSON` configurable; over-limit → reject 429.
- **Quiet hours:** `QUIET_HOURS_START/END` + `QUIET_HOURS_TZ`; during quiet hours
  escalate `auto`/`owner_confirm` → `step_up`.
- **Geofence:** when provider exposes location and action is `unlock`, require
  `step_up` outside `GEOFENCE_HOME_LAT/LON` + `GEOFENCE_RADIUS_M`. No-op when
  location unavailable (graceful).
- **Velocity / failed-confirm cooldown:** lock an action after N failed confirms
  within a window (`POLICY_FAILED_COOLDOWN_*`).
- `action_policy()` in `confirmations.py` delegates to the engine with context
  (now, location, recent-approval state, rate state).
- Tests: `tests/core/test_policy.py` — each rule isolated; functional test asserting
  an `auto` window short-circuits a confirm and quiet-hours forces step_up.

### Commit 2.4 — `feat(desktop): WebAuthn/Touch ID step-up for step_up actions`
Real relying-party WebAuthn (genuine security, not a local-only gesture):
- Backend (`src/uniclaw/webauthn.py` + routes): registration during setup
  (`POST /webauthn/register/begin|finish`) storing the credential in the encrypted
  store; assertion required to approve a `step_up` intent
  (`POST /vehicles/{id}/intent/{iid}/approve` gains a WebAuthn assertion for step_up).
  Use the `webauthn` (py_webauthn) library; RP id/origin from `UNICLAW_PUBLIC_URL`.
- Desktop: a Rust Tauri command `webauthn_assert()` (macOS Touch ID via platform
  authenticator in the webview, OS password fallback on Linux/Windows); the
  confirmation modal runs it before calling approve for step_up actions.
- Tests: backend unit tests (begin/finish/verify, replay, wrong-origin reject);
  vitest for the modal gating; mark the Rust biometric path behind a feature flag
  so CI without a TPM still builds.

### Commit 2.5 — `feat(channels): inline confirm buttons for owner_confirm actions`
- Command Router owns this (it owns writes). For `owner_confirm` actions it creates
  the intent, then sends a channel-native interactive message
  (Confirm/Cancel) carrying `intent_id`; on the callback it approves + executes.
- Per-channel rendering via an **auto-discovered** adapter
  (`extensions/command_router/src/channels/<slug>.py` exporting a `ConfirmRenderer`),
  mirroring the validators pattern — adding WhatsApp later = one file.
- First adapters: Telegram (inline keyboard + `callback_query`), Slack (Block Kit),
  Discord (components). Numbered-text fallback when a channel has no buttons.
- Tests: `tests/extensions/test_confirm_buttons.py` (render + callback → approve +
  execute; expired/foreign intent rejected).

---

## 5. Phase 3 (complete) — Agent containment + classifier

### Commit 3.1 — `feat(router): harden deterministic NL intent classifier`
- `extensions/command_router/src/router.py`: regex/entity NL → `{action, vehicle,
  confidence}` + fuzzy vehicle resolution ("EV9" → "Kia EV9"); numbered menu stays
  the fallback; ambiguous/low-confidence → ask to disambiguate, **never execute**.
- Tests: exhaustive NL cases + a **prompt-injection regression** (injected "unlock"
  text → classifier returns status/ambiguous, never unlock).

*(3.2 ZeroClaw read-only = shipped `a36cd8b`; 3.3 folded into Commit 2.2.)*

### Commit 3.4 — `feat(validators): loopback-bind / exposure check`
- New `src/uniclaw/validators/network/loopback_bind.py` (auto-discovered): local
  mode probes the host LAN IP and expects connection-refused; Docker mode asserts no
  `0.0.0.0:` publisher on the compose services. Surfaced via `/readiness` and
  `bin/status --deep`.
- Tests: `tests/core/test_loopback_validator.py` + structural test in
  `test_scripts.py` for `bin/status --deep`.

---

## 6. Phase 4 — Supply chain & operational maturity

### Commit 4.1 — `build: pin Python + desktop deps with hash verification`
- Generate a fully-hashed `requirements.lock` with **pip-tools**
  (`pip-compile --generate-hashes`) and install with `--require-hashes` in Docker +
  CI. Desktop: enforce `npm ci` against the existing committed `package-lock.json`.
  New CI step fails on drift.
- Note risk R1 (resolver conflicts, e.g. the known `requests>=2.33` issue) — resolve
  by pinning transitive deps in the lock.

### Commit 4.2 — `feat(ops): automate JWT + client-secret rotation`
- Extend the existing `src/uniclaw/rotate_key.py` for `--jwt-secret` and
  `--client-secret <name>` rotation; rotation invalidates live tokens via the
  revocation client-cutoff so clients auto-remint. launchd (macOS) + systemd timer
  templates. Tests extend `test_rotate_key.py`.

### Commit 4.3 — `feat(ci): release-gate secret max-age + audit-chain integrity`
- `scripts/release_gate.py`: fail the release if any secret exceeds
  `SECRET_MAX_AGE_DAYS` or the audit-chain hash links don't verify. Wire into
  `release.yml` and document in `docs/security-release-gates.md`.

### Commit 4.4 — `feat(net): mTLS default for Docker internal traffic` *(opt-in for local)*
- Compose generates/mounts certs; in **Docker mode the service requires client
  certs** for extension↔service traffic (default ON). **Local mode stays opt-in**
  via `UNICLAW_MTLS=1` so bare-metal installs aren't broken. Uses Workstream A
  endpoints for the cert SANs.
- Tests: config/guard tests + a structural installer/compose test.

---

## 7. Proposed commit order

After `git reset --hard b7a262a` (Phase 1 + PyJWT bump retained):

```
A.1  feat(config): centralize service + channel endpoint resolution
2.1  feat(auth): require X-Confirm-Token for physical vehicle writes
2.2  feat(policy): policy engine (auto-approve, limits, quiet hours, geofence)
3.2  feat(auth): contain agent writes behind read-only ZeroClaw scope
3.1  feat(router): harden deterministic NL intent classifier
3.4  feat(validators): loopback-bind / exposure check + agent containment
2.5  feat(channels): inline confirm buttons for owner_confirm actions
2.4  feat(desktop): WebAuthn/Touch ID step-up for step_up actions
4.1  build: pin Python + desktop deps with hash verification
4.2  feat(ops): automate JWT + client-secret rotation
4.3  feat(ci): release-gate secret max-age + audit-chain integrity
4.4  feat(net): mTLS default for Docker internal traffic (opt-in for local)
```
Rationale: config foundation first; rebuild the confirm-token flow (2.1) on it, then
the policy engine before the UIs that depend on it; containment + validators next;
desktop WebAuthn and mTLS later (most platform-specific); supply-chain/ops gates last.
The previously-shipped 2.1 and 3.2 logic is reused verbatim where still correct.

---

## 8. Test matrix

| Item | Unit | Functional | Contract | UI/E2E |
|---|---|---|---|---|
| A.1 endpoints | ✓ | ✓ (URL-derived routes) | – | – |
| 2.2 policy | ✓ | ✓ | – | – |
| 2.4 WebAuthn | ✓ (RP verify) | ✓ (approve gating) | – | ✓ (modal) |
| 2.5 channel buttons | ✓ | – | – | – |
| 3.1 classifier | ✓ (+ injection) | – | – | – |
| 3.4 loopback | ✓ | ✓ (/readiness) | – | – |
| 4.1 hash-pin | – | – | – | – (CI gate) |
| 4.2 rotation | ✓ | – | – | – |
| 4.3 release gate | ✓ | – | – | – (CI) |
| 4.4 mTLS | ✓ | ✓ (guard) | – | – |

---

## 9. Decisions — RESOLVED

- **D0 — History: HARD RESET.** `git reset --hard b7a262a` (keeps Phase 1 + PyJWT
  bump), redo Phase 2 onward with configurable endpoints baked in. Safety tag
  `pre-reset/security-gates-v1` created first. Local-only; no remote touched.
- **D1 — WebAuthn: FULL.** Backend relying-party WebAuthn with a setup-time
  registration step and a stored (encrypted) credential; assertion required to
  approve `step_up` intents. Touch ID via the platform authenticator on macOS.
- **D2 — Geofence/quiet-hours/auto-approve: present but OFF until configured.**
  RESOLVED. The write-confirm baseline is independent of D2 and always on: every
  physical write requires a confirm token (`owner_confirm` for lock/climate/charge,
  `step_up` for unlock/charge_limits). D2 rules can only make a write **stricter**,
  never looser — geofence and quiet-hours *escalate* `owner_confirm` → `step_up`.
  Auto-approve windows default to `0` (disabled), so no write is ever skipped unless
  the operator explicitly opts into a convenience window, and even then only for an
  identical `owner_confirm` repeat within N seconds (never for `step_up`/unlock).
- **D3 — mTLS: DEFAULT ON for Docker internal traffic.** Compose generates/mounts
  certs and the service requires client certs between extensions and the service in
  Docker mode. Local (bare-metal) mode stays opt-in via `UNICLAW_MTLS=1` to avoid
  breaking simple installs. (Commit 4.4 is no longer "flagged/optional" for Docker.)
- **D4 — Lockfile tooling: pip-tools (`pip-compile --generate-hashes`).** Chosen
  over uv to stay native to the existing pip/`requirements.txt` + Docker flow with
  the least new tooling; output is a hashed `requirements.lock` installed with
  `--require-hashes`.

---

## 10. Risks

- **R1** Hash-pinning may surface transitive resolver conflicts (known `requests`
  case) — resolved by explicit transitive pins in the lock.
- **R2** Desktop WebAuthn/Touch ID is platform-specific; CI runners lack
  authenticators — gate the Rust biometric path behind a feature flag.
- **R3** mTLS is default-on for Docker but opt-in for local; configurable endpoints
  could still break simple installs — covered by guard tests and a compose smoke test.
- **R4** Quiet-hours/geofence depend on per-provider location availability — engine
  must degrade gracefully when location is absent.
