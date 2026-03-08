# Google Home Extension — Architecture

## System Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│                          YOUR NETWORK                                    │
│                                                                          │
│  ┌──────────────┐    ┌──────────────────┐    ┌───────────────────────┐   │
│  │  Google Home  │    │  Cloudflare       │    │  Docker Host          │   │
│  │  / Nest       │    │  Tunnel           │    │  (127.0.0.1 only)     │   │
│  │  Device       │    │  (cloudflared)     │    │                       │   │
│  └──────┬───────┘    └────────┬──────────┘    │  ┌─────────────────┐  │   │
│         │                     │               │  │ google-home     │  │   │
│         │                     │ HTTP          │  │ :8444           │  │   │
│         │                     └──────────────►│  │                 │  │   │
│         │                                     │  │  FastAPI +      │  │   │
│         │                                     │  │  Smart Home API │  │   │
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
│  Google Home     │                              │  Vehicle OEM API │
│  Cloud           │                              │  (Kia, Tesla,    │
│                  │──── HTTPS ──────────────────► │   Ford, etc.)    │
│  OAuth2 token    │   via Cloudflare Tunnel      └──────────────────┘
│  verification    │
└──────────────────┘
```

## Request Flow — SYNC (Device Discovery)

```
┌──────────┐     ┌───────────┐     ┌────────────┐     ┌─────────────┐     ┌─────────────┐
│  Google  │     │  Google   │     │ Cloudflare │     │ Google Home │     │ Vehicle API │
│  Home    │     │  Cloud    │     │ Tunnel     │     │ :8444       │     │ :8100       │
│  App     │     │           │     │            │     │             │     │             │
└────┬─────┘     └─────┬─────┘     └──────┬─────┘     └──────┬──────┘     └──────┬──────┘
     │                 │                   │                  │                   │
     │ "Sync my        │                   │                  │                   │
     │  devices"       │                   │                  │                   │
     │ ───────────────>│                   │                  │                   │
     │                 │                   │                  │                   │
     │                 │  POST /fulfillment│                  │                   │
     │                 │  intent: SYNC     │                  │                   │
     │                 │  (Bearer token)   │                  │                   │
     │                 │ ─────────────────>│                  │                   │
     │                 │                   │                  │                   │
     │                 │                   │  HTTP forward    │                   │
     │                 │                   │ ────────────────>│                   │
     │                 │                   │                  │                   │
     │                 │                   │                  │ 1. Verify Bearer  │
     │                 │                   │                  │    (hmac.compare  │
     │                 │                   │                  │     _digest)      │
     │                 │                   │                  │                   │
     │                 │                   │                  │ GET /vehicles     │
     │                 │                   │                  │ ─────────────────>│
     │                 │                   │                  │                   │
     │                 │                   │                  │  Vehicle list     │
     │                 │                   │                  │ <─────────────────│
     │                 │                   │                  │                   │
     │                 │                   │                  │ 2. Map vehicles   │
     │                 │                   │                  │    to Smart Home  │
     │                 │                   │                  │    devices with   │
     │                 │                   │                  │    traits         │
     │                 │                   │                  │                   │
     │                 │                   │  SYNC response   │                   │
     │                 │                   │  (device list)   │                   │
     │                 │                   │ <────────────────│                   │
     │                 │                   │                  │                   │
     │                 │  SYNC response    │                  │                   │
     │                 │ <─────────────────│                  │                   │
     │                 │                   │                  │                   │
     │ Devices synced  │                   │                  │                   │
     │ <───────────────│                   │                  │                   │
```

## Request Flow — EXECUTE (Vehicle Command)

```
┌──────────┐     ┌───────────┐     ┌─────────────┐     ┌─────────────┐     ┌──────────┐
│  User    │     │  Google   │     │ Google Home │     │ Vehicle API │     │ Provider │
│  Voice   │     │  Cloud    │     │ :8444       │     │ :8100       │     │ (OEM)    │
└────┬─────┘     └─────┬─────┘     └──────┬──────┘     └──────┬──────┘     └────┬─────┘
     │                 │                   │                   │                  │
     │ "Hey Google,    │                   │                   │                  │
     │  lock my car"   │                   │                   │                  │
     │ ───────────────>│                   │                   │                  │
     │                 │                   │                   │                  │
     │                 │  EXECUTE intent   │                   │                  │
     │                 │  LockUnlock       │                   │                  │
     │                 │  {lock: true}     │                   │                  │
     │                 │ ─────────────────>│                   │                  │
     │                 │                   │                   │                  │
     │                 │                   │  POST /vehicles/  │                  │
     │                 │                   │    {id}/lock      │                  │
     │                 │                   │ ─────────────────>│                  │
     │                 │                   │                   │                  │
     │                 │                   │                   │  Lock command    │
     │                 │                   │                   │ ────────────────>│
     │                 │                   │                   │                  │
     │                 │                   │                   │  Success         │
     │                 │                   │                   │ <────────────────│
     │                 │                   │                   │                  │
     │                 │                   │  {isLocked: true} │                  │
     │                 │                   │ <─────────────────│                  │
     │                 │                   │                   │                  │
     │                 │  SUCCESS          │                   │                  │
     │                 │ <─────────────────│                   │                  │
     │                 │                   │                   │                  │
     │ "OK, I've       │                   │                   │                  │
     │  locked the car"│                   │                   │                  │
     │ <───────────────│                   │                   │                  │
```

## Component Detail

```
┌─────────────────────────────────────────────────────────────┐
│                Google Home Action Container                   │
│                (uniclaw-google-home)                        │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  main.py — FastAPI Application                         │  │
│  │                                                        │  │
│  │  POST /fulfillment ──► _verify_google_token()          │  │
│  │                        (hmac.compare_digest)           │  │
│  │                              │                         │  │
│  │                              ▼                         │  │
│  │                     _handle_fulfillment()              │  │
│  │                              │                         │  │
│  │              ┌───────────────┼───────────────┐         │  │
│  │              ▼               ▼               ▼         │  │
│  │        SYNC intent    QUERY intent    EXECUTE intent   │  │
│  │              │               │               │         │  │
│  │              ▼               ▼               ▼         │  │
│  │  ┌────────────────────────────────────────────────┐   │  │
│  │  │  traits.py — Smart Home Trait Handlers          │   │  │
│  │  │                                                 │   │  │
│  │  │  vehicle_to_device()                            │   │  │
│  │  │    Maps vehicle ──► Google Home device with:    │   │  │
│  │  │    • LockUnlock    (door locks)                 │   │  │
│  │  │    • OnOff         (climate on/off)             │   │  │
│  │  │    • TemperatureSetting (climate temp)          │   │  │
│  │  │    • EnergyStorage (battery + charging)         │   │  │
│  │  │                                                 │   │  │
│  │  │  handle_query()                                 │   │  │
│  │  │    Fetches vehicle status ──► trait states       │   │  │
│  │  │                                                 │   │  │
│  │  │  handle_execute()                               │   │  │
│  │  │    LockUnlock ──► lock() / unlock()             │   │  │
│  │  │    OnOff ──► start_climate() / stop_climate()   │   │  │
│  │  │    ThermostatSetpoint ──► start_climate(temp)   │   │  │
│  │  │    ThermostatSetMode ──► start/stop climate     │   │  │
│  │  │    Charge ──► start_charge() / stop_charge()    │   │  │
│  │  └──────────────────────┬──────────────────────────┘   │  │
│  │                         │                              │  │
│  │                         ▼                              │  │
│  │  ┌─────────────────────────────────────────────────┐   │  │
│  │  │  vehicle_api.py — Async HTTP Client (aiohttp)   │   │  │
│  │  │                                                  │   │  │
│  │  │  • Bearer token auth (VEHICLE_API_TOKEN)         │   │  │
│  │  │  • Vehicle ID regex validation                   │   │  │
│  │  │  • 30s request timeout                           │   │  │
│  │  │  • URL scheme validation at startup              │   │  │
│  │  └──────────────────────┬──────────────────────────┘   │  │
│  │                         │                              │  │
│  │                         ▼                              │  │
│  │  ┌─────────────────────────────────────────────────┐   │  │
│  │  │  responses.py — Google Smart Home Responses      │   │  │
│  │  │                                                  │   │  │
│  │  │  sync_response()       query_response()          │   │  │
│  │  │  execute_response()    disconnect_response()     │   │  │
│  │  │  error_response()                                │   │  │
│  │  └─────────────────────────────────────────────────┘   │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                              │
│  GET /health ──► {"status": "ok"}                            │
│  POST /fulfillment/dev ──► (DEV_MODE only, no auth)          │
│                                                              │
│  slowapi rate limiter: 30 req/min per IP                     │
│  User: ghome (non-root)                                      │
│  Memory limit: 256 MB                                        │
└─────────────────────────────────────────────────────────────┘
```

## Smart Home Intent Mapping

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     Google Smart Home Intents                            │
│                                                                          │
│  ┌──────────┐    ┌──────────────────────────────────────────────────┐   │
│  │  SYNC    │───►│  Return all vehicles as Smart Home devices       │   │
│  │          │    │  Each vehicle gets: LockUnlock, OnOff,           │   │
│  │          │    │  TemperatureSetting, EnergyStorage traits        │   │
│  └──────────┘    └──────────────────────────────────────────────────┘   │
│                                                                          │
│  ┌──────────┐    ┌──────────────────────────────────────────────────┐   │
│  │  QUERY   │───►│  Fetch vehicle status and return trait states:   │   │
│  │          │    │  • isLocked (from doors_locked)                  │   │
│  │          │    │  • capacityRemaining (from battery_percent)      │   │
│  │          │    │  • isCharging, isPluggedIn                       │   │
│  │          │    │  • thermostatMode, on (from climate_on)          │   │
│  │          │    │  • thermostatTemperatureSetpoint (°F → °C)       │   │
│  └──────────┘    └──────────────────────────────────────────────────┘   │
│                                                                          │
│  ┌──────────┐    ┌──────────────────────────────────────────────────┐   │
│  │  EXECUTE │───►│  Run commands on vehicles:                       │   │
│  │          │    │                                                   │   │
│  │          │    │  "Lock my car"                                    │   │
│  │          │    │    └─► LockUnlock {lock: true} ──► POST /lock    │   │
│  │          │    │                                                   │   │
│  │          │    │  "Turn on the car"                                │   │
│  │          │    │    └─► OnOff {on: true} ──► POST /climate/start  │   │
│  │          │    │                                                   │   │
│  │          │    │  "Set car to 72 degrees"                          │   │
│  │          │    │    └─► ThermostatSetpoint {22°C}                  │   │
│  │          │    │        ──► POST /climate/start {temp: 72}         │   │
│  │          │    │                                                   │   │
│  │          │    │  "Start charging"                                 │   │
│  │          │    │    └─► Charge {charge: true}                      │   │
│  │          │    │        ──► POST /charge/start                     │   │
│  └──────────┘    └──────────────────────────────────────────────────┘   │
│                                                                          │
│  ┌──────────┐    ┌──────────────────────────────────────────────────┐   │
│  │DISCONNECT│───►│  Acknowledge — no cleanup needed                 │   │
│  └──────────┘    └──────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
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
            │ OAuth2 Bearer    │  Layer 2: GOOGLE_HOME_TOKEN verified via
            │ Token Check      │           hmac.compare_digest()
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

## Temperature Conversion

```
Google Smart Home uses Celsius internally.
Vehicle API uses Fahrenheit.

  QUERY (read):   Vehicle API (°F) ──► _f_to_c() ──► Google Home (°C)
  EXECUTE (write): Google Home (°C) ──► temp_f = int(°C × 9/5 + 32) ──► Vehicle API (°F)

  Example: "Set car to 72°F"
    Google sends: thermostatTemperatureSetpoint = 22.2°C
    Extension converts: int(22.2 × 9/5 + 32) = 72°F
    Vehicle API receives: POST /climate/start {"temp": 72}
```
