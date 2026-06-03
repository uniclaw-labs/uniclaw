"""Quick test: call get_vehicle_status for the Powerwall and print energy."""

import asyncio
import json
import os
import sys

sys.path.insert(0, "/app")

from cryptography.fernet import Fernet

from uniclaw.config import Settings

s = Settings()
fk = os.environ.get("FERNET_KEY", "")


def dec(enc, plain):
    if enc and fk:
        try:
            return Fernet(fk.encode()).decrypt(enc.encode()).decode()
        except Exception:
            pass
    return plain


token = dec(getattr(s, "tesla_access_token_encrypted", ""), getattr(s, "tesla_access_token", ""))
refresh = dec(
    getattr(s, "tesla_refresh_token_encrypted", ""), getattr(s, "tesla_refresh_token", "")
)
client_id = dec(getattr(s, "tesla_client_id_encrypted", ""), getattr(s, "tesla_client_id", ""))
client_secret = dec(
    getattr(s, "tesla_client_secret_encrypted", ""), getattr(s, "tesla_client_secret", "")
)
region = getattr(s, "tesla_fleet_region", "NA")

print("access_token present:", bool(token))
print("refresh_token present:", bool(refresh))

from providers.tesla.adapter import TeslaProvider

p = TeslaProvider(
    access_token=token,
    refresh_token=refresh,
    client_id=client_id,
    client_secret=client_secret,
    fleet_region=region,
)

SITE_ID = "energy_2252484191732320"


async def main():
    try:
        status = await p.get_vehicle_status(SITE_ID)
        energy = status.get("energy")
        power = status.get("power")
        print("=== POWER ===")
        print(json.dumps(power, indent=2, default=str))
        print("=== ENERGY ===")
        print(json.dumps(energy, indent=2, default=str))
    except Exception as ex:
        print("ERROR:", type(ex).__name__, ex)
        import traceback

        traceback.print_exc()


asyncio.run(main())
