# Alexa Extension — Architecture

## System Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│                          YOUR NETWORK                                    │
│                                                                          │
│  ┌──────────────┐    ┌──────────────────┐    ┌───────────────────────┐   │
│  │  Alexa Echo   │    │  Cloudflare       │    │  Docker Host          │   │
│  │  Device       │    │  Tunnel           │    │  (127.0.0.1 only)     │   │
│  │              │    │  (cloudflared)     │    │                       │   │
│  └──────┬───────┘    └────────┬──────────┘    │  ┌─────────────────┐  │   │
│         │                     │               │  │ alexa-skill     │  │   │
│         │                     │ HTTP          │  │ :8443           │  │   │
│         │                     └──────────────►│  │                 │  │   │
│         │                                     │  │  FastAPI +      │  │   │
│         │                                     │  │  ask-sdk-core   │  │   │
│         │                                     │  └────────┬────────┘  │   │
│         │                                     │           │           │   │
│         │                                     │           │ HTTP      │   │
│         │                                     │           │ Bearer    │   │
│         │                                     │           ▼           │   │
│         │                                     │  ┌─────────────────┐  │   │
│         │                                     │  │ vehicle-service │  │   │
│         │                                     │  │ :8100           │  │   │
│         │                                     │  └────────┬────────┘  │   │
│         │                                     │           │           │   │
│         │                                     └───────────┼───────────┘   │
│         │                                                 │               │
└─────────┼─────────────────────────────────────────────────┼───────────────┘
          │                                                 │
          │ HTTPS                                           │ HTTPS
          ▼                                                 ▼
┌──────────────────┐                              ┌──────────────────┐
│  Alexa Cloud     │                              │  Vehicle OEM API │
│  (Amazon)        │                              │  (Kia, Tesla,    │
│                  │──── HTTPS ──────────────────► │   Ford, etc.)    │
│  Signature       │   via Cloudflare Tunnel      └──────────────────┘
│  verification    │
└──────────────────┘
```

## Request Flow

```
┌─────────┐     ┌───────────┐     ┌────────────┐     ┌─────────────┐     ┌─────────────┐     ┌──────────┐
│  User   │     │  Alexa    │     │ Cloudflare │     │ Alexa Skill │     │ Vehicle API │     │ Provider │
│  Voice  │     │  Cloud    │     │ Tunnel     │     │ :8443       │     │ :8100       │     │ (OEM)    │
└────┬────┘     └─────┬─────┘     └──────┬─────┘     └──────┬──────┘     └──────┬──────┘     └────┬─────┘
     │                │                   │                  │                   │                  │
     │ "Alexa, ask    │                   │                  │                   │                  │
     │  UniClaw to  │                   │                  │                   │                  │
     │  check my car" │                   │                  │                   │                  │
     │ ──────────────>│                   │                  │                   │                  │
     │                │                   │                  │                   │                  │
     │                │  POST /alexa      │                  │                   │                  │
     │                │  (signed request) │                  │                   │                  │
     │                │ ─────────────────>│                  │                   │                  │
     │                │                   │                  │                   │                  │
     │                │                   │  HTTP forward    │                   │                  │
     │                │                   │ ────────────────>│                   │                  │
     │                │                   │                  │                   │                  │
     │                │                   │                  │ 1. Verify sig     │                  │
     │                │                   │                  │    (HMAC-SHA256)  │                  │
     │                │                   │                  │                   │                  │
     │                │                   │                  │ 2. Parse intent   │                  │
     │                │                   │                  │    (GetStatus)    │                  │
     │                │                   │                  │                   │                  │
     │                │                   │                  │ GET /vehicles/    │                  │
     │                │                   │                  │   {id}/status     │                  │
     │                │                   │                  │ (Bearer token)    │                  │
     │                │                   │                  │ ─────────────────>│                  │
     │                │                   │                  │                   │                  │
     │                │                   │                  │                   │  Fetch status    │
     │                │                   │                  │                   │ ────────────────>│
     │                │                   │                  │                   │                  │
     │                │                   │                  │                   │  JSON response   │
     │                │                   │                  │                   │ <────────────────│
     │                │                   │                  │                   │                  │
     │                │                   │                  │  Vehicle status   │                  │
     │                │                   │                  │ <─────────────────│                  │
     │                │                   │                  │                   │                  │
     │                │                   │                  │ 3. Build speech   │                  │
     │                │                   │                  │    response       │                  │
     │                │                   │                  │                   │                  │
     │                │                   │  Alexa response  │                   │                  │
     │                │                   │ <────────────────│                   │                  │
     │                │                   │                  │                   │                  │
     │                │  Alexa response   │                  │                   │                  │
     │                │ <─────────────────│                  │                   │                  │
     │                │                   │                  │                   │                  │
     │ "Your car is   │                   │                  │                   │                  │
     │  at 67% with   │                   │                  │                   │                  │
     │  180 miles..." │                   │                  │                   │                  │
     │ <──────────────│                   │                  │                   │                  │
     │                │                   │                  │                   │                  │
```

## Component Detail

```
┌─────────────────────────────────────────────────────────────┐
│                   Alexa Skill Container                      │
│                   (uniclaw-alexa)                          │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  main.py — FastAPI Application                         │  │
│  │                                                        │  │
│  │  POST /alexa ──► WebserviceSkillHandler                │  │
│  │                  (signature verification)              │  │
│  │                        │                               │  │
│  │                        ▼                               │  │
│  │              run_in_executor()                         │  │
│  │              (thread pool — SDK is sync)               │  │
│  │                        │                               │  │
│  │                        ▼                               │  │
│  │  ┌────────────────────────────────────────────────┐   │  │
│  │  │  intents.py — Intent Handlers                   │   │  │
│  │  │                                                 │   │  │
│  │  │  LaunchRequest ──► Welcome message              │   │  │
│  │  │  GetStatusIntent ──► vehicle_api.get_status()   │   │  │
│  │  │  LockVehicleIntent ──► vehicle_api.lock()       │   │  │
│  │  │  UnlockVehicleIntent ──► vehicle_api.unlock()   │   │  │
│  │  │  StartClimateIntent ──► vehicle_api.start_cli() │   │  │
│  │  │  StopClimateIntent ──► vehicle_api.stop_cli()   │   │  │
│  │  │  StartChargeIntent ──► vehicle_api.start_chg()  │   │  │
│  │  │  StopChargeIntent ──► vehicle_api.stop_chg()    │   │  │
│  │  │  GetLocationIntent ──► vehicle_api.get_loc()    │   │  │
│  │  │  SelectVehicleIntent ──► Session attribute      │   │  │
│  │  └──────────────────────┬──────────────────────────┘   │  │
│  │                         │                              │  │
│  │                         ▼                              │  │
│  │  ┌─────────────────────────────────────────────────┐   │  │
│  │  │  vehicle_api.py — Sync HTTP Client (requests)   │   │  │
│  │  │                                                  │   │  │
│  │  │  • Bearer token auth (VEHICLE_API_TOKEN)         │   │  │
│  │  │  • Vehicle ID regex validation                   │   │  │
│  │  │  • 30s request timeout                           │   │  │
│  │  │  • URL scheme validation at startup              │   │  │
│  │  └──────────────────────┬──────────────────────────┘   │  │
│  │                         │                              │  │
│  │                         ▼                              │  │
│  │  ┌─────────────────────────────────────────────────┐   │  │
│  │  │  speech.py — Response Templates                  │   │  │
│  │  │                                                  │   │  │
│  │  │  status_response()   location_response()         │   │  │
│  │  │  error_response()    multi_vehicle_prompt()      │   │  │
│  │  └─────────────────────────────────────────────────┘   │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                              │
│  GET /health ──► {"status": "ok"}                            │
│  POST /alexa/dev ──► (DEV_MODE only, no sig check)           │
│                                                              │
│  slowapi rate limiter: 30 req/min per IP                     │
│  User: alexa (non-root)                                      │
│  Memory limit: 256 MB                                        │
└─────────────────────────────────────────────────────────────┘
```

## Security Layers

```
                    Internet
                       │
                       ▼
            ┌──────────────────┐
            │ Cloudflare       │  Layer 1: No inbound ports
            │ Tunnel           │           Outbound-only encrypted tunnel
            └────────┬─────────┘
                     │
                     ▼
            ┌──────────────────┐
            │ Alexa SDK        │  Layer 2: HMAC-SHA256 signature verification
            │ Signature Check  │           Validates ALEXA_SKILL_ID
            └────────┬─────────┘
                     │
                     ▼
            ┌──────────────────┐
            │ Rate Limiter     │  Layer 3: 30 requests/minute per IP
            │ (slowapi)        │
            └────────┬─────────┘
                     │
                     ▼
            ┌──────────────────┐
            │ Vehicle ID       │  Layer 4: Regex validation ^[a-zA-Z0-9_-]+$
            │ Validation       │           Prevents path traversal
            └────────┬─────────┘
                     │
                     ▼
            ┌──────────────────┐
            │ Bearer Token     │  Layer 5: VEHICLE_API_TOKEN via
            │ Auth             │           hmac.compare_digest()
            └────────┬─────────┘
                     │
                     ▼
            ┌──────────────────┐
            │ Docker           │  Layer 6: Non-root user, cap_drop ALL,
            │ Hardening        │           no-new-privileges, 127.0.0.1 only
            └──────────────────┘
```

## Multi-Vehicle Session Flow

```
User: "Alexa, ask UniClaw to check my car"
                │
                ▼
        ┌───────────────┐      ┌──────────────────────────────────┐
        │ _get_active   │─────►│ Session has vehicle_id?           │
        │ _vehicle()    │      │                                   │
        └───────────────┘      │  YES ──► Use stored vehicle_id    │
                               │                                   │
                               │  NO ──► Call list_vehicles()      │
                               │         │                         │
                               │         ├─ 0 vehicles ──► Error   │
                               │         ├─ 1 vehicle ──► Auto-set │
                               │         └─ N vehicles ──► Use     │
                               │              first as default     │
                               └──────────────────────────────────┘

User: "Use my Tesla"
                │
                ▼
        ┌───────────────┐
        │ SelectVehicle │──► Fuzzy match query against
        │ IntentHandler │    vehicle name / model / provider
        └───────┬───────┘
                │
                ▼
        Session attributes updated:
          vehicle_id = "tesla_abc123"
          vehicle_name = "Model 3"
```
