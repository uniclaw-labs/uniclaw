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

    User -->|"'unlock the car'"| ZC
    ZC -->|"HTTP (plaintext)<br/>Bearer VEHICLE_API_TOKEN<br/>(static, shared, never expires)"| VS
    VS -->|"unlock()"| OEM
    Env -.->|"shared token read by everyone"| ZC
    Env -.-> VS

    classDef ext fill:#37474f,stroke:#90a4ae,color:#fff
    classDef llm fill:#b71c1c,stroke:#ff8a80,color:#fff
    classDef svc fill:#1565c0,stroke:#90caf9,color:#fff
    classDef bad fill:#4e342e,stroke:#bcaaa4,color:#fff
```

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

    User -->|"'unlock the car'"| ZC
    ZC -->|"reads status only<br/>(cannot write)"| VS
    ZC -->|"'user wants unlock'"| CR

    CR -->|"classify() = deterministic,<br/>injection-resistant"| CR
    CR --> POL
    POL --> WA
    WA -->|"issue single-use<br/>X-Confirm-Token"| User
    User -->|"✔ confirm in channel"| CR
    CR -->|"mTLS + scoped JWT +<br/>X-Confirm-Token"| VS

    OAUTH -.->|"short-lived scoped JWT"| ZC
    OAUTH -.->|"short-lived scoped JWT"| CR
    SR -.->|"secrets at rest"| OAUTH
    VS -->|"every write appended"| AUD
    VS -->|"unlock()"| OEM

    classDef ext fill:#37474f,stroke:#90a4ae,color:#fff
    classDef llm fill:#ef6c00,stroke:#ffcc80,color:#fff
    classDef gate fill:#2e7d32,stroke:#a5d6a7,color:#fff
    classDef pol fill:#00695c,stroke:#80cbc4,color:#fff
    classDef svc fill:#1565c0,stroke:#90caf9,color:#fff
    classDef auth fill:#4527a0,stroke:#b39ddb,color:#fff
    classDef aud fill:#827717,stroke:#e6ee9c,color:#fff
```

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
