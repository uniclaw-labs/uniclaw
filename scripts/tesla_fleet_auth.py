#!/usr/bin/env python3
"""Tesla Fleet API PKCE OAuth2 flow for CLI/setup.sh.

Usage:
    python3 scripts/tesla_fleet_auth.py <API_BASE> <API_TOKEN>

Gets the authorization URL from the vehicle service, opens the browser,
listens on 127.0.0.1:8085 for the callback, exchanges the code for tokens,
then writes TESLA_ACCESS_TOKEN and TESLA_REFRESH_TOKEN to .env.
"""

import json
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

API_BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100"
API_TOKEN = sys.argv[2] if len(sys.argv) > 2 else ""
ENV_FILE = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(".env")
CALLBACK_TIMEOUT = 300  # seconds


def api_get(path):
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        headers={"Authorization": f"Bearer {API_TOKEN}"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def api_post(path, body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        data=data,
        headers={
            "Authorization": f"Bearer {API_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def upsert_env(key, value, env_path):
    import re

    text = env_path.read_text()
    enc_key = key + "_ENCRYPTED"
    text = re.sub(
        rf"^{re.escape(enc_key)}=.*\n(# {re.escape(key)} removed[^\n]*\n)?",
        "",
        text,
        flags=re.MULTILINE,
    )
    pattern = rf"^{re.escape(key)}=.*$"
    replacement = f"{key}={value}"
    if re.search(pattern, text, flags=re.MULTILINE):
        text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
    else:
        text = text.rstrip("\n") + "\n" + replacement + "\n"
    env_path.write_text(text)


def open_browser(url):
    if sys.platform == "darwin":
        subprocess.run(["open", url], check=False)
    elif sys.platform.startswith("linux"):
        subprocess.run(["xdg-open", url], check=False)
    else:
        subprocess.run(["start", url], shell=True, check=False)


def main():
    # Check if already authenticated with a user token *and* has vehicles
    try:
        status = api_get("/providers/tesla_fleet/auth/status")
        if status.get("authenticated"):
            # Verify actual vehicles are visible (partner-only auth shows authenticated
            # but has no vehicles until the user PKCE flow completes)
            vehicles_resp = api_get("/vehicles")
            tesla_vehicles = [
                v for v in vehicles_resp.get("vehicles", []) if v.get("provider") == "tesla_fleet"
            ]
            if tesla_vehicles:
                print(
                    f"  ✓ Tesla Fleet API: already authenticated ({len(tesla_vehicles)} vehicle(s))"
                )
                return 0
    except Exception:
        pass

    # Get authorization URL from vehicle service
    try:
        url_resp = api_get("/providers/tesla_fleet/auth/oauth/url")
        auth_url = url_resp.get("authorization_url", "")
    except Exception as e:
        print(f"  ✗ Could not get Tesla authorization URL: {e}")
        print("    Check that TESLA_CLIENT_ID and TESLA_CLIENT_SECRET are set in .env")
        return 1

    if not auth_url:
        print("  ✗ Empty authorization URL returned")
        return 1

    # Check port 8085 is free
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", 8085))
        except OSError:
            print("  ✗ Port 8085 is already in use — cannot start callback listener")
            return 1

    print("\n  ▸ Opening Tesla login in your browser...")
    print(f"\n    {auth_url}\n")
    open_browser(auth_url)

    # Listen for callback
    print(f"  ▸ Waiting for Tesla login (up to {CALLBACK_TIMEOUT}s)...\n")
    callback_url = None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 8085))
        srv.listen(1)
        srv.settimeout(CALLBACK_TIMEOUT)
        try:
            conn, _ = srv.accept()
            raw = conn.recv(8192).decode("utf-8", "replace")
            first_line = raw.split("\n")[0]
            path = first_line.split(" ")[1] if " " in first_line else "/"
            callback_url = "http://localhost:8085" + path
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n"
                b"<html><body><h2>UniClaw: Tesla authorization complete!"
                b" You can close this tab.</h2></body></html>"
            )
            conn.close()
        except TimeoutError:
            print("  ✗ Timed out waiting for Tesla login")
            return 1

    if not callback_url or "code=" not in callback_url:
        print(f"  ✗ Invalid callback URL: {callback_url}")
        return 1

    print("  ▸ Exchanging authorization code for tokens...")

    # Exchange code for tokens
    try:
        result = api_post(
            "/providers/tesla_fleet/auth/oauth/callback", {"callback_url": callback_url}
        )
    except Exception as e:
        print(f"  ✗ Token exchange failed: {e}")
        return 1

    access_token = result.get("access_token", "")
    refresh_token = result.get("refresh_token", "")

    if not access_token:
        detail = result.get("detail", "Unknown error")
        print(f"  ✗ No access token returned: {detail}")
        return 1

    # Write tokens to .env
    if ENV_FILE.exists():
        upsert_env("TESLA_ACCESS_TOKEN", access_token, ENV_FILE)
        upsert_env("TESLA_REFRESH_TOKEN", refresh_token, ENV_FILE)
        print(f"  ✓ Tesla Fleet API: OAuth2 complete — tokens saved to {ENV_FILE}")
    else:
        print("  ✓ Tesla Fleet API: OAuth2 complete")
        print(f"    TESLA_ACCESS_TOKEN={access_token}")
        print(f"    TESLA_REFRESH_TOKEN={refresh_token}")
        print("    (Add these to your .env)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
