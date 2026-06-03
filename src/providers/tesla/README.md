# Tesla Provider

Control Tesla vehicles (and Powerwalls / energy sites) via the official **Tesla Fleet API** or via the personal-account TeslaPy path.

---

## Table of Contents

1. [Authentication Overview](#authentication-overview)
2. [Fleet API Setup (Step-by-Step)](#fleet-api-setup-step-by-step)
   - [Tesla Developer Portal — What to Fill In](#tesla-developer-portal--what-to-fill-in)
   - [Values to Copy Back into UniClaw](#values-to-copy-back-into-uniclaw)
   - [One-Time App Registration](#one-time-app-registration)
   - [User Authorization Flow](#user-authorization-flow)
3. [Personal Account (TeslaPy)](#personal-account-teslapy)
4. [Environment Variables Reference](#environment-variables-reference)
5. [Supported Commands](#supported-commands)
6. [OAuth2 / Token Lifecycle](#oauth2--token-lifecycle)
7. [Rate Limits](#rate-limits)
8. [Troubleshooting](#troubleshooting)

---

## Authentication Overview

| Path | Account type | Approval required | Best for |
|------|-------------|-------------------|----------|
| **Fleet API** (official) | Business / commercial | Yes — Tesla reviews applications (1–2 weeks) | Production deployments, fleets |
| **TeslaPy** (personal) | Personal Tesla account | No | Individual car owners, home Powerwall |

UniClaw supports both simultaneously. The Fleet API path is gated behind
`TESLA_CLIENT_ID` + `TESLA_CLIENT_SECRET`; TeslaPy is gated behind
`TESLA_USERNAME` + `TESLA_PASSWORD`. Both can be present at once.

---

## Fleet API Setup (Step-by-Step)

### Prerequisites

- A Tesla account with **Business** or **Commercial** tier access.
  Personal accounts are typically rejected during app review.
- A **publicly reachable domain** you control (e.g. `myuniclaw.example.com`).
  Tesla does **not** accept `localhost`, `127.0.0.1`, or `*.local` as partner domains.
  For local testing you can use a subdomain pointed at your home IP, or a
  service like Cloudflare Tunnel / ngrok to expose a stable public hostname.

---

### Tesla Developer Portal — What to Fill In

Visit **https://developer.tesla.com/en_US/dashboard** and create a new application.
The table below shows every field and exactly what value UniClaw expects.

| Portal field | What to enter | Notes |
|---|---|---|
| **Application Name** | Any name (e.g. `UniClaw Home`) | Displayed on the Tesla sign-in consent screen |
| **Application Description** | Brief description of your use case | Reviewed by Tesla; be specific |
| **Purpose** | `Personal Use` or `Fleet Management` | Must match your account type |
| **Company Name** | Your name or organisation | Required for business accounts |
| **Company URL** | Your public website | Must be reachable |
| **Allowed Origins** | `https://<your-domain>` | **Must exactly match** `TESLA_FLEET_DOMAIN` in `.env`. No trailing slash. No path. |
| **Redirect URIs** | `http://localhost:8085/callback` | UniClaw's Tauri webview intercepts navigation to this URI. Add it exactly as shown. |
| **Scopes** | Select all that apply (see below) | UniClaw requests all scopes listed; only grant ones you need |

**Scopes to enable on the portal:**

| Scope | Purpose |
|-------|---------|
| `openid` | Required for OIDC id_token |
| `offline_access` | Enables refresh tokens (required for persistent sessions) |
| `email` | Read user email address |
| `vehicle_device_data` | Read vehicle telemetry, state, location |
| `vehicle_cmds` | Send commands (lock, unlock, climate, etc.) |
| `vehicle_charging_cmds` | Start / stop charging |
| `vehicle_location` | Read GPS location |
| `energy_device_data` | Read Powerwall / solar status |
| `energy_cmds` | Control Powerwall (charge mode, reserve level) |
| `user_data` | Read basic profile |

> If you do not own a Powerwall you can omit `energy_device_data` and `energy_cmds`.

---

### Values to Copy Back into UniClaw

After creating the application you will see a **Client ID** and, once approved,
a **Client Secret**. Copy these into your `.env`:

```dotenv
# ── Tesla Fleet API ─────────────────────────────────────────────────────────
TESLA_CLIENT_ID=your-client-id-from-developer.tesla.com
TESLA_CLIENT_SECRET=your-client-secret-from-developer.tesla.com

# Region of the Fleet API endpoint your vehicles are registered in.
# NA = North America (default), EU = Europe, CN = China
TESLA_FLEET_REGION=NA

# The domain you entered in "Allowed Origins" on developer.tesla.com.
# Must be a real public domain — no scheme, no trailing slash.
TESLA_FLEET_DOMAIN=myuniclaw.example.com
```

The access token and refresh token are written automatically by UniClaw after
the OAuth2 flow completes. You do **not** need to fill them in manually:

```dotenv
# Written automatically by UniClaw after the OAuth2 flow — do not edit manually.
TESLA_ACCESS_TOKEN=
TESLA_REFRESH_TOKEN=
```

---

### One-Time App Registration

Tesla requires every `client_id` to be registered against the Fleet API region
before user tokens can call Fleet API endpoints. This is a one-time partner-level
operation. UniClaw provides two ways to do it:

#### Option A — via the Desktop Setup Wizard (recommended)

1. Open the UniClaw desktop app.
2. Go to **Settings → Providers → Tesla Fleet API**.
3. Fill in Client ID, Client Secret, region and domain.
4. Click **Register App** — UniClaw calls `POST /providers/tesla_fleet/auth/register`
   on your behalf and shows the result.

#### Option B — via the CLI helper script

```bash
# Edit the constants at the top of the script first:
#   CLIENT_ID, CLIENT_SECRET, DOMAIN, FLEET_BASE
python3 register_app.py
```

Expected output:
```
Step 1/2 — Fetching partner token (client_credentials)...
  Partner token obtained: eyJhbGci...
Step 2/2 — Registering app with domain "myuniclaw.example.com"...
  HTTP 200
  Response: { ... }
Registration successful.
```

Re-running is safe — Tesla returns 200 if the app is already registered.

#### Option C — via the REST API directly

```bash
# Obtain a short-lived bearer token via OAuth2 client credentials first:
#   ACCESS_TOKEN=$(curl -s -X POST http://localhost:8100/oauth/token \
#     -d grant_type=client_credentials -d client_id=zeroclaw \
#     -d client_secret=$OAUTH_ZEROCLAW_CLIENT_SECRET \
#     -d 'scope=providers:read providers:write' | jq -r .access_token)
curl -s -X POST http://localhost:8100/providers/tesla_fleet/auth/register \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

---

### User Authorization Flow

After app registration, users must authorize UniClaw to access their Tesla
account. This is a standard OAuth2 authorization_code flow with PKCE (S256).

**Full sequence:**

```
Desktop App                          Vehicle API                         Tesla SSO
    │                                     │                                   │
    │  GET /providers/tesla_fleet/        │                                   │
    │      auth/oauth/url                 │                                   │
    │────────────────────────────────────>│                                   │
    │                                     │  generates state + PKCE verifier  │
    │  { authorization_url, state }       │                                   │
    │<────────────────────────────────────│                                   │
    │                                     │                                   │
    │  open webview → authorization_url   │                                   │
    │─────────────────────────────────────┼──────────────────────────────────>│
    │                                     │                                   │
    │          user signs in & consents   │                                   │
    │<─────────────────────────────────── │ redirect → localhost:8085/callback│
    │                                     │                                   │
    │  (Tauri intercepts navigation)      │                                   │
    │  POST /providers/tesla_fleet/       │                                   │
    │      auth/oauth/callback            │                                   │
    │      { callback_url }               │                                   │
    │────────────────────────────────────>│                                   │
    │                                     │  verifies state (CSRF check)      │
    │                                     │  exchanges code + verifier        │
    │                                     │──────────────────────────────────>│
    │                                     │  { access_token, refresh_token }  │
    │                                     │<──────────────────────────────────│
    │                                     │  stores tokens in .env            │
    │                                     │  registers TeslaProvider          │
    │                                     │  discovers vehicles               │
    │  { status: "authenticated" }        │                                   │
    │<────────────────────────────────────│                                   │
```

**Via the Desktop UI:**
1. In the Setup Wizard, complete the Tesla Fleet API step.
2. Click **Connect with Tesla** — a sign-in window opens.
3. Sign in with your Tesla account and approve the requested scopes.
4. The window closes automatically and UniClaw stores your tokens.

**Via the API:**
```bash
# 1. Get the authorization URL
curl -s http://localhost:8100/providers/tesla_fleet/auth/oauth/url \
  -H "Authorization: Bearer $ACCESS_TOKEN"
# Returns: { "authorization_url": "https://auth.tesla.com/oauth2/v3/authorize?...", ... }

# 2. Open the URL in a browser
# 3. After consent, Tesla redirects to http://localhost:8085/callback?code=...&state=...
# 4. Post the full callback URL back:
curl -s -X POST http://localhost:8100/providers/tesla_fleet/auth/oauth/callback \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"callback_url": "http://localhost:8085/callback?code=AUTH_CODE&state=STATE"}'
```

---

## Personal Account (TeslaPy)

For personal Tesla accounts where Fleet API approval has not been granted,
UniClaw falls back to the `teslapy` library (reverse-engineered API).

**Configuration:**
```dotenv
TESLA_USERNAME=your-tesla-email@example.com
TESLA_PASSWORD=your-tesla-password
```

**Limitations vs Fleet API:**
- Unofficial — may break when Tesla updates their backend
- Token cache stored at `~/.teslapy/<email>.json`; requires initial browser
  login to seed the cache when running outside Docker
- Powerwall data is read-only (no control commands)

Both paths can coexist: if `TESLA_CLIENT_ID` is set the Fleet API provider
(`tesla_fleet`) is registered; if `TESLA_USERNAME` is set the personal provider
(`tesla_personal`) is registered. Vehicles from both appear under `/vehicles`.

---

## Environment Variables Reference

| Variable | Required | Description |
|----------|----------|-------------|
| `TESLA_CLIENT_ID` | Fleet API | OAuth2 Client ID from developer.tesla.com |
| `TESLA_CLIENT_SECRET` | Fleet API | OAuth2 Client Secret from developer.tesla.com |
| `TESLA_FLEET_REGION` | Fleet API | `NA` (default), `EU`, or `CN` |
| `TESLA_FLEET_DOMAIN` | Fleet API | Public domain registered as Allowed Origin |
| `TESLA_ACCESS_TOKEN` | Auto-written | Fleet API OAuth2 access token (set by OAuth flow) |
| `TESLA_REFRESH_TOKEN` | Auto-written | Fleet API refresh token (set by OAuth flow) |
| `TESLA_USERNAME` | TeslaPy | Personal Tesla account email |
| `TESLA_PASSWORD` | TeslaPy | Personal Tesla account password |

All values can be encrypted with the UniClaw Fernet CLI:
```bash
python3 -m uniclaw.encrypt
```
The CLI writes `TESLA_CLIENT_ID_ENCRYPTED=...` equivalents to `.env`.

---

## Supported Commands

| Command | Fleet API | TeslaPy |
|---------|-----------|---------|
| Get vehicle status | ✓ | ✓ |
| Get location | ✓ | ✓ |
| Lock / Unlock | ✓ | ✓ |
| Start / Stop climate | ✓ | ✓ |
| Start / Stop charging | ✓ | ✓ |
| Get Powerwall status | ✓ (energy_device_data) | ✓ (read-only) |
| Control Powerwall | ✓ (energy_cmds) | ✗ |
| Get energy history (solar/battery) | ✓ | ✗ |
| Wake vehicle | ✓ | ✓ |

---

## OAuth2 / Token Lifecycle

Tesla access tokens expire. UniClaw handles refresh automatically:

1. On each vehicle command, the adapter checks token validity.
2. If expired (or within 60 seconds of expiry), it calls `POST /oauth2/v3/token`
   with `grant_type=refresh_token`.
3. Both the new `access_token` and the new `refresh_token` are written back to
   `.env` (Tesla rotates refresh tokens on every use).
4. If the refresh itself fails (revoked token), the provider transitions to
   `authenticated=False` and the API returns `401` — re-run the OAuth flow.

**Token endpoints:**

| Operation | Endpoint |
|-----------|----------|
| Partner token (client_credentials) | `POST https://auth.tesla.com/oauth2/v3/token` |
| User authorization | `GET https://auth.tesla.com/oauth2/v3/authorize` |
| Code exchange | `POST https://auth.tesla.com/oauth2/v3/token` |
| Token refresh | `POST https://auth.tesla.com/oauth2/v3/token` |

**Fleet API base URLs by region:**

| Region | Base URL |
|--------|----------|
| North America (`NA`) | `https://fleet-api.prd.na.vn.cloud.tesla.com` |
| Europe (`EU`) | `https://fleet-api.prd.eu.vn.cloud.tesla.com` |
| China (`CN`) | `https://fleet-api.prd.cn.vn.cloud.tesla.com` |

---

## Rate Limits

| Endpoint type | Tesla limit | UniClaw behaviour |
|---------------|-------------|---------------------|
| Read endpoints | 30 req/min | slowapi enforces 30/min on `/vehicles` |
| Vehicle commands | 10 req/min | slowapi enforces 10/min on write endpoints |
| Partner token | ~1 req/hour recommended | Cached per-request; not persisted |

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| `TESLA_CLIENT_ID and TESLA_CLIENT_SECRET must be set` | Missing env vars | Add to `.env` and restart |
| `Tesla Fleet API does not accept 'localhost' as a partner domain` | `TESLA_FLEET_DOMAIN` is localhost | Register a real public domain on developer.tesla.com |
| `Fleet API registration failed: 401` | Client secret wrong or expired | Regenerate on developer.tesla.com |
| `OAuth state mismatch — possible CSRF` | Browser session stale | Restart the OAuth flow from the beginning |
| `Token exchange failed: 400` | `redirect_uri` mismatch | Ensure `http://localhost:8085/callback` is in Redirect URIs on the portal |
| `No vehicles returned after auth` | Scopes too narrow | Confirm `vehicle_device_data` is checked on the portal |
| Powerwall missing from `/vehicles` | `energy_device_data` scope not granted | Re-authorize with the energy scopes enabled |
| Personal-path token cache missing | First-time TeslaPy auth needed | Run `python3 -m teslapy <email>` once to seed the cache |
3. **Real-time updates** - WebSocket support for live data
4. **Expanded Powerwall controls** - backup reserve / operation mode commands

## Troubleshooting

### "Tesla authentication failed"
- Verify `TESLA_ACCESS_TOKEN` is correct
- Check token hasn't expired
- Ensure Fleet API access is approved

### "Rate limit exceeded"
- UniClaw backs off automatically
- Reduce frequency of commands
- Check other applications accessing the same token

### Token not working
- Personal Tesla account? (Not supported by Fleet API)
- Expired token? (Need to refresh via OAuth2 flow)
- Different region? (Token region-locked sometimes)

## References

- [Tesla Fleet API Documentation](https://developer.tesla.com/)
- [python-tesla-fleet-api](https://github.com/Teslemetry/python-tesla-fleet-api)
- [Teslemetry](https://www.teslemetry.com/)

## Related Providers

- See [src/providers/](../) for other vehicle integrations
