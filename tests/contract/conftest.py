"""Contract test fixtures: parametrize across all 30+ VehicleProvider adapters.

Every test in tests/contract/ receives a ``provider_factory`` fixture that
builds an instance of each concrete provider using __new__ (bypassing __init__
so no real credentials are needed), then injects a fully-mocked underlying
client/API object.

Adding a new provider:
    1. Add an entry to ALL_PROVIDERS below.
    2. The contract tests will pick it up automatically on the next run.

Structure of each entry:
    {
        "id": "<provider_id>",          # string used as test ID
        "module": "providers.x.adapter",
        "class_name": "XProvider",
        "setup": callable(provider) -> None,  # inject mock client/api
    }
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.helpers.aiohttp_mocks import make_mock_session

# ── Setup helpers (one per provider family) ───────────────────────────

def _setup_custom_client(provider, mock_client: MagicMock) -> None:
    """Inject a mock client into a custom-HTTP-client provider."""
    provider._client = mock_client
    provider._authenticated = False
    provider._login_error = None


def _setup_rivian(provider) -> None:
    provider._authenticated = False
    provider._login_error = None
    provider._otp_pending = False
    provider._otp_destination = None
    provider._session = make_mock_session({})


def _setup_hyundai_kia(provider) -> None:
    provider._authenticated = False
    provider._login_error = None
    provider._brand_name = "hyundai_kia"
    provider._api = MagicMock()


def _setup_kia(provider) -> None:
    from providers.kia.auth import AuthManager

    mgr = AuthManager.__new__(AuthManager)
    mgr._encryption_key = None
    mgr.username = "u"
    mgr.password = "p"
    mgr.region = "US"
    mgr.vehicle_id = "VID"
    mgr._authenticated = False
    mgr._otp_pending = False
    mgr._login_error = None
    mgr._otp_destination = None
    mgr.client = _mock_kia_client()
    provider._auth = mgr
    provider._vehicle_id_filter = "VID"


def _mock_kia_client() -> MagicMock:
    c = MagicMock()
    c.get_vehicles = AsyncMock(return_value=[])
    c.get_cached_vehicle_status = AsyncMock(return_value={})
    c.lock = AsyncMock(return_value={"xid": "x"})
    c.unlock = AsyncMock(return_value={"xid": "x"})
    c.start_climate = AsyncMock(return_value={"xid": "x"})
    c.stop_climate = AsyncMock(return_value={"xid": "x"})
    c.start_charge = AsyncMock(return_value={"xid": "x"})
    c.stop_charge = AsyncMock(return_value={"xid": "x"})
    c.set_charge_limits = AsyncMock(return_value={})
    c.request_vehicle_data_sync = AsyncMock(return_value={"xid": "x"})
    c.check_last_action_finished = AsyncMock(return_value=True)
    c.close = AsyncMock()
    return c


def _setup_tesla_fleet(provider) -> None:
    provider._access_token = "fake-token"
    provider._refresh_token = "fake-refresh"
    provider._client_id = "cid"
    provider._client_secret = "csec"
    provider._fleet_region = "na"
    provider._authenticated = False
    provider._login_error = None
    provider._token_cache_path = ""
    provider._api = None


def _setup_teslapy(provider) -> None:
    provider._email = "test@example.com"
    provider._password = "pw"
    provider._authenticated = False
    provider._login_error = None
    provider._tesla = None
    provider._vehicles = []


def _setup_lib_provider(provider) -> None:
    """Generic setup for library-backed providers that store _api."""
    provider._authenticated = False
    provider._login_error = None
    provider._api = MagicMock()


def _setup_mock_session_provider(provider) -> None:
    """Generic setup for custom-HTTP-client providers."""
    provider._authenticated = False
    provider._login_error = None
    provider._session = make_mock_session({})


def _setup_demo(provider) -> None:
    provider._authenticated = True
    provider._login_error = None


# ── Provider registry ─────────────────────────────────────────────────
# Each entry: (id, module_path, class_name, setup_fn)
# The setup_fn receives the raw __new__ instance and must set all attrs
# that __init__ would have set (for the properties/methods under test).

ALL_PROVIDERS: list[tuple[str, str, str, Callable]] = [
    # Custom HTTP client providers
    ("ford",        "providers.ford.adapter",        "FordProvider",        _setup_mock_session_provider),
    ("mercedes",    "providers.mercedes.adapter",     "MercedesProvider",    _setup_mock_session_provider),
    ("volvo",       "providers.volvo.adapter",        "VolvoProvider",       _setup_mock_session_provider),
    ("polestar",    "providers.polestar.adapter",     "PolestarProvider",    _setup_mock_session_provider),
    ("toyota",      "providers.toyota.adapter",       "ToyotaProvider",      _setup_mock_session_provider),
    ("nissan",      "providers.nissan.adapter",       "NissanProvider",      _setup_mock_session_provider),
    ("honda",       "providers.honda.adapter",        "HondaProvider",       _setup_mock_session_provider),
    ("onstar",      "providers.onstar.adapter",       "OnStarProvider",      _setup_mock_session_provider),
    ("lucid",       "providers.lucid.adapter",        "LucidProvider",       _setup_mock_session_provider),
    ("byd",         "providers.byd.adapter",          "BydProvider",         _setup_mock_session_provider),
    ("nio",         "providers.nio.adapter",          "NioProvider",         _setup_mock_session_provider),
    ("xpeng",       "providers.xpeng.adapter",        "XpengProvider",       _setup_mock_session_provider),
    ("cupra",       "providers.cupra.adapter",        "CupraProvider",       _setup_mock_session_provider),
    ("seat",        "providers.seat.adapter",         "SeatProvider",        _setup_mock_session_provider),
    ("stellantis",  "providers.stellantis.adapter",   "StellantisProvider",  _setup_mock_session_provider),
    ("rivian",      "providers.rivian.adapter",       "RivianProvider",      _setup_rivian),
    ("mazda",       "providers.mazda.adapter",        "MazdaProvider",       _setup_mock_session_provider),
    ("jlr",         "providers.jlr.adapter",          "JlrProvider",         _setup_mock_session_provider),
    # Library-backed providers
    ("tesla_fleet", "providers.tesla.adapter",        "TeslaProvider",       _setup_tesla_fleet),
    ("bmw",         "providers.bmw.adapter",          "BmwProvider",         _setup_lib_provider),
    ("renault",     "providers.renault.adapter",      "RenaultProvider",     _setup_lib_provider),
    ("skoda",       "providers.skoda.adapter",        "SkodaProvider",       _setup_lib_provider),
    ("volkswagen",  "providers.volkswagen.adapter",   "VolkswagenProvider",  _setup_lib_provider),
    ("porsche",     "providers.porsche.adapter",      "PorscheProvider",     _setup_lib_provider),
    ("subaru",      "providers.subaru.adapter",       "SubaruProvider",      _setup_lib_provider),
    ("audi",        "providers.audi.adapter",         "AudiProvider",        _setup_lib_provider),
    # Composite / special providers
    ("kia",         "providers.kia.adapter",          "KiaProvider",         _setup_kia),
    ("hyundai_kia", "providers.hyundai_kia.adapter",  "HyundaiKiaProvider",  _setup_hyundai_kia),
    ("demo",        "providers.demo.provider",         "DemoProvider",        _setup_demo),
]

_PROVIDER_IDS = [p[0] for p in ALL_PROVIDERS]


def _build_provider(module_path: str, class_name: str, setup_fn: Callable) -> Any:
    """Import and instantiate a provider via __new__, then call setup_fn."""
    import importlib
    mod = importlib.import_module(module_path)
    cls = getattr(mod, class_name)
    instance = cls.__new__(cls)
    setup_fn(instance)
    return instance


@pytest.fixture(params=ALL_PROVIDERS, ids=_PROVIDER_IDS)
def provider_instance(request):
    """Yield a fully-set-up instance of each VehicleProvider subclass."""
    _id, module_path, class_name, setup_fn = request.param
    return _build_provider(module_path, class_name, setup_fn)
