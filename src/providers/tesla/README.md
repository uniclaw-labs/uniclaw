# Tesla Provider

Control Tesla vehicles via the official **Tesla Fleet API**.

## Authentication

Tesla requires an **OAuth2 access token** from the Fleet API, not a simple username/password login.

### Option 1: Fleet API (Official) - Recommended

**Requirements:**
- Business/Commercial Tesla account (personal accounts typically rejected)
- Tesla Developer Portal registration
- Application approval from Tesla
- OAuth2 credentials (Client ID, Client Secret)

**Setup Process:**

1. Register at [tesla.com/developers](https://tesla.com/developers)
2. Create an application describing your use case
3. Wait for Tesla approval (1-2 weeks typical)
4. Get Client ID and Client Secret
5. Implement OAuth2 redirect flow on your server
6. User authorizes → receive access token

**Configuration:**
```bash
TESLA_ACCESS_TOKEN=your-oauth2-token-here
```

**Library:** `tesla-fleet-api` (maintained by Teslemetry)
- Official Tesla API
- Most secure and stable
- Regular updates
- OAuth2 token refresh support

### Option 2: Personal Account (Reverse-Engineered)

**Requirements:**
- Personal Tesla account
- Username (email)
- Password

**Limitations:**
- ✗ Unofficial (Tesla doesn't support this)
- ✗ May break when Tesla updates their API
- ✗ Less secure than official Fleet API
- ✓ Works immediately (no approval process)
- ✓ Works with personal vehicles and Powerwall/energy sites

**Current implementation:**
- `teslapy` is integrated via `providers/tesla/teslapy_adapter.py`
- OAuth2 uses TeslaPy browser flow and token cache at `~/.teslapy/<email>.json`
- Supports personal Tesla vehicles and Powerwall status discovery

## Supported Commands

Through the Tesla Fleet API:
- 🔓 Lock/Unlock
- 🔌 Charge control
- 🌡️ Climate control (heat/cool)
- 🚪 Open/close trunk and windows
- 📊 Get battery status, location, climate
- 🎯 Set departure time
- 📱 Send remote commands

Through TeslaPy (Personal Account):
- 🔓 Lock/Unlock (vehicles)
- 🔌 Charge control (vehicles)
- 🌡️ Climate control (vehicles)
- 📊 Vehicle status and location
- 🔋 Powerwall status surfaced as Tesla resources in `/vehicles`

## Rate Limiting

Tesla enforces rate limits:
- 30 requests per minute for most endpoints
- 10 requests per minute for vehicle control

UniClaw implements backoff to respect these limits.

## Limitations

- **Fleet API is business-focused** - personal accounts typically need TeslaPy
- **OAuth2 setup required** - TeslaPy needs initial browser login to seed cache
- **Token refresh needed** - Tokens expire, need refresh mechanism
- **Powerwall control commands are not exposed** - status is read-only in UniClaw

## Tesla Account Types

| Type | Fleet API | Reverse-Engineered | Use Case |
|------|-----------|-------------------|----------|
| Personal | ✗ Usually rejected | ✓ Works | Individual car owner |
| Business | ✓ Approved | ✓ Works | Fleet operators |
| Commercial | ✓ Approved | ✓ Works | Commercial fleet |

## Future Improvements

1. **Better token refresh** - Automatic token lifecycle management
2. **Command caching** - Reduce API calls and respect rate limits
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
