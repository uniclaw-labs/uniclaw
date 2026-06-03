# UniClaw — Application Workflow

This document describes the full end-to-end workflows of the UniClaw platform,
from first-time setup through every runtime request path.

---

## Table of Contents

1. [High-Level Architecture](#1-high-level-architecture)
2. [Setup Flow — Docker Mode](#2-setup-flow--docker-mode)
3. [Setup Flow — Local Mode](#3-setup-flow--local-mode)
4. [Service Startup Sequence](#4-service-startup-sequence)
5. [Credential Encryption / Decryption](#5-credential-encryption--decryption)
6. [OAuth2 Token Issuance](#6-oauth2-token-issuance)
7. [Provider Authentication](#7-provider-authentication)
8. [Vehicle Command Flow](#8-vehicle-command-flow)
9. [ZeroClaw Messaging Channel Flow](#9-zeroclaw-messaging-channel-flow)
10. [Desktop App Flow](#10-desktop-app-flow)
11. [Alexa / Google Home Extension Flow](#11-alexa--google-home-extension-flow)
12. [Readiness & Health Check Flow](#12-readiness--health-check-flow)
13. [Key Rotation Flow](#13-key-rotation-flow)

---

## 1. High-Level Architecture

```mermaid
graph TB
    subgraph Clients["User-Facing Clients"]
        Desktop["🖥️ Desktop App\n(Tauri/React)"]
        Msg["💬 Messaging Channels\n(Telegram · WhatsApp · Slack\nDiscord · Matrix · IRC · …)"]
        Voice["🎙️ Voice Assistants\n(Alexa · Google Home)"]
    end

    subgraph Core["Core Platform"]
        VS["① Vehicle Service\n(FastAPI · port 8100)"]
        ZC["② ZeroClaw Agent\n(Rust · port 3000)"]
        CR["③ Command Router\n(FastAPI · port 8200)"]
        AX["④ Alexa Extension\n(FastAPI · port 8443)"]
        GH["⑤ Google Home Extension\n(FastAPI · port 8080)"]
    end

    subgraph Providers["OEM Provider Adapters (30+)"]
        P1["Tesla Fleet API\n(PKCE OAuth2)"]
        P2["Tesla Personal\n(TeslaPy)"]
        P3["Kia Connect"]
        P4["BMW ConnectedDrive"]
        P5["Hyundai · Ford · Volvo\nMercedes · Audi · …"]
    end

    subgraph Security["Security Layer"]
        Crypto["🔐 Fernet Encryption\ncrypto.py"]
        OAuth["🔑 OAuth2 Server\noauth.py"]
        Secrets["secrets/\nencryption.key"]
    end

    Desktop -- "OAuth token → REST" --> VS
    Msg --> ZC
    ZC -- "OAuth token → /chat/completions" --> CR
    CR -- "OAuth token → REST" --> VS
    Voice --> AX
    Voice --> GH
    AX -- "OAuth token → REST" --> VS
    GH -- "OAuth token → REST" --> VS

    VS -- "authenticate / list / command" --> Providers
    P1 & P2 & P3 & P4 & P5 --> VS

    VS -- "issues JWTs" --> OAuth
    VS -- "decrypt at startup" --> Crypto
    Crypto <--> Secrets
```

---

## 2. Setup Flow — Docker Mode

`setup.sh` is an interactive wizard that writes `.env`, generates secrets, and
optionally starts services via Docker Compose.

```mermaid
flowchart TD
    A([Run setup.sh]) --> B{First time\nor add provider?}

    B -- "1 — Fresh setup" --> C[Prompt: vehicle provider\ne.g. Kia Connect]
    B -- "2 — Add provider" --> C2[Prompt: which provider\nto add]
    B -- "3 — Configure channel" --> CH[Prompt: which channel\ne.g. Telegram]

    C --> D[Collect credentials\nfor chosen provider]
    C2 --> D

    D --> E[Prompt: messaging channel\ne.g. Telegram / Discord]
    E --> F[Prompt: AI mode\ncommand · anthropic · gemma]

    F --> G{AI mode = gemma?}
    G -- yes --> G2[Prompt: Ollama URL]
    G -- no --> H

    G2 --> H[Generate secrets\n• OAUTH_JWT_SECRET\n• OAUTH client IDs + secrets\n  for zeroclaw, alexa,\n  google-home, command-router]

    H --> I[configure_tesla_fleet?\nRun register_app.py\n→ PKCE browser OAuth\n→ write access token to .env]
    I --> J[Generate Fernet key\nsecrets/encryption.key]
    J --> K[Encrypt all *_ENCRYPTED\nvars in .env]
    K --> L[docker compose up -d\nvehicle-service zeroclaw\nalexa google-home …]
    L --> M[Health-check loop\nGET /health → 200]
    M --> N{business-level\nreadiness?}
    N -- yes --> O([Setup complete ✅])
    N -- no --> P[Print failure reason\nand exit 1]
```

**Key details:**

| Step | What happens |
|------|-------------|
| Provider selection | User picks from 30+ OEMs; credentials are collected interactively |
| Tesla Fleet | Launches `register_app.py` which starts a local callback server, opens the browser to `auth.tesla.com` (PKCE flow), exchanges the auth code for tokens, and writes them to `.env` |
| Secret generation | `openssl rand -hex 32` produces all tokens; bcrypt hashes written for OAuth client secrets |
| Fernet key | `python -m uniclaw.encrypt` runs as a one-shot Docker container to encrypt all credentials in-place |
| Readiness gate | `python scripts/check_readiness.py http://127.0.0.1:8100` — must see auth + vehicles before setup exits |

---

## 3. Setup Flow — Local Mode

`install-local.sh` mirrors `setup.sh` but runs bare-metal (no Docker). It also
generates management scripts in `~/uniclaw-local/bin/`.

```mermaid
flowchart TD
    A([Run install-local.sh]) --> B{Command}

    B -- "--setup\nor no flag" --> C[Create ~/uniclaw-local/\nvenv, install requirements]
    B -- "--add-provider" --> AP[Prompt for new\nprovider credentials]
    B -- "--remove-provider" --> RP[Remove provider creds\nfrom .env, restart service]

    C --> D[Same interactive prompts\nas setup.sh]
    D --> E[Upsert .env lines\nwith _upsert_env_line_local]
    E --> F[Generate Fernet key\nsecrets/encryption.key]
    F --> G[Encrypt credentials\nin .env]
    G --> H[Generate bin/ scripts\nstart · stop · status · logs · restart]
    H --> I[~/uniclaw-local/bin/start]
    I --> J[Activate venv\nStart uvicorn on 127.0.0.1:8100]
    J --> K[Wait loop: GET /health\nup to 20 retries]
    K --> L[Readiness check\nGET /readiness → all green]
    L --> M([Local setup complete ✅])

    AP --> E
    RP --> E
```

**Generated `bin/` scripts:**

| Script | Purpose |
|--------|---------|
| `bin/start` | Activates venv, decrypts env, starts uvicorn |
| `bin/stop` | Kills uvicorn PID from pidfile |
| `bin/status` | `GET /health`; `--deep` also calls `GET /readiness` |
| `bin/logs` | `tail -f` the service log |
| `bin/restart` | `stop && start` |

---

## 4. Service Startup Sequence

This sequence applies identically in both deploy modes (Docker or local). The
`entrypoint.py` wrapper decrypts secrets before uvicorn ever starts.

```mermaid
sequenceDiagram
    participant Shell as entrypoint.py
    participant Crypto as crypto.py
    participant UV as uvicorn
    participant App as main.py (FastAPI)
    participant Reg as VehicleRegistry
    participant Prov as Provider Adapters

    Shell->>Crypto: load_key(secrets/encryption.key)
    Crypto-->>Shell: key bytes
    Shell->>Shell: Read .env, decrypt *_ENCRYPTED vars
    Shell->>Shell: os.environ[PLAIN_VAR] = decrypted_value
    Shell->>UV: execv("uvicorn uniclaw.main:app …")

    UV->>App: startup event
    App->>App: Build Settings (pydantic-settings)
    App->>App: build_client_registry() → OAuth clients
    App->>App: build_channel_oauth_registry()
    App->>Reg: VehicleRegistry()
    App->>App: register providers from env vars

    loop For each configured provider
        App->>Prov: Provider.__init__(settings)
        Prov-->>Reg: registry.register_provider(id, provider)
        App->>Prov: await provider.authenticate()
        Prov-->>App: True / False / OTP pending
        alt Authenticated
            App->>Reg: await registry.discover_vehicles(provider_id)
            Reg->>Prov: provider.get_vehicles()
            Prov-->>Reg: [VehicleInfo, …]
        end
    end

    App->>App: Mount routers\n(/vehicles, /providers, /oauth,\n/channels, /health)
    App-->>UV: App ready
    UV-->>Shell: Serving on 127.0.0.1:8100
```

---

## 5. Credential Encryption / Decryption

UniClaw uses Fernet (AES-128-CBC + HMAC) symmetric encryption so that `.env`
never stores plaintext secrets at rest.

```mermaid
flowchart LR
    subgraph WriteTime["At Setup / Key Rotation"]
        E1["Plaintext credential\ne.g. KIA_PASSWORD=hunter2"]
        E2["generate_key(secrets/encryption.key)\n→ 32-byte Fernet key"]
        E3["encrypt_value(value, key)\n→ base64 ciphertext"]
        E4[".env: KIA_PASSWORD_ENCRYPTED=gAAAAA…"]
        E1 --> E3
        E2 --> E3
        E3 --> E4
    end

    subgraph ReadTime["At Service Startup (entrypoint.py)"]
        R1[".env: KIA_PASSWORD_ENCRYPTED=gAAAAA…"]
        R2["load_key(secrets/encryption.key)"]
        R3["decrypt_value(ciphertext, key)\n→ 'hunter2'"]
        R4["os.environ['KIA_PASSWORD'] = 'hunter2'\n(in-memory only — never on disk)"]
        R1 --> R3
        R2 --> R3
        R3 --> R4
    end
```

**Security properties:**

- Key lives in `secrets/encryption.key` (`chmod 600`, `chmod 700` on `secrets/`)
- Plaintext is **never written to disk** — only in the process memory space
- `python -m uniclaw.rotate_key` re-encrypts all values with a new key atomically
  (temp file + rename to prevent partial writes)

---

## 6. OAuth2 Token Issuance

Every service client (ZeroClaw, Alexa, Google Home, Command Router, Desktop)
authenticates to the Vehicle Service using Client Credentials grant. ZeroClaw
is issued read-only scopes; Command Router is the write-capable vehicle client
for command/gemma AI flows.

```mermaid
sequenceDiagram
    participant Client as Service Client\n(zeroclaw / alexa / desktop)
    participant VS as Vehicle Service\nPOST /oauth/token
    participant OA as oauth.py

    Client->>VS: POST /oauth/token\nclient_id, client_secret\ngrant_type=client_credentials
    VS->>OA: verify_client(client_id, client_secret)
    OA->>OA: bcrypt.checkpw(secret, stored_hash)
    alt Valid credentials
        OA->>OA: Build JWT payload\n{sub: client_id, scopes: […],\nexp: now+3600, iss: uniclaw}
        OA->>OA: jwt.encode(payload, OAUTH_JWT_SECRET, HS256)
        OA-->>VS: access_token + expires_in
        VS-->>Client: 200 {access_token, token_type: bearer, expires_in: 3600}
    else Invalid
        VS-->>Client: 401 Unauthorized
    end

    Note over Client,VS: All subsequent requests use\nAuthorization: Bearer <token>
```

**OAuth scopes:**

| Scope | Grants access to |
|-------|-----------------|
| `vehicles:read` | `GET /vehicles`, `GET /vehicles/{id}/status` |
| `vehicles:write` | All `POST` vehicle commands (lock, unlock, climate, charge) |
| `providers:read` | `GET /providers`, `GET /providers/{id}/auth/status` |
| `providers:write` | `POST /providers/{id}/auth/*` |

**Built-in client scope split:**

| Client | Scopes | Notes |
|--------|--------|-------|
| ZeroClaw | `vehicles:read`, `providers:read` | May read vehicle/provider state only |
| Command Router | `vehicles:read`, `vehicles:write` | Executes command/gemma writes and confirmation-token handshakes |
| Desktop | all scopes | User-facing management and provider auth |
| Alexa / Google Home | `vehicles:read`, `vehicles:write` | Voice command extensions |

OAuth2 client credentials are the only supported authentication method. There
is no static super-token — every caller exchanges its `client_id` +
`client_secret` for a scoped, short-lived JWT.

---

## 7. Provider Authentication

Each OEM provider implements `VehicleProvider(ABC)`. The auth flow varies by
provider but is always invoked through the same interface.

```mermaid
flowchart TD
    A(["POST /providers/{id}/auth/login"]) --> B["registry.get_provider(id)"]

    B --> C{provider.otp_pending?}
    C -- yes --> C2["Return 200 otp_pending=true\nwait for OTP submission"]
    C2 --> OTP["POST /providers/{id}/auth/otp\n{code: '123456'}"]
    OTP --> D

    C -- no --> D[await provider.authenticate]

    D --> E{Result}
    E -- "True (authenticated)" --> F[await registry.discover_vehicles\nprovider_id]
    E -- "False (OTP needed)" --> C2
    E -- "AuthError raised" --> G[Return 401 / 503]

    F --> H[provider.get_vehicles\n→ list[VehicleInfo]]
    H --> I[registry._vehicles map updated\nvehicle_id → provider_id]
    I --> J([Return 200 authenticated])

    subgraph TeslaFleet["Tesla Fleet API (special case)"]
        TF1[GET /providers/tesla_fleet/auth/url\n→ PKCE auth URL]
        TF2[User browser → auth.tesla.com]
        TF3[Callback → /providers/tesla_fleet/auth/callback\n?code=…&state=…]
        TF4[Exchange code for tokens\nWrite to fleet_tokens.json]
        TF1 --> TF2 --> TF3 --> TF4
    end
```

**Provider registry (30+ OEMs):**

> Audi · BMW · BYD · CUPRA · Demo · Ford · Honda · Hyundai/Kia · JLR ·
> Kia · Lucid · Mazda · Mercedes · NIO · Nissan · OnStar · Polestar · Porsche ·
> Renault · Rivian · SEAT · Škoda · Stellantis · Subaru · Tesla Fleet ·
> Tesla Personal · Toyota · Volkswagen · Volvo · XPeng

---

## 8. Vehicle Command Flow

All vehicle commands follow the same request→auth→route→provider→OEM API path.

```mermaid
sequenceDiagram
    participant Caller as Any Client\n(desktop / zeroclaw / alexa)
    participant VS as Vehicle Service
    participant Dep as deps.py (auth)
    participant CT as ConfirmationStore
    participant Reg as VehicleRegistry
    participant Prov as Provider Adapter
    participant OEM as OEM Cloud API

    Caller->>VS: POST /vehicles/{id}/intent\n{action: "lock"}
    VS->>Dep: verify_token(token)
    Dep->>Dep: jwt.decode(token, OAUTH_JWT_SECRET)\ncheck 'vehicles:write' scope
    alt Token invalid / expired
        Dep-->>VS: 401 Unauthorized
        VS-->>Caller: 401
    end
    VS->>CT: store intent(client, vehicle, action, params_hash)
    VS-->>Caller: 200 {intent_id, policy, expires_in}

    Caller->>VS: POST /vehicles/{id}/intent/{intent_id}/approve
    VS->>CT: issue single-use Confirm-Token
    VS-->>Caller: 200 {confirm_token, expires_in}

    Caller->>VS: POST /vehicles/{id}/lock\nX-Confirm-Token: <ct>
    VS->>Dep: verify_token(token) + check vehicles:write
    VS->>CT: verify CT matches client, vehicle, action, params
    alt CT missing / expired / replayed / mismatched
        CT-->>VS: reject
        VS-->>Caller: 412 Precondition Required
    end

    VS->>Reg: registry.get_provider_for_vehicle(id)
    Reg-->>VS: provider
    VS->>Prov: await provider.lock(vehicle_id)
    Prov->>OEM: OEM-specific HTTPS request\n(with OEM session/token)
    OEM-->>Prov: 200 / action queued
    Prov-->>VS: {"status": "ok"}
    VS-->>Caller: 200 {"status": "ok"}
```

**Available commands and their rate limits:**

| Endpoint | Method | Rate limit | Scope |
|----------|--------|-----------|-------|
| `/vehicles` | GET | 30/min | `vehicles:read` |
| `/vehicles/{id}/status` | GET | 30/min | `vehicles:read` |
| `/vehicles/{id}/intent` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/intent/{intent_id}/approve` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/lock` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/unlock` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/climate/start` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/climate/stop` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/charge/start` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/charge/stop` | POST | 10/min | `vehicles:write` |
| `/vehicles/{id}/refresh` | POST | 10/min | `vehicles:write` |

---

## 9. ZeroClaw Messaging Channel Flow

ZeroClaw is a Rust AI agent that bridges messaging channels (Telegram, WhatsApp,
Slack, Discord, etc.) to the Vehicle Service.

```mermaid
flowchart TD
    User(["👤 User message\ne.g. 'lock my car'"])
    User --> Ch["Messaging channel\n(Telegram · WhatsApp · Slack · …)"]

    Ch --> ZC["ZeroClaw (Rust)\nport 3000"]

    ZC --> Auth["Acquire OAuth token\nPOST vehicle-service:8100/oauth/token"]
    Auth --> ZC

    ZC --> Mode{AI_MODE}

    Mode -- "command\n(default)" --> CR["Command Router\nport 8200"]
    Mode -- "anthropic / openai\n/ google" --> LLM["Cloud LLM API\n(Claude / GPT-4 / Gemini)"]
    Mode -- "gemma (local)" --> OL["Ollama\nport 11434"]

    CR --> Parse["router.py: deterministic\ntext → command mapping\n1=status · 2=lock · 3=unlock\n4=climate on · 5=climate off\n6=charge start · 7=charge stop"]
    LLM --> TC["Tool calls\n(http_request tool)"]
    OL --> TC

    Parse --> VSCall["Vehicle Service REST\nwith OAuth token"]
    TC --> VSCall

    VSCall --> VS["Vehicle Service\nport 8100"]
    VS --> OEM["OEM Cloud API"]
    OEM --> VS
    VS --> VSCall
    VSCall --> ZC2["Format response\nfor channel"]
    ZC2 --> Ch2["Reply to user\nin channel"]
```

**Command Router modes:**

| Mode | How it works |
|------|-------------|
| `command` | Pure string matching — no AI. Maps numbered replies and keywords to REST calls. Deterministic, private, offline-capable. Writes are executed by Command Router with its own OAuth client and confirmation tokens. |
| `anthropic` | Claude LLM with `http_request` tool. Understands natural language, handles multi-vehicle selection. |
| `openai` | GPT-4 / GPT-4o with `http_request` tool. |
| `google` | Gemini with `http_request` tool. |
| `gemma` | Routes through Ollama (local inference). Command Router strips JSON Schema union types that Ollama cannot parse and keeps vehicle writes inside the router-owned OAuth client. |

**ZeroClaw channel config files** (`zeroclaw/config.<channel>.toml.tmpl`):
Telegram, WhatsApp (personal + Business API), Discord, Slack, Mattermost,
Matrix, IRC, Webhook, Email, Lark.

---

## 10. Desktop App Flow

The Tauri/React desktop app provides a local GUI for setup, live status, and
issuing commands directly without a messaging channel.

```mermaid
flowchart TD
    Open(["Launch desktop app\n(macOS / Windows / Linux)"])
    Open --> Init["App.tsx: on mount\nrefreshFromStoredCredentials()"]

    Init --> Store{Tauri store\nhas saved creds?}

    Store -- no --> Wizard["SetupWizard\n6 steps"]
    Store -- yes --> Token["acquire_oauth_token\nTauri command → Rust"]

    Wizard --> WZ1["① Deploy mode\ndocker or local"]
    WZ1 --> WZ2["② Docker / Local config\n(docker: check Docker running)\n(local: pick install dir)"]
    WZ2 --> WZ3["③ Vehicle provider\nselect OEM + enter credentials"]
    WZ3 --> WZ4["④ Provider credentials\nfill OEM-specific fields"]
    WZ4 --> WZ5["⑤ Messaging channels\noptional Telegram · Discord · …"]
    WZ5 --> WZ6["⑥ Review + finish\nrun setup.sh / install-local.sh"]

    WZ6 --> SaveCreds["Save OAuth client_id + secret\nto Tauri encrypted store"]
    SaveCreds --> Token

    Token --> VS["POST vehicle-service:8100/oauth/token\n(Rust reqwest, timeout 10s)"]
    VS --> JWT["JWT access_token\nexpires in 3600s"]

    JWT --> Dashboard["Dashboard.tsx\nlive vehicle status tiles"]
    Dashboard --> Poll["Poll GET /vehicles/{id}/status\nevery 60s"]
    Dashboard --> Cmd["User clicks action\nLock · Unlock · Climate · Charge"]
    Cmd --> API["api_commands.rs\nRust Tauri command → reqwest"]
    API --> VS2["POST /vehicles/{id}/lock\nAuthorization: Bearer <jwt>"]
    VS2 --> Dashboard

    subgraph DockerMode["Docker mode controls"]
        DC["docker_commands.rs\ndocker_start · docker_stop\ndocker_status · docker_restart"]
        DC --> DK["docker compose …\n(resolved via resolve_project_dir)"]
    end
```

**Tauri command modules:**

| Module | Purpose |
|--------|---------|
| `api_commands.rs` | `api_health_check`, `acquire_oauth_token` — HTTP to Vehicle Service |
| `docker_commands.rs` | `docker_start/stop/status/restart` — runs `docker compose` subprocess |
| `config_commands.rs` | `resolve_project_dir` — finds repo root for Docker commands |
| `local_commands.rs` | `local_start/stop/status` — runs `bin/` scripts for local mode |
| `tesla_oauth_commands.rs` | `parse_tesla_callback_url` — validates Tesla Fleet PKCE callback |
| `deep_link_commands.rs` | Handles `uniclaw://` deep links for OAuth callbacks |
| `ai_commands.rs` | AI model configuration for ZeroClaw |

---

## 11. Alexa / Google Home Extension Flow

Voice extensions are separate FastAPI apps that translate ASK/SMAPI (Alexa) or
Actions SDK (Google Home) requests into Vehicle Service REST calls.

```mermaid
sequenceDiagram
    participant User as 👤 User
    participant Voice as Voice Platform\n(Amazon / Google)
    participant Ext as Extension\n(FastAPI port 8443/8080)
    participant VS as Vehicle Service\nport 8100

    User->>Voice: "Alexa, ask UniClaw to lock my car"
    Voice->>Ext: POST /\nJSON intent payload
    Ext->>Ext: Verify request signature\n(Alexa cert chain / Google HMAC)
    Ext->>VS: POST /oauth/token\nclient_id, client_secret
    VS-->>Ext: JWT access_token
    Ext->>VS: POST /vehicles/{id}/lock\nAuthorization: Bearer <token>
    VS-->>Ext: {"status": "ok"}
    Ext-->>Voice: SSML response\n"Your car has been locked."
    Voice-->>User: (spoken) "Your car has been locked."
```

**Extension details:**

| Extension | Port | Auth verification |
|-----------|------|------------------|
| Alexa | 8443 (HTTPS) | Amazon certificate chain + timestamp check |
| Google Home | 8080 | HMAC signature on request body |

Both extensions acquire OAuth tokens per-request (1-hour TTL, cached in memory).

---

## 12. Readiness & Health Check Flow

UniClaw exposes two probes. `/health` is a shallow liveness check; `/readiness`
is a deep business-level check that auto-discovers all applicable validators.

```mermaid
flowchart TD
    A(["GET /health"]) --> B["Return 200\n{status: ok}"]

    C(["GET /readiness"]) --> D["run_readiness_checks\nreadiness.py"]

    D --> E["get_all_validators()\n= VehicleProviderReadinessCheck\n+ auto-discovered channel validators"]

    subgraph AutoDiscover["Auto-discovery (channels/__init__.py)"]
        AD1["Scan validators/channels/*.py"]
        AD2["Import ReadinessCheck subclasses"]
        AD3["Filter: is_applicable(env)"]
        AD1 --> AD2 --> AD3
    end

    E --> AutoDiscover

    AutoDiscover --> F["For each applicable validator\nvalidator.check(env)"]

    F --> G{All passed?}

    G -- yes --> H["200\n{status: ready,\npassed: true,\nchecks: […]}"]
    G -- no --> I["503\n{status: not-ready,\npassed: false,\nchecks: [{name, passed, error}]}"]

    subgraph Validators["Built-in validators"]
        V1["VehicleProviderReadinessCheck\n• At least one provider authenticated\n• At least one vehicle discovered"]
        V2["TelegramReadinessCheck\n• ENABLE_TELEGRAM=true\n• Bot token → getMe succeeds"]
        V3["DiscordReadinessCheck\n• ENABLE_DISCORD=true\n• Bot token → /users/@me succeeds"]
        V4["SlackReadinessCheck\n• ENABLE_SLACK=true\n• Bot token → auth.test succeeds"]
        VN["… one file per channel"]
    end
```

**Adding a new channel validator:**
Drop a file at `src/uniclaw/validators/channels/<slug>.py` that exports a
`ReadinessCheck` subclass. It is auto-discovered — no registry edit required.

---

## 13. Key Rotation Flow

When a Fernet key is compromised or reaches its rotation schedule, all encrypted
values can be re-keyed atomically without service downtime.

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Rot as rotate_key.py
    participant Env as .env file
    participant Key as secrets/encryption.key

    Op->>Rot: python -m uniclaw.rotate_key
    Rot->>Key: load_key() → old_key
    Rot->>Rot: Fernet.generate_key() → new_key
    Rot->>Env: Read all lines
    loop For each *_ENCRYPTED var
        Rot->>Rot: decrypt_value(ciphertext, old_key)
        Rot->>Rot: encrypt_value(plaintext, new_key)
        Rot->>Rot: Replace line in memory
    end
    Rot->>Env: Atomic write (tmp → rename)\nall vars re-encrypted with new_key
    Rot->>Key: Atomic write (tmp → rename)\nnew_key replaces old_key
    Rot-->>Op: Rotated N values
    Op->>Op: Restart services so\nentrypoint.py picks up new key
```

**Why atomic writes?** A crash between writing `.env` and writing the key would
leave the file pair inconsistent. Both writes use `tempfile.mkstemp` + `os.replace`
so the on-disk state is always either fully old or fully new.
