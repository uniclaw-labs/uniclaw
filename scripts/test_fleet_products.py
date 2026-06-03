#!/usr/bin/env python3
"""Quick smoke-test for Tesla Fleet API product access.

Three modes (tried in order):
  1. Existing TeslaPy cache token (get_token.py output)
  2. TESLA_ACCESS_TOKEN from .env
  3. Partner token only (expected to return 0 products)

Run from the repo root:
    python scripts/test_fleet_products.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import aiohttp

FLEET_BASES = {
    "na": "https://fleet-api.prd.na.vn.cloud.tesla.com",
    "eu": "https://fleet-api.prd.eu.vn.cloud.tesla.com",
    "cn": "https://fleet-api.prd.cn.vn.cloud.tesla.cn",
}

TESLAPY_CACHE = Path(__file__).parent.parent.parent / "TeslaPy" / "cache" / "cache.json"


def load_cached_token() -> str | None:
    """Try to load a valid user token from TeslaPy cache."""
    if not TESLAPY_CACHE.exists():
        return None
    try:
        data = json.loads(TESLAPY_CACHE.read_text())
        for email, entry in data.items():
            sso = entry.get("sso", {})
            token = sso.get("access_token", "")
            exp = sso.get("expires_at", 0)
            if token and exp > time.time():
                print(f"  Using cached token for {email} (expires {time.ctime(exp)})")
                return token
    except Exception as e:
        print(f"  Could not load TeslaPy cache: {e}")
    return None


async def test_products(access_token: str, region: str, label: str) -> None:
    from tesla_fleet_api import TeslaFleetApi

    print(f"\nCalling api.products() with {label}...")
    async with aiohttp.ClientSession() as session:
        api = TeslaFleetApi(session, access_token=access_token, region=region)
        result = await api.products()

    products = result.get("response", [])
    print(f"  Products returned: {len(products)}")
    for p in products:
        energy_site_id = p.get("energy_site_id")
        if energy_site_id:
            print(
                f"  [ENERGY] site_id={energy_site_id}  type={p.get('resource_type')}  name={p.get('site_name')}"
            )
        else:
            print(f"  [CAR]    id={p.get('id')}  vin={p.get('vin')}  name={p.get('display_name')}")

    if products:
        print("\nRESULT: token can see products ✓")
    else:
        print("\nRESULT: 0 products — this token cannot access your account's devices")


async def main() -> None:
    from uniclaw.config import Settings

    settings = Settings(
        _env_file=".env",
        secrets_key_path=str(Path(__file__).parent.parent / "secrets" / "encryption.key"),
    )
    region = (settings.tesla_fleet_region or "NA").lower()
    print(f"Region: {region.upper()}")

    # Mode 1: TeslaPy cached token
    token = load_cached_token()
    if token:
        await test_products(token, region, "TeslaPy cached user token")
        return

    # Mode 2: .env TESLA_ACCESS_TOKEN
    env_token = settings.get_tesla_access_token()
    if env_token:
        print("  Using TESLA_ACCESS_TOKEN from .env")
        await test_products(env_token, region, ".env user token")
        return

    # Mode 3: partner token (expected to return 0)
    import httpx

    client_id = settings.get_tesla_client_id()
    client_secret = settings.get_tesla_client_secret()
    fleet_base = FLEET_BASES.get(region, FLEET_BASES["na"])
    print("  No user token found — falling back to partner token")
    resp = httpx.post(
        "https://auth.tesla.com/oauth2/v3/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "openid energy_device_data energy_cmds vehicle_device_data",
            "audience": fleet_base,
        },
        timeout=30,
    )
    resp.raise_for_status()
    await test_products(resp.json()["access_token"], region, "partner token (no user scopes)")


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import sys
from pathlib import Path

# Make sure src/ is on the path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import httpx

from uniclaw.config import Settings

FLEET_BASES = {
    "na": "https://fleet-api.prd.na.vn.cloud.tesla.com",
    "eu": "https://fleet-api.prd.eu.vn.cloud.tesla.com",
    "cn": "https://fleet-api.prd.cn.vn.cloud.tesla.cn",
}

SCOPE = (
    "openid vehicle_device_data vehicle_cmds vehicle_charging_cmds "
    "energy_device_data energy_cmds user_data vehicle_location"
)


async def main() -> None:
    settings = Settings(
        _env_file=".env",
        secrets_key_path=str(Path(__file__).parent.parent / "secrets" / "encryption.key"),
    )
    client_id = settings.get_tesla_client_id()
    client_secret = settings.get_tesla_client_secret()
    region = (settings.tesla_fleet_region or "NA").lower()
    fleet_base = FLEET_BASES.get(region, FLEET_BASES["na"])

    print(f"Client ID : {client_id[:8]}...")
    print(f"Region    : {region.upper()}")
    print(f"Fleet base: {fleet_base}")
    print()

    # ── Step 1: partner token via client_credentials ───────────────
    print("Step 1: requesting partner token (client_credentials)...")
    resp = httpx.post(
        "https://auth.tesla.com/oauth2/v3/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": SCOPE,
            "audience": fleet_base,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"ERROR: {resp.status_code} — {resp.text[:400]}")
        sys.exit(1)

    partner_token = resp.json()["access_token"]
    scopes_granted = resp.json().get("scope", "")
    print(f"  token    : {partner_token[:20]}...")
    print(f"  scopes   : {scopes_granted}")
    print()

    # ── Step 2: call api.products() with the partner token ─────────
    print("Step 2: calling api.products() with partner token...")
    from tesla_fleet_api import TeslaFleetApi

    async with aiohttp.ClientSession() as session:
        api = TeslaFleetApi(session, access_token=partner_token, region=region)
        result = await api.products()

    products = result.get("response", [])
    count = result.get("count", len(products))
    print(f"  products returned: {count}")

    if not products:
        print()
        print("RESULT: partner token returned 0 products.")
        print("  → Tesla's client_credentials token can only access vehicles that have been")
        print("    explicitly granted to the partner via the authorization_code flow first.")
        print("  → Browser sign-in IS required to get a user-scoped token for your Powerwall.")
    else:
        for p in products:
            energy_site_id = p.get("energy_site_id")
            if energy_site_id:
                print(
                    f"  [ENERGY] site_id={energy_site_id}  type={p.get('resource_type')}  name={p.get('site_name')}"
                )
            else:
                print(
                    f"  [CAR]    id={p.get('id')}  vin={p.get('vin')}  name={p.get('display_name')}"
                )
        print()
        print("RESULT: partner token CAN see products — no user OAuth needed!")


if __name__ == "__main__":
    asyncio.run(main())
