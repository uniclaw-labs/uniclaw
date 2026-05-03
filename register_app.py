#!/usr/bin/env python3
"""
One-time Fleet API app registration for TeslaPy / uniClaw.

Tesla requires every client_id to be registered against the Fleet API region
before user tokens issued for that client_id can call Fleet API endpoints.
This is a PARTNER-level operation (client_credentials, not user OAuth).

Steps performed:
  1. Exchange client_id + client_secret for a partner access_token via
     client_credentials grant, with the Fleet API as the audience.
  2. POST /api/1/partner_accounts with the domain registered on
     https://developer.tesla.com/en_US/dashboard

Run once.  Re-running is safe (Tesla returns 200 if already registered).

Usage:
    python3 register_app.py
"""

import json
import os
import sys

import requests

# ── Configuration ─────────────────────────────────────────────────────────────
# Credentials read from environment variables (set by setup.sh / install-local.sh).
CLIENT_ID     = os.environ.get('TESLA_CLIENT_ID', '')
CLIENT_SECRET = os.environ.get('TESLA_CLIENT_SECRET', '')

# The domain registered on https://developer.tesla.com/en_US/dashboard.
# Must match exactly what you entered there (no https://, no trailing slash).
# Set via TESLA_APP_DOMAIN env var — required, no default.
_domain_raw = os.environ.get('TESLA_APP_DOMAIN', '')
# Strip accidental scheme prefix if the user pasted a full URL
DOMAIN = _domain_raw.removeprefix('https://').removeprefix('http://')

# Fleet API region — override with TESLA_FLEET_REGION (NA, EU, CN).
_REGION_BASES = {
    'EU': 'https://fleet-api.prd.eu.vn.cloud.tesla.com',
    'CN': 'https://fleet-api.prd.cn.vn.cloud.tesla.com',
}
_region = os.environ.get('TESLA_FLEET_REGION', 'NA').upper()
FLEET_BASE = _REGION_BASES.get(_region, 'https://fleet-api.prd.na.vn.cloud.tesla.com')
SSO_BASE   = 'https://auth.tesla.com'
USER_AGENT = 'TeslaApp/4.10.0'
# ──────────────────────────────────────────────────────────────────────────────


def get_partner_token() -> str:
    """Obtain a partner-scoped access token using client_credentials grant."""
    print('Step 1/2 — Fetching partner token (client_credentials)...')
    resp = requests.post(
        f'{SSO_BASE}/oauth2/v3/token',
        data={
            'grant_type':    'client_credentials',
            'client_id':     CLIENT_ID,
            'client_secret': CLIENT_SECRET,
            'scope': (
                'openid vehicle_device_data vehicle_cmds vehicle_charging_cmds '
                'energy_device_data energy_cmds user_data vehicle_location'
            ),
            'audience': FLEET_BASE,
        },
        headers={'User-Agent': USER_AGENT},
        timeout=30,
    )

    if resp.status_code != 200:
        print(f'  FAILED ({resp.status_code}): {resp.text[:400]}')
        sys.exit(1)

    token = resp.json().get('access_token', '')
    if not token:
        print(f'  No access_token in response: {resp.text[:400]}')
        sys.exit(1)

    print(f'  Partner token obtained: {token[:40]}...')
    return token


def register_partner(token: str) -> None:
    """Register this client_id with the Fleet API region."""
    print(f'Step 2/2 — Registering app with domain "{DOMAIN}"...')
    resp = requests.post(
        f'{FLEET_BASE}/api/1/partner_accounts',
        json={'domain': DOMAIN},
        headers={
            'Authorization': f'Bearer {token}',
            'User-Agent':    USER_AGENT,
            'Content-Type':  'application/json',
        },
        timeout=30,
    )

    print(f'  HTTP {resp.status_code}')
    try:
        body = resp.json()
        print('  Response:', json.dumps(body, indent=2))
    except ValueError:
        print('  Response (raw):', resp.text[:400])

    if resp.status_code in (200, 201):
        print()
        print('Registration successful — your app domain is registered with the Tesla Fleet API.')
    elif resp.status_code == 422 and 'already been taken' in resp.text:
        print()
        print('Already registered — your app domain is already registered with the Tesla Fleet API.')
    else:
        print()
        print('Registration failed.  Check the domain value and your client credentials.')
        sys.exit(1)


if __name__ == '__main__':
    if not CLIENT_ID or not CLIENT_SECRET:
        print('Error: TESLA_CLIENT_ID and TESLA_CLIENT_SECRET must be set as environment variables.')
        sys.exit(1)
    if not DOMAIN:
        print('Error: TESLA_APP_DOMAIN must be set — use the domain from developer.tesla.com (no https://).')
        sys.exit(1)
    partner_token = get_partner_token()
    register_partner(partner_token)
