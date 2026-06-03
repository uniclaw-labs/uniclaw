"""Shared fixtures for uniclaw tests."""

import asyncio
import os
import ssl
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

# Set required env vars before importing the app
os.environ.setdefault("KIA_USERNAME", "test@example.com")
os.environ.setdefault("KIA_PASSWORD", "testpass")
os.environ.setdefault("KIA_VEHICLE_ID", "TEST123")
os.environ.setdefault("KIA_OTP_NOTIFY_TYPE", "EMAIL")
os.environ.setdefault("TOKEN_PERSIST_PATH", "/tmp/test_vehicle_session.json")
os.environ.setdefault("DEMO_ENABLED", "false")

# OAuth2 test credentials
os.environ.setdefault("OAUTH_JWT_SECRET", "test-jwt-secret-32-chars-minimum!")
os.environ.setdefault("OAUTH_ZEROCLAW_CLIENT_ID", "zeroclaw-test")
os.environ.setdefault("OAUTH_ZEROCLAW_CLIENT_SECRET", "zeroclaw-test-secret")
os.environ.setdefault("OAUTH_ALEXA_CLIENT_ID", "alexa-test")
os.environ.setdefault("OAUTH_ALEXA_CLIENT_SECRET", "alexa-test-secret")
os.environ.setdefault("OAUTH_GOOGLE_HOME_CLIENT_ID", "google-home-test")
os.environ.setdefault("OAUTH_GOOGLE_HOME_CLIENT_SECRET", "google-home-test-secret")
os.environ.setdefault("OAUTH_COMMAND_ROUTER_CLIENT_ID", "command-router-test")
os.environ.setdefault("OAUTH_COMMAND_ROUTER_CLIENT_SECRET", "command-router-test-secret")
os.environ.setdefault("OAUTH_DESKTOP_CLIENT_ID", "desktop-test")
os.environ.setdefault("OAUTH_DESKTOP_CLIENT_SECRET", "desktop-test-secret")

# Channel OAuth2 test credentials
os.environ.setdefault("SLACK_CLIENT_ID", "test-slack-client-id")
os.environ.setdefault("SLACK_CLIENT_SECRET", "test-slack-client-secret")
os.environ.setdefault("DISCORD_CLIENT_ID", "test-discord-client-id")
os.environ.setdefault("META_APP_ID", "test-meta-app-id")
os.environ.setdefault("META_APP_SECRET", "test-meta-app-secret")
os.environ.setdefault("LARK_APP_ID", "test-lark-app-id")
os.environ.setdefault("LARK_APP_SECRET", "test-lark-app-secret")
os.environ.setdefault("UNICLAW_PUBLIC_URL", "http://localhost:8100")


@pytest.fixture
def mock_kia_client():
    """A mock KiaClient that doesn't make real API calls."""
    client = MagicMock()
    client.session_id = "fake-sid"
    client.refresh_token = "fake-rmtoken"
    client.device_id = "fake-device"
    client.otp_key = None
    client.vehicles = [
        {"vehicleIdentifier": "TEST123", "vehicleKey": "vk-123", "nickName": "Test EV9"}
    ]

    client.get_vehicles = AsyncMock(return_value=client.vehicles)
    client.get_cached_vehicle_status = AsyncMock(return_value=_sample_vehicle_status())
    client.lock = AsyncMock(return_value={"xid": "action-1"})
    client.unlock = AsyncMock(return_value={"xid": "action-2"})
    client.start_climate = AsyncMock(return_value={"xid": "action-3"})
    client.stop_climate = AsyncMock(return_value={"xid": "action-4"})
    client.start_charge = AsyncMock(return_value={"xid": "action-5"})
    client.stop_charge = AsyncMock(return_value={"xid": "action-6"})
    client.set_charge_limits = AsyncMock(return_value={})
    client.request_vehicle_data_sync = AsyncMock(return_value={"xid": "action-7"})
    client.check_last_action_finished = AsyncMock(return_value=True)
    client.refresh_with_token = AsyncMock(return_value=True)
    client.login_with_password = AsyncMock(return_value={})
    client.save_session = MagicMock()
    client.close = AsyncMock()
    client.find_vehicle_key = MagicMock(return_value="vk-123")

    return client


@pytest.fixture
def mock_kia_provider(mock_kia_client):
    """A KiaProvider with a mocked KiaClient underneath."""
    from providers import KiaProvider
    from providers.kia.auth import AuthManager

    provider = KiaProvider.__new__(KiaProvider)
    mgr = AuthManager(
        username="test@example.com",
        password="testpass",
        vehicle_id="TEST123",
        token_path="/tmp/test_vehicle_session.json",
    )
    mgr.client = mock_kia_client
    mgr._authenticated = True
    provider._auth = mgr
    provider._vehicle_id_filter = "TEST123"
    return provider


@pytest.fixture
def mock_registry(mock_kia_provider):
    """A VehicleRegistry pre-loaded with a mock Kia provider and vehicle."""
    from uniclaw.provider import VehicleInfo
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    reg.register_provider("kia", mock_kia_provider)
    reg._vehicles["TEST123"] = "kia"
    reg._vehicle_info["TEST123"] = VehicleInfo(
        id="TEST123",
        name="Test EV9",
        model="EV9",
        year="2024",
        provider_type="kia",
    )
    return reg


@pytest.fixture(autouse=True)
def _disable_rate_limit():
    """Disable rate limiting during tests."""
    try:
        from uniclaw.deps import limiter

        limiter.enabled = False
        yield
        limiter.enabled = True
    except (ImportError, ModuleNotFoundError):
        yield


@pytest.fixture
async def app_client(mock_registry):
    """An async HTTP test client with a mocked registry and OAuth2 server."""
    import uniclaw.main as main_mod
    from uniclaw.channel_oauth import build_channel_oauth_registry
    from uniclaw.confirmations import ConfirmationStore
    from uniclaw.main import app
    from uniclaw.oauth import build_client_registry
    from uniclaw.revocation import RevocationStore as _RevocationStore

    main_mod.registry = mock_registry
    # Initialise OAuth2 client registry for tests
    main_mod._oauth_client_registry = build_client_registry(main_mod.settings)
    # Initialise channel OAuth2 registry for tests
    main_mod._channel_oauth_registry = build_channel_oauth_registry(main_mod.settings)

    # Sync to app.state so route handlers can access shared state
    app.state.settings = main_mod.settings
    app.state.registry = mock_registry
    app.state.oauth_client_registry = main_mod._oauth_client_registry
    app.state.revocation_store = _RevocationStore()
    app.state.confirmation_store = ConfirmationStore()
    app.state.oauth_states = {}
    app.state.oauth_states_lock = asyncio.Lock()
    app.state.channel_oauth_registry = main_mod._channel_oauth_registry
    app.state.channel_oauth_states = {}
    app.state.channel_oauth_states_lock = asyncio.Lock()
    app.state.channel_tokens_path = main_mod._CHANNEL_TOKENS_PATH

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    # Reset after test
    main_mod._oauth_client_registry = None
    main_mod._channel_oauth_registry = None


def _make_read_token() -> str:
    """Create an OAuth2 JWT with read scopes for testing."""
    from uniclaw.oauth import create_access_token

    return create_access_token(
        client_id="desktop-test",
        scopes=["vehicles:read", "providers:read"],
        jwt_secret=os.environ["OAUTH_JWT_SECRET"],
        expires_in=10 * 365 * 24 * 3600,
    )


AUTH_HEADER = {"Authorization": f"Bearer {_make_read_token()}"}


def _make_write_token() -> str:
    """Create an OAuth2 JWT with write scopes for testing.

    Explicitly long-lived (10 years) because this token is minted once at
    import and reused across the whole session — the 15-minute default expiry
    would otherwise flake long test runs.
    """
    from uniclaw.oauth import create_access_token

    return create_access_token(
        client_id="desktop-test",
        scopes=["vehicles:read", "vehicles:write", "providers:read", "providers:write"],
        jwt_secret=os.environ["OAUTH_JWT_SECRET"],
        expires_in=10 * 365 * 24 * 3600,
    )


WRITE_AUTH_HEADER = {"Authorization": f"Bearer {_make_write_token()}"}


@pytest.fixture
async def channel_client(mock_registry, tmp_path):
    """Async test client with channel OAuth2 registry initialized.

    Shared fixture used by both test_channel_oauth.py and test_coverage_gaps.py.
    """
    import asyncio

    import uniclaw.main as main_mod
    from uniclaw.channel_oauth import build_channel_oauth_registry
    from uniclaw.main import app
    from uniclaw.oauth import build_client_registry

    # Ensure channel OAuth env vars are present (test_channel_oauth.py tears them down)
    channel_env = {
        "SLACK_CLIENT_ID": "test-slack-client-id",
        "SLACK_CLIENT_SECRET": "test-slack-client-secret",
        "DISCORD_CLIENT_ID": "test-discord-client-id",
        "META_APP_ID": "test-meta-app-id",
        "META_APP_SECRET": "test-meta-app-secret",
        "LARK_APP_ID": "test-lark-app-id",
        "LARK_APP_SECRET": "test-lark-app-secret",
        "UNICLAW_PUBLIC_URL": "http://localhost:8100",
    }
    import os as _os

    saved_env = {k: _os.environ.get(k) for k in channel_env}
    _os.environ.update(channel_env)

    main_mod.registry = mock_registry
    main_mod._oauth_client_registry = build_client_registry(main_mod.settings)

    from uniclaw.config import Settings

    test_settings = Settings()
    main_mod._channel_oauth_registry = build_channel_oauth_registry(test_settings)

    app.state.settings = main_mod.settings
    app.state.registry = mock_registry
    app.state.oauth_client_registry = main_mod._oauth_client_registry
    app.state.channel_oauth_registry = main_mod._channel_oauth_registry
    # Always reset shared mutable state to ensure test isolation
    app.state.channel_oauth_states = {}
    app.state.channel_oauth_states_lock = asyncio.Lock()
    app.state.oauth_states = {}
    app.state.oauth_states_lock = asyncio.Lock()

    orig_path = getattr(app.state, "channel_tokens_path", main_mod._CHANNEL_TOKENS_PATH)
    app.state.channel_tokens_path = tmp_path / "channel_tokens.env"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    main_mod._oauth_client_registry = None
    main_mod._channel_oauth_registry = None
    main_mod.app.state.channel_oauth_states.clear()
    main_mod.app.state.channel_tokens_path = orig_path

    # Restore env to what it was before fixture ran
    for k, v in saved_env.items():
        if v is None:
            _os.environ.pop(k, None)
        else:
            _os.environ[k] = v


@pytest.fixture
def mock_ssl():
    """Patch _build_ssl_context across all custom client modules."""
    mock_ctx = MagicMock(spec=ssl.SSLContext)
    with patch("ssl.create_default_context", return_value=mock_ctx):
        yield mock_ctx


def _sample_vehicle_status():
    """Return a realistic nested vehicle status response."""
    return {
        "lastVehicleInfo": {
            "vehicleStatusRpt": {
                "vehicleStatus": {
                    "evStatus": {
                        "batteryStatus": 78,
                        "batteryCharge": False,
                        "batteryPlugin": 0,
                        "batteryPrecondition": False,
                        "remainChargeTime": [{"timeInterval": {"value": 45}}],
                        "targetSOC": [
                            {"plugType": 0, "targetSOClevel": 90},
                            {"plugType": 1, "targetSOClevel": 80},
                        ],
                        "drvDistance": [
                            {
                                "rangeByFuel": {
                                    "evModeRange": {"value": 215.5},
                                    "gasModeRange": {"value": None},
                                    "totalAvailableRange": {"value": 215.5},
                                }
                            }
                        ],
                    },
                    "doorLock": True,
                    "doorStatus": {
                        "frontLeft": 0,
                        "frontRight": 0,
                        "backLeft": 0,
                        "backRight": 0,
                        "trunk": 0,
                        "hood": 0,
                    },
                    "engine": False,
                    "climate": {
                        "airCtrl": False,
                        "airTemp": {"value": "72"},
                        "defrost": False,
                    },
                    "batteryStatus": {"stateOfCharge": 92},
                    "tirePressure": {"all": False},
                    "lowFuelLight": False,
                    "syncDate": {"utc": "2026-02-20T12:00:00Z"},
                }
            },
            "location": {"coord": {"lat": 37.4988, "lon": -122.2536}},
        },
        "vehicleConfig": {"vehicleDetail": {"vehicle": {"mileage": 12500}}},
    }
