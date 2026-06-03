# UniClaw Security Design

> Canonical reference for UniClaw's defense-in-depth security architecture.
> This document describes the threat model, the layered controls that mitigate
> each threat, and the rationale behind key design decisions. It is the source
> of truth that individual feature commits link back to.

For vulnerability reporting and the high-level security posture, see
[SECURITY.md](../SECURITY.md). For release-time security verification, see
[security-release-gates.md](security-release-gates.md).

---

## 1. What we are protecting

UniClaw is a personal API gateway that can **physically actuate vehicles**:
unlock doors, start climate, start/stop charging, and read precise location.
A successful attack is not a data breach — it is unauthorized physical access
to a car and the ability to track its owner. The security bar is therefore
higher than a typical web service.

The trust boundary is **not** the messaging channel (Telegram, WhatsApp, etc.).
Channels are delivery surfaces. The real boundary is the **bearer credential**
presented to the vehicle service, plus the per-action controls layered on top.

---

## 2. Threat model

| # | Attacker | Capability | What must be prevented |
|---|----------|------------|------------------------|
| T1 | Stranger on the internet | Network probes against a public IP | Reaching the API socket at all |
| T2 | Stranger on the LAN | TCP connect to the service port | Issuing any command without a credential |
| T3 | Prompt injector | Sends adversarial text through a channel | Making the LLM agent choose to call a write endpoint |
| T4 | Compromised channel | Hijacked Telegram/WhatsApp account | Unlocking the vehicle without owner consent |
| T5 | Leaked JWT | Holds a valid short-lived token | Using it for longer than seconds |
| T6 | Leaked client secret | Read `.env` / mint unlimited JWTs | Taking any action silently |
| T7 | Compromised host | Root on the machine | Limiting blast radius and detecting fast |
| T8 | Malicious dependency | Runs code in-process | Reaching the vehicle without a second factor |

The design below maps each layer to the threats it addresses.

---

## 3. Layered controls

```
                         ┌─────────────────────────────────────────┐
  T1,T2  ── Layer 1 ────▶│ Network surface (loopback bind, mTLS)    │
  T5,T6  ── Layer 2 ────▶│ Identity & token lifecycle (JWT, jti)    │
  T3,T4  ── Layer 3 ────▶│ Per-action authorization (Confirm-Token) │
  T3,T4  ── Layer 4 ────▶│ Confirmation UX (push + WebAuthn step-up)│
  T4     ── Layer 5 ────▶│ Policy engine (rate, quiet hours, fence) │
  all    ── Layer 6 ────▶│ Audit & detection (hash-chained log)     │
  T6,T7  ── Layer 7 ────▶│ Agent containment (deterministic intent) │
  T6,T7  ── Layer 8 ────▶│ Secret hygiene (keyring, no plaintext)   │
  T8     ── Layer 9 ────▶│ Supply chain (pinned deps, signing)      │
                         └─────────────────────────────────────────┘
```

### Layer 1 — Network surface  *(T1, T2)*

- **Loopback bind in local mode.** The service rejects any non-loopback host
  (`127.0.0.1`, `::1`, `localhost`); enforced in `src/uniclaw/config.py`. A
  continuous validator (`validators/network/loopback_bind.py`) re-checks this at
  setup and at runtime via `bin/status --deep` so misconfiguration is detected,
  not assumed.
- **Docker port publishing** must bind to `127.0.0.1:` only, never `0.0.0.0:`.
  The same validator asserts no public publisher exists.
- **mTLS.** Enabled by default in Docker (opt-in locally). The service requires
  a client certificate at the TLS handshake — before any HTTP is read. A
  connection without a trusted client cert is refused at the socket layer,
  turning the bearer token into a *second* factor rather than the only one.
  See §5.

### Layer 2 — Identity & token lifecycle  *(T5, T6)*

- **OAuth2 client-credentials only.** The legacy static `VEHICLE_API_TOKEN` is
  removed. Every caller (ZeroClaw, command-router, Alexa, Google Home, desktop)
  authenticates with a `client_id` + `client_secret` and receives a signed JWT.
- **Agent containment.** ZeroClaw is read-only (`vehicles:read`, `providers:read`).
  Command Router uses separate credentials for vehicle writes and must complete
  confirmation-token handshakes before physical commands.
- **15-minute JWT expiry** with silent machine-to-machine refresh. Shorter expiry
  shrinks the usable window of a leaked token (T5). It does **not** defend against
  a leaked secret (T6) — that is what revocation and rotation are for.
- **`jti` claim + in-memory revocation.** Every JWT carries a unique id. A
  revocation store allows instant kill of a single token (`revoke <jti>`) or all
  tokens for a client (`revoke --client zeroclaw`). This is the real "expire now"
  control; expiry length is a coarse backstop. The kill switch is exposed as an
  admin endpoint, `POST /oauth/revoke` (requires the `providers:write` scope),
  accepting `{"jti": ...}` and/or `{"client_id": ...}`. Client revocation records
  a monotonic cutoff so every token issued at or before that instant is rejected.
- **bcrypt-hashed client secrets** (rounds=12), never stored in plaintext.
- **Automated secret rotation.** `python -m uniclaw.rotate_key` rotates the
  Fernet encryption key (default), the JWT signing secret (`--jwt-secret`), or a
  single client secret (`--client-secret <name>`), writing back to `.env` in its
  existing at-rest form (Fernet `*_ENCRYPTED` when a key is present, else
  plaintext). Rotating the JWT secret and restarting invalidates every live
  token by signature mismatch; clients re-mint transparently. launchd and
  systemd timer templates in [`scripts/rotation/`](../scripts/rotation/) schedule
  the JWT rotation; client-secret rotation is operator-driven because the new
  value must also reach the client. For an immediate cut-off of a rotated
  client's live tokens, pair it with `POST /oauth/revoke`.

### Layer 3 — Per-action authorization  *(T3, T4)*

Authentication proves *who* is calling. It does not prove the owner approved
*this specific action right now*. Every sensitive write therefore requires a
**Confirm-Token (CT)** in addition to a valid JWT.

```
POST /vehicles/{id}/intent   { "action": "unlock" }
  → { "intent_id": "<id>", "expires_in": 60, "policy": "step_up" }

POST /vehicles/{id}/intent/{intent_id}/approve
  → { "confirm_token": "<HMAC>", "expires_in": 60, "policy": "step_up" }

POST /vehicles/{id}/unlock   header: X-Confirm-Token: <ct>
  → 200 OK   (or 412 Precondition Required if CT missing/expired/mismatched)
```

The CT is an HMAC over `(client_id, vehicle_id, action, params_hash, policy,
nonce, exp)`, single-use, 60-second TTL, signed with a server-side key. Because
it is enforced in the service, **a direct `curl` with a stolen JWT still cannot
act** — it has no CT, and minting one requires an approved intent.

### Layer 4 — Confirmation UX  *(T3, T4)*

The CT is released only after an out-of-band human approval the agent cannot
fabricate:

| Policy | Approval required |
|--------|-------------------|
| `owner_confirm` | Mac app button **or** channel inline button |
| `step_up` (unlock, charge limit) | Mac app **WebAuthn / Touch ID** — channel approval is insufficient |

A prompt-injected LLM can emit text but cannot tap Touch ID. A hijacked channel
can satisfy `owner_confirm` but not `step_up`.

#### Confirmation policy table

| Action | CT required | Policy | Auto-approve window |
|--------|:----------:|--------|---------------------|
| status, location, list | no | read-only | — |
| refresh / wake | no | idempotent | — |
| lock | yes | owner_confirm | 1h |
| start/stop climate | yes | owner_confirm | 1h |
| start/stop charge | yes | owner_confirm | 1h |
| set charge limit | yes | step_up | **none** |
| unlock | yes | step_up | **none** |

#### Why not confirm everything — the fatigue principle

A confirmation prompt has a fixed budget of user attention. If every read and
every action prompts, the user develops a *reflex* to tap "yes" before reading.
By the time the unlock prompt arrives, it is dismissed unconsciously — the gate
exists in code but has zero protective value. Gating **only physical writes**,
with reads silent and high-frequency actions covered by an auto-approve window,
keeps each prompt rare and therefore meaningful. **The "yes" is only worth
something if it is rare.**

#### Auto-approve window

After the first confirmation of a windowed action, subsequent actions in the
**same `(client, vehicle, action-group)`** run without prompting for 1 hour.
Example: confirming "warm up the car" at 14:02 lets "bump to 75" and "turn it
off" run prompt-free until 15:02. The window is scoped per action-group
(`climate`, `charge`, `lock`); it never covers `unlock` or `set_charge_limit`,
and any `unlock`/`set_charge_limit` request **invalidates** all open windows for
that vehicle (a sensitive action re-establishes trust from scratch).

### Layer 5 — Policy engine  *(T4)*

Business rules evaluated before a CT is issued, regardless of caller identity.
Implemented in `src/uniclaw/policy.py` as a single decision point consumed by
`confirmations.py`. **Every rule below is OFF by default and configured via
environment variables** (see `.env.example` → *Write Confirmation Policy*). Rules
only ever *escalate* confirmation strength (`owner_confirm` → `step_up`); they
never loosen the baseline.

- **Auto-approve window** (`CONFIRM_AUTO_APPROVE_WINDOW_SECONDS`): a repeat of the
  same `owner_confirm` action within the window is auto-approved; `step_up`
  actions are never auto-approved.
- **Per-action rate limits** (`POLICY_RATE_LIMITS_JSON`, per client+vehicle):
  exceeding a limit rejects the write with HTTP 429 + `Retry-After`.
- **Quiet hours** (`QUIET_HOURS_START` / `QUIET_HOURS_END` / `QUIET_HOURS_TZ`):
  during the window, `owner_confirm` escalates to `step_up`.
- **Geofence** (`GEOFENCE_HOME_LAT` / `GEOFENCE_HOME_LON` / `GEOFENCE_RADIUS_M`,
  where location is available): an `unlock` requested outside the home radius
  escalates to `step_up`.
- **Failed-confirmation cooldown** (`POLICY_FAILED_COOLDOWN_THRESHOLD` /
  `_WINDOW_SECONDS` / `_DURATION_SECONDS`): repeated failed confirmations lock the
  action for the cooldown duration (brute-force protection).


### Layer 6 — Audit & detection  *(all threats)*

- **Append-only, hash-chained audit log** (`secrets/audit.log`, mode 600). Each
  line includes the hash of the previous line, so any tampering is detectable. A
  validator verifies the chain at `/readiness`.
- **Out-of-band notifications** on every successful write, pushed to the Mac app
  and the owner's channel: "Climate started by zeroclaw on Model Y at 14:02 from
  127.0.0.1." The owner notices unrequested activity within seconds.
- **Anomaly alerts**: token-mint bursts, first-time client ids, unlocks outside
  trusted zones, broken audit chains.

### Layer 7 — Agent containment  *(T6, T7)*

The LLM is the largest attack surface: non-deterministic, processes untrusted
input as instructions, and (today) can call tools. The design **removes the LLM
from the decision path for writes**:

```
user text → [deterministic intent classifier] → {action, vehicle, confidence}
          → [policy] → [confirmation] → [service call]
                                                    ↑
                              LLM only phrases the response, never chooses the action
```

- The classifier (in `extensions/command_router`) maps natural language to a
  structured action with no LLM inference. "unlock my EV9" still works — the user
  experience is unchanged — but the *decision* is deterministic code, which cannot
  be hijacked by injected text.
- The ZeroClaw LLM client is granted **`vehicles:read` only**. Writes flow through
  the command-router client (separate credentials) after deterministic
  classification and confirmation. There is no code path from LLM output to a
  write endpoint.

### Layer 8 — Secret hygiene  *(T6, T7)*

- **No plaintext secrets, ever.** Every sensitive value (provider secrets, tokens,
  usernames, emails, PINs) is resolved through a chain of **`keyring` (OS Keychain
  / Secret Service) → Fernet-encrypted file**. There is no plaintext rung. A strict
  validator fails readiness if any plaintext secret is detected, and setup migrates
  existing plaintext `.env` values into the keyring automatically.
- **Cross-platform parity.** The resolver uses the Python `keyring` library, which
  selects the OS-native backend (macOS Keychain, Linux Secret Service, Windows
  Credential Locker) behind one API — no OS-specific branches. On headless/CI hosts
  with no keyring backend, it falls back to the Fernet-encrypted file (still never
  plaintext).
- **Startup integrity check**: the `.env` hash is sealed and compared at boot;
  unexpected changes are flagged.
- **Never log secrets**: tokens appear as `Bearer ***`; a logging filter scrubs
  anything matching a token pattern.

### Layer 9 — Supply chain  *(T8)*

- Pinned Python dependencies with hash verification; `npm ci` against a committed
  lockfile.
- Signed release artifacts; release gate checks secret age and audit-chain
  integrity before tagging.

---

## 4. Attack-path comparison

**Before this design**, unauthorized unlock required: obtain one bearer token,
send one HTTP request.

**After this design**, it requires *all* of:

1. Get onto the local network or compromise the host (Layer 1).
2. Present a trusted client certificate if mTLS is enabled (Layer 1).
3. Extract a client secret from the OS keychain — requires Touch ID or root
   (Layers 2, 8).
4. Obtain a valid Confirm-Token for `unlock`, which requires a **WebAuthn / Touch
   ID tap on the Mac app** (Layers 3, 4).
5. Stay within rate limits, inside the geofence, outside quiet hours (Layer 5).
6. Evade the audit log and the owner's real-time push notification (Layer 6).
7. Do it without the LLM ever being able to choose the action (Layer 7).

---

## 5. mTLS

mTLS provides **mutual authentication between processes the operator controls**
(vehicle-service ↔ command-router ↔ extensions ↔ desktop). It is *not* about
proving identity to strangers, so a **local self-signed CA is sufficient** — no
public certificate authority and no internet access are required.

The configuration contract lives in `src/uniclaw/mtls.py` (resolved from the
`UNICLAW_MTLS*` environment variables) and is shared by the server and every
first-party Python client:

- **Enabled by default in Docker** (`UNICLAW_DEPLOY_MODE=docker`). All
  inter-service traffic on the compose network is mutually authenticated; a
  leaked JWT alone is insufficient because the attacker must also hold a trusted
  client certificate to open the connection at all.
- **Opt-in in local mode** (`UNICLAW_MTLS=1`) to keep the default install and
  ad-hoc debugging simple. An explicit `UNICLAW_MTLS` value always wins over the
  deploy-mode default.
- **Certificates are generated by `scripts/gen_mtls_certs.sh`** — a local CA
  (4096-bit, 10y) plus a server certificate (SANs `vehicle-service`,
  `localhost`, `127.0.0.1`, EKU `serverAuth`) and a client certificate (EKU
  `clientAuth`). The script is idempotent and runs unmodified in a minimal
  Alpine init container. In Docker the `mtls-init` service materialises the
  certs into `secrets/mtls/` before any service starts.
- **Server enforcement** is wired in `entrypoint.py`: it fails fast if mTLS is
  enabled but certs are missing, then launches uvicorn with
  `--ssl-cert-reqs=CERT_REQUIRED` so the client cert is demanded at the TLS
  handshake, before any HTTP is read.
- **Client wiring** is per transport: `command-router` (httpx) and the desktop
  app present the client cert and pin the CA; `alexa` (requests) and
  `google-home` (aiohttp) carry stdlib-only helpers that do the same.
- **zeroclaw** ships as a prebuilt binary whose HTTP client cannot be modified,
  so it talks plaintext to a co-located **stunnel sidecar**
  (`zeroclaw/stunnel.conf`) that performs the upstream mTLS handshake on its
  behalf.
- Manual API calls (`curl`) must present `--cert`/`--key` and `--cacert`.
- If certs are missing while mTLS is enabled, startup fails loudly with the
  exact remediation command.

---

## 6. Implementation phases

The controls land in four phases, grouped as commits within a single PR.

| Phase | Layers | Summary |
|-------|--------|---------|
| 1 | 2, 6, 8 | Remove legacy token, OAuth2-only, 15m expiry + `jti` revocation, keyring secret resolver (no plaintext), hash-chained audit log, write notifications |
| 2 | 3, 4 | Confirm-Token intent flow, policy table + auto-approve windows, desktop WebAuthn step-up, channel inline confirm |
| 3 | 1, 5, 7 | Deterministic NL intent classifier, read-only LLM scope, policy engine, loopback-bind validator |
| 4 | 9 | Dependency pinning, secret rotation automation, optional mTLS, release gates |

Each commit is independently tested (`docker compose run --rm test`, `ruff`,
desktop checks) and documented. Every behaviour change updates the affected
artefacts per the commit checklist in [AGENTS.md](../AGENTS.md).
