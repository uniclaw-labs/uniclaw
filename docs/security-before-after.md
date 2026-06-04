# UniClaw Security: Before & After

This document gives a visual, end-to-end comparison of the UniClaw security
posture **before** the v2 hardening work and **after** it. It follows a single
"unlock my car" request through the system in each era so the architectural
shift is concrete rather than abstract.

For the full layered design and threat model, see
[security-design.md](security-design.md).

---

## BEFORE — Pre-hardening

A single shared secret authorized every client, and the LLM agent (ZeroClaw)
held write authority and talked directly to the vehicle service.

```mermaid
flowchart TB
    User([User in Telegram]):::ext
    subgraph Edge[" "]
      ZC["ZeroClaw (LLM agent)<br/>interprets NL → builds API call"]:::llm
    end
    VS["Vehicle Service (FastAPI)"]:::svc
    OEM["OEM Cloud API"]:::ext
    Env[".env<br/>plaintext secrets"]:::bad

    User -->|"<b>1</b> · 'unlock the car'"| ZC
    ZC -->|"<b>2</b> · HTTP (plaintext)<br/>Bearer VEHICLE_API_TOKEN<br/>(static, shared, never expires)"| VS
    VS -->|"<b>3</b> · unlock()"| OEM
    Env -.->|"<b>4</b> · shared token read by everyone"| ZC
    Env -.->|"<b>5</b>"| VS

    classDef ext fill:#37474f,stroke:#90a4ae,color:#fff
    classDef llm fill:#b71c1c,stroke:#ff8a80,color:#fff
    classDef svc fill:#1565c0,stroke:#90caf9,color:#fff
    classDef bad fill:#4e342e,stroke:#bcaaa4,color:#fff
```

### Step-by-step explanation (before)

1. **User issues a natural-language request.** The user types "unlock the car"
   into a Telegram chat. There is no notion of *who* is allowed to do *what* —
   any message that reaches the bot is treated as authoritative intent.
2. **ZeroClaw interprets and acts directly.** The LLM agent parses the message,
   decides it means `unlock`, and constructs the API call itself. Crucially the
   *interpreter* and the *actuator* are the same component, so anything that can
   influence the LLM's reasoning can influence a real vehicle command. The call
   goes over plain HTTP carrying a static `VEHICLE_API_TOKEN` that never
   expires and grants full read **and** write scope.
3. **The vehicle service executes unconditionally.** It validates only that the
   bearer token matches the one shared secret, then calls `unlock()` on the OEM
   cloud. There is no per-action authorization, no confirmation, no policy
   check, and no audit record — the door simply unlocks.
4. **The shared token is broadly readable.** ZeroClaw reads the same plaintext
   token every other component uses. A poisoned OEM status response (prompt
   injection), a leaked log line, or a backup of `.env` all expose the one
   secret that unlocks everything.
5. **The vehicle service trusts the same secret.** Because the token is
   symmetric and static, possessing it *is* authorization. There is no second
   factor, no transport identity, and no expiry to bound the blast radius.

**What an attacker needed: one thing.**

```mermaid
flowchart LR
    A["Steal static token<br/>(from .env, logs, or<br/>a poisoned OEM status<br/>response → prompt injection)"]:::bad --> B["Token never expires,<br/>full read+write scope"]:::bad --> C["Unlock / start / charge<br/>any vehicle. No record."]:::bad
    classDef bad fill:#b71c1c,stroke:#ff8a80,color:#fff
```

### Weaknesses in the "before" model

| # | Weakness | Consequence |
|---|----------|-------------|
| 1 | Static `VEHICLE_API_TOKEN`, shared by all clients | One leak = total, permanent compromise |
| 2 | **LLM (ZeroClaw) held write authority** | Prompt injection → real vehicle commands |
| 3 | No confirmation step | Any request executes instantly |
| 4 | No policy controls | No rate limits, quiet hours, or geofence |
| 5 | Plaintext secrets in `.env` | Disk/backup exposure leaks everything |
| 6 | Plain HTTP between services | Network sniff = credential capture |
| 7 | No audit trail | Breach is invisible and unprovable |
| 8 | Unpinned deps, no release gate | Supply-chain tampering ships silently |

---

## AFTER — Hardened

Defense in depth: the LLM is read-only, a deterministic router holds write
authority, and every write must clear scoped tokens, a single-use confirmation,
the policy engine, biometric step-up, mutual TLS, and a tamper-evident audit
chain.

```mermaid
flowchart TB
    User([User in Telegram]):::ext

    ZC["ZeroClaw (LLM agent)<br/>scope: vehicles:read only"]:::llm
    CR["Command-Router<br/>deterministic classify()<br/>scope: vehicles:read+write"]:::gate
    POL["Policy Engine<br/>rate / quiet-hours / geofence /<br/>auto-approve window / cooldown"]:::pol
    WA["WebAuthn / Touch ID<br/>step-up (sensitive actions)"]:::pol
    VS["Vehicle Service (FastAPI)<br/>scope + confirm-token enforced"]:::svc
    OAUTH["OAuth2 server<br/>scoped JWT, 900s, jti revoke"]:::auth
    AUD["Hash-chained<br/>audit log"]:::aud
    SR["Secret resolver<br/>keyring → Fernet → plaintext"]:::auth
    OEM["OEM Cloud API"]:::ext

    User -->|"<b>1</b> · 'unlock the car'"| ZC
    ZC -->|"<b>2</b> · reads status only<br/>(cannot write)"| VS
    ZC -->|"<b>3</b> · 'user wants unlock'"| CR

    CR -->|"<b>4</b> · classify() = deterministic,<br/>injection-resistant"| CR
    CR -->|"<b>5</b>"| POL
    POL -->|"<b>6</b>"| WA
    WA -->|"<b>7</b> · issue single-use<br/>X-Confirm-Token"| User
    User -->|"<b>8</b> · ✔ confirm in channel"| CR
    CR -->|"<b>9</b> · mTLS + scoped JWT +<br/>X-Confirm-Token"| VS

    OAUTH -.->|"<b>10</b> · short-lived scoped JWT"| ZC
    OAUTH -.->|"<b>10</b> · short-lived scoped JWT"| CR
    SR -.->|"<b>11</b> · secrets at rest"| OAUTH
    VS -->|"<b>12</b> · every write appended"| AUD
    VS -->|"<b>13</b> · unlock()"| OEM

    classDef ext fill:#37474f,stroke:#90a4ae,color:#fff
    classDef llm fill:#ef6c00,stroke:#ffcc80,color:#fff
    classDef gate fill:#2e7d32,stroke:#a5d6a7,color:#fff
    classDef pol fill:#00695c,stroke:#80cbc4,color:#fff
    classDef svc fill:#1565c0,stroke:#90caf9,color:#fff
    classDef auth fill:#4527a0,stroke:#b39ddb,color:#fff
    classDef aud fill:#827717,stroke:#e6ee9c,color:#fff
```

### Step-by-step explanation (after)

1. **User issues a natural-language request.** As before, the user types
   "unlock the car" into Telegram — but this intent now enters a pipeline of
   independent controls rather than a single trusted actor.
2. **ZeroClaw can only read.** The LLM agent holds a token scoped to
   `vehicles:read` only. It may fetch status to answer questions, but the
   vehicle service will reject any write it attempts — so prompt injection of
   the LLM cannot, by itself, move the car. This is the key containment move.
3. **ZeroClaw hands intent to the router.** Instead of acting, ZeroClaw forwards
   the *interpreted intent* ("user wants unlock") to the command-router. The
   interpreter and the actuator are now separate components with separate
   trust.
4. **The router re-derives intent deterministically.** `classify()` is a
   rules-based, non-LLM classifier. It re-parses the request independently of
   the LLM, so text crafted to manipulate a language model has no effect here.
   Ambiguous or conflicting writes are rejected rather than guessed.
5. **The policy engine evaluates context.** The candidate write is checked
   against rate limits, quiet hours, geofence, auto-approve windows, and
   failed-confirmation cooldowns. A request can be throttled or blocked purely
   on policy grounds before any user prompt appears.
6. **Step-up authentication is required for sensitive actions.** For actions
   classified as high-risk, the flow demands a WebAuthn / Touch ID assertion,
   binding the action to a hardware-backed credential the attacker does not
   hold.
7. **A single-use confirm-token is issued to the user.** Having passed policy
   and step-up, the system mints a one-time `X-Confirm-Token` and presents the
   confirmation in the user's channel. The token is bound to this specific
   action and cannot be replayed.
8. **The user confirms in-channel.** The user explicitly approves (e.g. an
   inline confirm button). Only this human acknowledgement releases the token
   back to the router.
9. **The router calls the vehicle service over mTLS.** The actual write carries
   three independent credentials at once: a mutual-TLS client certificate
   (transport identity), a short-lived scoped JWT (authorization), and the
   single-use `X-Confirm-Token` (intent proof). The vehicle service enforces
   all three before acting.
10. **Tokens are short-lived and scoped.** Both ZeroClaw and the router obtain
    their JWTs from the OAuth2 server; each token expires in 900 seconds, is
    scoped to exactly what that client may do, and carries a `jti` so it can be
    revoked immediately.
11. **Secrets are protected at rest.** The OAuth2 server resolves its signing
    and client secrets through the secret resolver chain (keyring → Fernet →
    plaintext fallback), so credentials are not sitting in cleartext on disk.
12. **Every write is recorded in a tamper-evident chain.** Before the command
    reaches the OEM, the vehicle service appends it to a hash-chained audit
    log. Any later attempt to alter or delete history breaks the chain and is
    detectable.
13. **Only now does the vehicle service act.** With transport identity, scope,
    confirmation, policy, step-up, and audit all satisfied, `unlock()` is
    finally called on the OEM cloud.

**What an attacker now needs: every layer at once.**

```mermaid
flowchart LR
    A["Steal a JWT"]:::step --> B["…but it expires in 900s<br/>+ scoped + revocable"]:::block
    B --> C["Need write scope<br/>→ only command-router has it"]:::block
    C --> D["Need a valid single-use<br/>confirm-token"]:::block
    D --> E["Need to pass the<br/>policy engine"]:::block
    E --> F["Need WebAuthn /<br/>Touch ID for step-up"]:::block
    F --> G["Need a trusted client cert<br/>(mTLS handshake)"]:::block
    G --> H["…and every write is<br/>recorded in a tamper-<br/>evident hash chain"]:::aud
    classDef step fill:#ef6c00,stroke:#ffcc80,color:#fff
    classDef block fill:#2e7d32,stroke:#a5d6a7,color:#fff
    classDef aud fill:#827717,stroke:#e6ee9c,color:#fff
```

---

## The layer-by-layer transformation

```mermaid
flowchart LR
    subgraph BEFORE["🔓 BEFORE"]
      direction TB
      b1["Static shared token"]:::bad
      b2["LLM writes directly"]:::bad
      b3["No confirmation"]:::bad
      b4["No policy"]:::bad
      b5["Plaintext secrets"]:::bad
      b6["Plain HTTP"]:::bad
      b7["No audit"]:::bad
      b8["Unpinned deps"]:::bad
    end
    subgraph AFTER["🔒 AFTER"]
      direction TB
      a1["OAuth2 scoped JWT, 900s, revoke"]:::good
      a2["LLM read-only; deterministic router writes"]:::good
      a3["Single-use X-Confirm-Token"]:::good
      a4["Policy engine + WebAuthn step-up"]:::good
      a5["keyring → Fernet resolver"]:::good
      a6["mTLS (default-on in Docker)"]:::good
      a7["Hash-chained audit log"]:::good
      a8["Hash-pinned deps + release gates"]:::good
    end
    b1 --> a1
    b2 --> a2
    b3 --> a3
    b4 --> a4
    b5 --> a5
    b6 --> a6
    b7 --> a7
    b8 --> a8
    classDef bad fill:#b71c1c,stroke:#ff8a80,color:#fff
    classDef good fill:#2e7d32,stroke:#a5d6a7,color:#fff
```

### The core architectural shift in one sentence

> **Before:** a single static secret authorized an LLM to act directly on the
> vehicle.
>
> **After:** the LLM can only *read*; a deterministic, injection-resistant
> router holds write authority behind scoped short-lived tokens, single-use
> confirmations, a policy engine, biometric step-up, mutual-TLS transport, and a
> tamper-evident audit chain — each an independent layer an attacker must defeat
> simultaneously.
