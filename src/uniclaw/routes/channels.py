"""Channel OAuth2 endpoints."""

import os
import secrets
import stat
import tempfile
import time

from fastapi import APIRouter, Depends, HTTPException, Request

from ..deps import _VALID_CHANNEL_ID, _providers_read_dep, _providers_write_dep, limiter
from ..logging import get_logger
from ..registry import VehicleRegistry

logger = get_logger(__name__)

router = APIRouter(tags=["channels"])


def _get_channel_redirect_uri(settings, channel_id: str) -> str:
    base = settings.uniclaw_public_url.rstrip("/")
    return f"{base}/channels/{channel_id}/auth/oauth/callback"


def _write_channel_tokens(channel_tokens_path, tokens: dict[str, str]) -> None:
    """Append or update channel token vars in channel_tokens.env.

    Values are single-quoted to prevent shell injection when the file is
    sourced by entrypoint.sh. Writes are atomic (temp file + rename) and the
    file is owner-readable only so a crash never leaves a half-written file.
    """
    channel_tokens_path.parent.mkdir(parents=True, exist_ok=True)
    # Read existing lines, replace any keys that are being updated
    existing: list[str] = []
    if channel_tokens_path.exists():
        existing = channel_tokens_path.read_text().splitlines()
    updated_keys = set(tokens.keys())
    kept = [ln for ln in existing if not any(ln.startswith(f"export {k}=") for k in updated_keys)]
    # Single-quote values and escape embedded single quotes to prevent shell injection
    new_lines = [
        f"export {k}='{v.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
        for k, v in tokens.items()
    ]
    content = "\n".join(kept + new_lines) + "\n"
    # Atomic write: write to temp file in same directory, then rename
    fd, tmp = tempfile.mkstemp(dir=str(channel_tokens_path.parent), prefix=".channel_tokens_")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp, str(channel_tokens_path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_channel_tokens(channel_tokens_path) -> dict[str, str]:
    """Read persisted channel token vars from channel_tokens.env."""
    if not channel_tokens_path.exists():
        return {}
    result: dict[str, str] = {}
    for line in channel_tokens_path.read_text().splitlines():
        line = line.strip()
        if line.startswith("export ") and "=" in line:
            _, rest = line.split(" ", 1)
            key, _, val = rest.partition("=")
            val = val.strip()
            # Strip surrounding single quotes (written by _write_channel_tokens)
            if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
                val = val[1:-1].replace("'\\''", "'")
            result[key.strip()] = val
    return result


@router.get("/channels/{channel_id}/auth/oauth/authorize")
@limiter.limit("5/minute")
async def channel_oauth_authorize(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return OAuth2 authorization URL for a messaging channel.

    Supports: slack, discord, whatsapp_business, lark.
    """
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    channel_oauth_registry = request.app.state.channel_oauth_registry
    if channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(
            status_code=404,
            detail=f"Channel '{channel_id}' is not configured or does not support OAuth2. "
            "Set the required credentials (e.g. SLACK_CLIENT_ID) in your .env.",
        )

    settings = request.app.state.settings
    redirect_uri = _get_channel_redirect_uri(settings, channel_id)

    # Lark: credential verification only — no authorization URL
    if not channel.supports_code_exchange() or channel_id == "lark":
        try:
            channel.get_authorization_url(redirect_uri, "")
        except NotImplementedError:
            return {
                "channel_id": channel_id,
                "name": channel.name,
                "note": "Direct credential verification — no authorization URL needed.",
                "next_step": (
                    f"POST /channels/{channel_id}/auth/oauth/callback with an empty body "
                    "to validate your credentials."
                ),
            }

    # Discord: invite URL only — no CSRF state needed
    if not channel.supports_code_exchange():
        auth_url = channel.get_authorization_url(redirect_uri, "")
        return {
            "channel_id": channel_id,
            "name": channel.name,
            "authorization_url": auth_url,
            "note": (
                "Open this URL to add the bot to your Discord server. "
                "The DISCORD_BOT_TOKEN must still be copied manually from "
                "https://discord.com/developers/applications and set in your .env."
            ),
        }

    # Slack / WhatsApp Business: full OAuth2 with CSRF state
    state = secrets.token_urlsafe(32)
    async with request.app.state.channel_oauth_states_lock:
        channel_oauth_states = request.app.state.channel_oauth_states
        channel_oauth_states[state] = (channel_id, time.time() + 600)
        # Purge expired states and enforce hard cap to prevent memory exhaustion
        now = time.time()
        expired = [s for s, (_, exp) in channel_oauth_states.items() if now > exp]
        for s in expired:
            del channel_oauth_states[s]
        if len(channel_oauth_states) > 100:
            oldest = sorted(channel_oauth_states, key=lambda s: channel_oauth_states[s][1])
            for s in oldest[: len(channel_oauth_states) - 100]:
                del channel_oauth_states[s]

    auth_url = channel.get_authorization_url(redirect_uri, state)
    return {
        "channel_id": channel_id,
        "name": channel.name,
        "authorization_url": auth_url,
        "redirect_uri": redirect_uri,
        "state": state,
        "instructions": (
            f"1. Open authorization_url in your browser and authorize access.\n"
            f"2. You will be redirected to {redirect_uri}?code=...&state=...\n"
            f"3. If UniClaw is running locally, the callback is handled automatically.\n"
            f"4. After connecting, run: docker compose restart zeroclaw"
        ),
    }


@router.get("/channels/{channel_id}/auth/oauth/callback")
@limiter.limit("10/minute")
async def channel_oauth_callback_get(
    request: Request,
    channel_id: str,
    code: str = "",
    state: str = "",
    error: str = "",
):
    """Handle OAuth2 browser redirect callback (GET).

    This endpoint is called by the OAuth2 provider after the user authorizes.
    No bearer authentication required — the mandatory CSRF state token
    (generated by the authorize endpoint) provides replay/forgery protection.
    """
    if error:
        raise HTTPException(status_code=400, detail=f"OAuth2 authorization denied: {error}")

    return await _process_channel_callback(request, channel_id, code, state)


@router.post("/channels/{channel_id}/auth/oauth/callback")
@limiter.limit("5/minute")
async def channel_oauth_callback_post(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_write_dep()),
):
    """Handle OAuth2 code exchange (POST — manual submission or Lark credential validation).

    Body: {"code": "<auth_code>", "state": "<state>"} (or empty for Lark)
    """
    body = (
        await request.json()
        if request.headers.get("content-type", "").startswith("application/json")
        else {}
    )
    code = body.get("code", "").strip()
    state = body.get("state", "").strip()
    return await _process_channel_callback(request, channel_id, code, state)


async def _process_channel_callback(
    request: Request, channel_id: str, code: str, state: str
) -> dict:
    """Shared logic for GET and POST channel OAuth2 callbacks."""
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    channel_oauth_registry = request.app.state.channel_oauth_registry
    if channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail=f"Channel '{channel_id}' not configured")

    # Validate CSRF state (required for channels with code exchange, except Lark)
    if state:
        async with request.app.state.channel_oauth_states_lock:
            stored = request.app.state.channel_oauth_states.pop(state, None)
        if stored is None or time.time() > stored[1]:
            raise HTTPException(status_code=400, detail="Invalid or expired state token")
        if stored[0] != channel_id:
            raise HTTPException(status_code=400, detail="State token does not match channel")
    elif channel.supports_code_exchange() and channel_id != "lark":
        raise HTTPException(
            status_code=400, detail="Missing state token (CSRF protection required)"
        )

    settings = request.app.state.settings
    redirect_uri = _get_channel_redirect_uri(settings, channel_id)
    try:
        tokens = await channel.exchange_code(code, redirect_uri)
    except NotImplementedError:
        raise HTTPException(
            status_code=400, detail="This channel does not support OAuth2 code exchange"
        ) from None
    except Exception as e:
        logger.error("Channel OAuth2 exchange failed for '%s': %s", channel_id, e)
        raise HTTPException(
            status_code=502, detail="Channel OAuth2 exchange failed — see server logs"
        ) from e

    channel_tokens_path = request.app.state.channel_tokens_path
    _write_channel_tokens(channel_tokens_path, tokens)
    logger.info("Channel '%s' OAuth2 tokens stored", channel_id)

    return {
        "status": "connected",
        "channel_id": channel_id,
        "name": channel.name,
        "stored_vars": list(tokens.keys()),
        "next_step": "Restart ZeroClaw to activate: docker compose restart zeroclaw",
    }


@router.get("/channels/{channel_id}/auth/status")
@limiter.limit("30/minute")
async def channel_auth_status(
    request: Request,
    channel_id: str,
    reg: VehicleRegistry = Depends(_providers_read_dep()),
):
    """Return the OAuth2 connection status for a channel."""
    if not _VALID_CHANNEL_ID.match(channel_id):
        raise HTTPException(status_code=400, detail="Invalid channel ID format")
    channel_oauth_registry = request.app.state.channel_oauth_registry
    if channel_oauth_registry is None:
        raise HTTPException(status_code=503, detail="Channel OAuth2 registry not initialized")

    channel = channel_oauth_registry.get(channel_id)
    if channel is None:
        raise HTTPException(
            status_code=404,
            detail=f"Channel '{channel_id}' is not configured. "
            "Set the required credentials in your .env.",
        )

    channel_tokens_path = request.app.state.channel_tokens_path
    existing = _read_channel_tokens(channel_tokens_path)
    # Determine which env vars this channel would produce
    channel_vars = {
        "slack": ["SLACK_BOT_TOKEN", "ENABLE_SLACK"],
        "discord": ["DISCORD_BOT_TOKEN"],
        "whatsapp_business": ["WHATSAPP_BUSINESS_TOKEN", "ENABLE_WHATSAPP_BUSINESS"],
        "lark": ["ENABLE_LARK"],
    }
    expected_vars = channel_vars.get(channel_id, [])
    primary_var = expected_vars[0] if expected_vars else None
    connected = bool(primary_var and existing.get(primary_var))

    return {
        "channel_id": channel_id,
        "name": channel.name,
        "connected": connected,
        "token_vars": [v for v in expected_vars if existing.get(v)],
    }
