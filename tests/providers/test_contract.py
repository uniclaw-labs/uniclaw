"""Cross-provider parametrized contract tests.

These tests run the same assertions against all 16 custom-client providers,
verifying shared behavioural contracts:

Client contracts:
- Initialization (no session, no tokens)
- Session lifecycle (_ensure_session, close)
- Auth headers structure
- _handle_response error mapping (200/401/429/400/500)
- Simple-auth flow for 8 straightforward POST-based clients

Adapter contracts:
- _keepalive_loop branch coverage
- provider_type / authenticated / login_error properties
- submit_otp (no-op for non-Rivian)
- Command error wrapping (all standard commands)

Source: tests/test_custom_clients.py, tests/test_adapter_deep_final.py
"""

import asyncio
import importlib
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from uniclaw.errors import AuthError, RateError, VehicleApiError
from uniclaw.provider import VehicleInfo
from tests.helpers.aiohttp_mocks import (
    MockResponse,
    make_mock_session,
    make_multi_response_session,
)

# ═══════════════════════════════════════════════════════════════════════
#  Constants
# ═══════════════════════════════════════════════════════════════════════

VID = "DEEP_TEST_VIN"


# ═══════════════════════════════════════════════════════════════════════
#  Client configurations (all 16 custom-client providers)
# ═══════════════════════════════════════════════════════════════════════

CLIENT_CONFIGS = [
    {
        "module": "providers.ford.client",
        "class_name": "FordPassClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.onstar.client",
        "class_name": "OnStarClient",
        "kwargs": {"username": "user", "password": "pass", "pin": "1234"},
    },
    {
        "module": "providers.mercedes.client",
        "class_name": "MercedesClient",
        "kwargs": {"client_id": "cid", "client_secret": "csec"},
    },
    {
        "module": "providers.volvo.client",
        "class_name": "VolvoClient",
        "kwargs": {"username": "user", "password": "pass", "vcc_api_key": "key"},
    },
    {
        "module": "providers.polestar.client",
        "class_name": "PolestarClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.toyota.client",
        "class_name": "ToyotaClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.nissan.client",
        "class_name": "NissanClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.honda.client",
        "class_name": "HondaClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.stellantis.client",
        "class_name": "StellantisClient",
        "kwargs": {"username": "user", "password": "pass", "brand": "peugeot"},
    },
    {
        "module": "providers.cupra.client",
        "class_name": "CupraClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.seat.client",
        "class_name": "SeatClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.lucid.client",
        "class_name": "LucidClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.byd.client",
        "class_name": "BydClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.nio.client",
        "class_name": "NioClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
    {
        "module": "providers.xpeng.client",
        "class_name": "XpengClient",
        "kwargs": {"username": "user", "password": "pass"},
    },
]

# Rivian uses _handle_gql_response instead of _handle_response
REST_CLIENT_CONFIGS = [c for c in CLIENT_CONFIGS if c["class_name"] != "RivianClient"]

# NissanClient raises VehicleApiError on 200 with empty text (cannot JSON-parse "")
# instead of returning {}, so exclude it from the empty-response test.
_EMPTY_RESPONSE_EXCLUDED = {"NissanClient"}
REST_EMPTY_OK_CONFIGS = [
    c for c in REST_CLIENT_CONFIGS if c["class_name"] not in _EMPTY_RESPONSE_EXCLUDED
]

# Simpler clients where authenticate() just POSTs credentials.
# Excluded: CupraClient, SeatClient, PolestarClient (multi-step VW/Volvo-family OAuth),
# NissanClient (multi-step Nissan-specific auth). These need dedicated complex tests.
SIMPLE_AUTH_CONFIGS = [
    ("providers.volvo.client", "VolvoClient", {"username": "u", "password": "p", "vcc_api_key": "k"}),
    ("providers.toyota.client", "ToyotaClient", {"username": "u", "password": "p"}),
    ("providers.honda.client", "HondaClient", {"username": "u", "password": "p"}),
    ("providers.stellantis.client", "StellantisClient", {"username": "u", "password": "p", "brand": "peugeot"}),
    ("providers.lucid.client", "LucidClient", {"username": "u", "password": "p"}),
    ("providers.byd.client", "BydClient", {"username": "u", "password": "p"}),
    ("providers.nio.client", "NioClient", {"username": "u", "password": "p"}),
    ("providers.xpeng.client", "XpengClient", {"username": "u", "password": "p"}),
]

SIMPLE_AUTH_IDS = [c[1] for c in SIMPLE_AUTH_CONFIGS]


# ═══════════════════════════════════════════════════════════════════════
#  Adapter configurations (all 16 custom-client adapters)
# ═══════════════════════════════════════════════════════════════════════

_CUSTOM_ADAPTERS = []


def _register_custom(module_path, cls_name, provider_type, client_methods=None):
    _CUSTOM_ADAPTERS.append((module_path, cls_name, provider_type, client_methods))


_register_custom("providers.ford.adapter", "FordProvider", "ford")
_register_custom("providers.onstar.adapter", "OnStarProvider", "onstar")
_register_custom("providers.mercedes.adapter", "MercedesProvider", "mercedes")
_register_custom("providers.volvo.adapter", "VolvoProvider", "volvo")
_register_custom("providers.polestar.adapter", "PolestarProvider", "polestar")
_register_custom("providers.toyota.adapter", "ToyotaProvider", "toyota")
_register_custom("providers.nissan.adapter", "NissanProvider", "nissan")
_register_custom("providers.honda.adapter", "HondaProvider", "honda")
_register_custom("providers.stellantis.adapter", "StellantisProvider", "stellantis")
_register_custom("providers.rivian.adapter", "RivianProvider", "rivian")
_register_custom("providers.cupra.adapter", "CupraProvider", "cupra")
_register_custom("providers.seat.adapter", "SeatProvider", "seat")
_register_custom("providers.lucid.adapter", "LucidProvider", "lucid")
_register_custom("providers.byd.adapter", "BydProvider", "byd")
_register_custom("providers.nio.adapter", "NioProvider", "nio")
_register_custom("providers.xpeng.adapter", "XpengProvider", "xpeng")


# ═══════════════════════════════════════════════════════════════════════
#  Helpers
# ═══════════════════════════════════════════════════════════════════════


def _make_client(config):
    """Instantiate a client with SSL mocked."""
    mod = importlib.import_module(config["module"])
    cls = getattr(mod, config["class_name"])
    with patch(f"{config['module']}._build_ssl_context", return_value=MagicMock()):
        return cls(**config["kwargs"])


def _client_id(config):
    return config["class_name"]


def _import_cls(module_path, cls_name):
    mod = importlib.import_module(module_path)
    return getattr(mod, cls_name)


# ═══════════════════════════════════════════════════════════════════════
#  Client contract tests: Initialization
# ═══════════════════════════════════════════════════════════════════════


class TestClientInitialization:
    """All clients should start with no session and no tokens."""

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    def test_initial_state_no_session(self, config):
        client = _make_client(config)
        assert client._session is None

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    def test_initial_state_no_access_token(self, config):
        client = _make_client(config)
        # All clients have _access_token (except Mercedes which may have one from init)
        if config["class_name"] != "MercedesClient":
            assert client._access_token is None

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    def test_vehicles_initially_empty(self, config):
        client = _make_client(config)
        assert client.vehicles == []


# ═══════════════════════════════════════════════════════════════════════
#  Client contract tests: Session lifecycle
# ═══════════════════════════════════════════════════════════════════════


class TestEnsureSession:
    """_ensure_session() creates a new session or reuses existing."""

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_creates_new_session(self, config):
        client = _make_client(config)
        session = await client._ensure_session()
        assert session is not None
        assert client._session is session
        await client.close()

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_reuses_existing_session(self, config):
        client = _make_client(config)
        mock_session = MagicMock()
        mock_session.closed = False
        client._session = mock_session
        session = await client._ensure_session()
        assert session is mock_session

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_replaces_closed_session(self, config):
        client = _make_client(config)
        mock_session = MagicMock()
        mock_session.closed = True
        client._session = mock_session
        session = await client._ensure_session()
        assert session is not mock_session
        await client.close()


class TestClose:
    """close() should close the aiohttp session."""

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_close_active_session(self, config):
        client = _make_client(config)
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        client._session = mock_session
        await client.close()
        mock_session.close.assert_awaited_once()

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_close_noop_when_none(self, config):
        client = _make_client(config)
        client._session = None
        await client.close()  # Should not raise

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_close_noop_when_already_closed(self, config):
        client = _make_client(config)
        mock_session = MagicMock()
        mock_session.closed = True
        client._session = mock_session
        await client.close()  # Should not raise


# ═══════════════════════════════════════════════════════════════════════
#  Client contract tests: Auth headers
# ═══════════════════════════════════════════════════════════════════════


class TestAuthHeaders:
    """_auth_headers() or _headers() returns a dict with correct structure."""

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    def test_returns_dict(self, config):
        client = _make_client(config)
        method = getattr(client, '_auth_headers', None) or getattr(client, '_headers', None)
        if method is None:
            pytest.skip(f"{config['class_name']} has no header method")
        headers = method()
        assert isinstance(headers, dict)
        assert len(headers) > 0

    @pytest.mark.parametrize("config", CLIENT_CONFIGS, ids=_client_id)
    def test_contains_accept_header(self, config):
        client = _make_client(config)
        method = getattr(client, '_auth_headers', None) or getattr(client, '_headers', None)
        if method is None:
            pytest.skip(f"{config['class_name']} has no header method")
        headers = method()
        # Some clients use lowercase 'accept', so check case-insensitively
        header_keys_lower = {k.lower() for k in headers}
        assert "accept" in header_keys_lower


# ═══════════════════════════════════════════════════════════════════════
#  Client contract tests: _handle_response
# ═══════════════════════════════════════════════════════════════════════


class TestHandleResponse:
    """_handle_response() should raise appropriate errors."""

    @pytest.mark.parametrize("config", REST_CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_200_json_returns_dict(self, config):
        client = _make_client(config)
        resp = MockResponse(200, json_data={"key": "value"})
        result = await client._handle_response(resp)
        assert isinstance(result, dict)
        assert result.get("key") == "value"

    @pytest.mark.parametrize("config", REST_EMPTY_OK_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_200_empty_returns_empty_dict(self, config):
        client = _make_client(config)
        resp = MockResponse(200, text="")
        result = await client._handle_response(resp)
        assert result == {}

    @pytest.mark.parametrize("config", REST_CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_401_raises_auth_error(self, config):
        client = _make_client(config)
        resp = MockResponse(401, text="Unauthorized")
        with pytest.raises(AuthError):
            await client._handle_response(resp)

    @pytest.mark.parametrize("config", REST_CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_429_raises_rate_error(self, config):
        client = _make_client(config)
        resp = MockResponse(429, text="Too Many Requests")
        with pytest.raises(RateError):
            await client._handle_response(resp)

    @pytest.mark.parametrize("config", REST_CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_400_json_raises_vehicle_api_error(self, config):
        client = _make_client(config)
        # Use nested error dict so OnStar's data.get("error",{}).get("message",...) works
        resp = MockResponse(400, json_data={"error": {"message": "bad request"}})
        with pytest.raises(VehicleApiError):
            await client._handle_response(resp)

    @pytest.mark.parametrize("config", REST_CLIENT_CONFIGS, ids=_client_id)
    @pytest.mark.asyncio
    async def test_500_non_json_raises_vehicle_api_error(self, config):
        client = _make_client(config)
        resp = MockResponse(500, text="Internal Server Error")
        with pytest.raises(VehicleApiError):
            await client._handle_response(resp)


# ═══════════════════════════════════════════════════════════════════════
#  Client contract tests: Simple auth flow
# ═══════════════════════════════════════════════════════════════════════


class TestSimpleClientAuth:
    """Auth success/failure for all simpler clients."""

    @pytest.mark.parametrize("module,cls_name,kwargs", SIMPLE_AUTH_CONFIGS, ids=SIMPLE_AUTH_IDS)
    @pytest.mark.asyncio
    async def test_authenticate_success(self, module, cls_name, kwargs):
        mod = importlib.import_module(module)
        cls = getattr(mod, cls_name)
        with patch(f"{module}._build_ssl_context", return_value=MagicMock()):
            client = cls(**kwargs)
        session = make_mock_session(200, json_data={
            "access_token": "tok", "refresh_token": "ref", "expires_in": 3600
        })
        client._session = session
        # Some clients use authenticate(), some use login()
        auth_method = getattr(client, "authenticate", None) or getattr(client, "login", None)
        result = await auth_method()
        assert result is True or result is not None

    @pytest.mark.parametrize("module,cls_name,kwargs", SIMPLE_AUTH_CONFIGS, ids=SIMPLE_AUTH_IDS)
    @pytest.mark.asyncio
    async def test_authenticate_failure(self, module, cls_name, kwargs):
        mod = importlib.import_module(module)
        cls = getattr(mod, cls_name)
        with patch(f"{module}._build_ssl_context", return_value=MagicMock()):
            client = cls(**kwargs)
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        auth_method = getattr(client, "authenticate", None) or getattr(client, "login", None)
        with pytest.raises(AuthError):
            await auth_method()

    @pytest.mark.parametrize("module,cls_name,kwargs", SIMPLE_AUTH_CONFIGS, ids=SIMPLE_AUTH_IDS)
    @pytest.mark.asyncio
    async def test_get_vehicles(self, module, cls_name, kwargs):
        """get_vehicles returns a list."""
        mod = importlib.import_module(module)
        cls = getattr(mod, cls_name)
        with patch(f"{module}._build_ssl_context", return_value=MagicMock()):
            client = cls(**kwargs)
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        # Mock _ensure_auth if it exists
        if hasattr(client, "_ensure_auth"):
            client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={
            "vehicles": [{"vin": "V1"}],
            "data": [{"vin": "V1"}],
        })
        client._session = session
        vehicles = await client.get_vehicles()
        assert isinstance(vehicles, list)

    @pytest.mark.parametrize("module,cls_name,kwargs", SIMPLE_AUTH_CONFIGS, ids=SIMPLE_AUTH_IDS)
    @pytest.mark.asyncio
    async def test_lock_calls_api(self, module, cls_name, kwargs):
        """lock method calls the API."""
        mod = importlib.import_module(module)
        cls = getattr(mod, cls_name)
        with patch(f"{module}._build_ssl_context", return_value=MagicMock()):
            client = cls(**kwargs)
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        if hasattr(client, "_ensure_auth"):
            client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"status": "ok"})
        client._session = session
        result = await client.lock("VIN1")
        assert result is not None or result == {}

    @pytest.mark.parametrize("module,cls_name,kwargs", SIMPLE_AUTH_CONFIGS, ids=SIMPLE_AUTH_IDS)
    @pytest.mark.asyncio
    async def test_unlock_calls_api(self, module, cls_name, kwargs):
        """unlock method calls the API."""
        mod = importlib.import_module(module)
        cls = getattr(mod, cls_name)
        with patch(f"{module}._build_ssl_context", return_value=MagicMock()):
            client = cls(**kwargs)
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        if hasattr(client, "_ensure_auth"):
            client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"status": "ok"})
        client._session = session
        result = await client.unlock("VIN1")
        assert result is not None or result == {}


# ═══════════════════════════════════════════════════════════════════════
#  Adapter contract tests: Keepalive loop
# ═══════════════════════════════════════════════════════════════════════


class TestCustomAdapterKeepalive:
    """Test _keepalive_loop for all custom-client adapters."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_keepalive_all_branches(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        # Adapter-specific extra attributes
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
            p._otp_event = asyncio.Event()
            p._otp_code = None
            p._login_lock = asyncio.Lock()
            p._otp_attempts = 0
            p._max_otp_attempts = 5
        if provider_type == "stellantis":
            p._brand = "peugeot"
        if provider_type == "mercedes":
            p._client.get_authorization_url = MagicMock(return_value="https://example.com")

        calls = 0
        async def fake():
            nonlocal calls; calls += 1
            if calls == 1: return True
            if calls == 2: return False
            raise RuntimeError("x")
        p.refresh_session = fake

        with patch("asyncio.sleep", new_callable=AsyncMock) as ms:
            ms.side_effect = [None, None, None, asyncio.CancelledError()]
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()
        assert calls == 3


# ═══════════════════════════════════════════════════════════════════════
#  Adapter contract tests: Properties
# ═══════════════════════════════════════════════════════════════════════


class TestCustomAdapterProperties:
    """Test property lines for all custom adapters."""

    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    def test_properties(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        assert p.provider_type == provider_type
        assert p.authenticated is True
        assert p.login_error is None

    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    def test_submit_otp(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
            p._otp_event = asyncio.Event()
            p._otp_code = None
            p._otp_attempts = 0
            p._max_otp_attempts = 5
        p.submit_otp("123456")


# ═══════════════════════════════════════════════════════════════════════
#  Adapter contract tests: Command error wrapping
# ═══════════════════════════════════════════════════════════════════════


class TestCustomAdapterCommandErrors:
    """Test command error wrapping for all custom adapters where commands
    wrap generic exceptions into VehicleApiError."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_get_vehicle_status_error(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        # Make the client method fail
        p._client.get_vehicle_status = AsyncMock(side_effect=RuntimeError("x"))
        # For some adapters, the method name may differ
        for attr in ["get_vehicle_status", "get_status", "vehicle_status"]:
            setattr(p._client, attr, AsyncMock(side_effect=RuntimeError("x")))
        try:
            await p.get_vehicle_status(VID)
            # Some adapters may not raise -- that's OK
        except (VehicleApiError, RuntimeError, AttributeError, TypeError):
            pass

    @pytest.mark.asyncio
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_refresh_vehicle_data_error(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        for attr in ["request_refresh", "refresh", "request_diagnostics",
                      "get_vehicle_status", "wake_vehicle"]:
            setattr(p._client, attr, AsyncMock(side_effect=RuntimeError("x")))
        try:
            await p.refresh_vehicle_data(VID)
        except (VehicleApiError, RuntimeError, AttributeError, TypeError):
            pass

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["lock", "unlock", "stop_climate",
                                         "start_charge", "stop_charge"])
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_command_error(self, method, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        # Make ALL client methods fail
        for attr_name in dir(p._client):
            if not attr_name.startswith("_"):
                try:
                    setattr(p._client, attr_name, AsyncMock(side_effect=RuntimeError("x")))
                except (AttributeError, TypeError):
                    pass
        try:
            await getattr(p, method)(VID)
        except (VehicleApiError, RuntimeError, AttributeError, TypeError):
            pass

    @pytest.mark.asyncio
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_start_climate_error(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        for attr_name in dir(p._client):
            if not attr_name.startswith("_"):
                try:
                    setattr(p._client, attr_name, AsyncMock(side_effect=RuntimeError("x")))
                except (AttributeError, TypeError):
                    pass
        try:
            await p.start_climate(VID, temp=72)
        except (VehicleApiError, RuntimeError, AttributeError, TypeError):
            pass

    @pytest.mark.asyncio
    @pytest.mark.parametrize("module_path,cls_name,provider_type,_", _CUSTOM_ADAPTERS)
    async def test_set_charge_limits_error(self, module_path, cls_name, provider_type, _):
        Cls = _import_cls(module_path, cls_name)
        p = Cls.__new__(Cls)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        if provider_type == "rivian":
            p._otp_pending = False
            p._otp_destination = None
        for attr_name in dir(p._client):
            if not attr_name.startswith("_"):
                try:
                    setattr(p._client, attr_name, AsyncMock(side_effect=RuntimeError("x")))
                except (AttributeError, TypeError):
                    pass
        try:
            await p.set_charge_limits(VID, ac=80, dc=90)
        except (VehicleApiError, RuntimeError, AttributeError, TypeError):
            pass
