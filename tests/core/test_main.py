"""Tests for main.py startup, error handlers, helpers, and auth endpoints.

Covers provider registration, custom exception handlers, _get_provider()
validation, provider auth login/OTP endpoints, _background_auth(), and
shutdown lifecycle.
"""

from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio


async def _confirm_headers(app_client, action: str, params: dict | None = None) -> dict[str, str]:
    intent = await app_client.post(
        "/vehicles/TEST123/intent",
        headers=WRITE_AUTH_HEADER,
        json={"action": action, "params": params or {}},
    )
    assert intent.status_code == 200
    intent_data = intent.json()

    approved = await app_client.post(
        f"/vehicles/TEST123/intent/{intent_data['intent_id']}/approve",
        headers=WRITE_AUTH_HEADER,
        json={"approval_method": intent_data["policy"]},
    )
    assert approved.status_code == 200
    return {**WRITE_AUTH_HEADER, "X-Confirm-Token": approved.json()["confirm_token"]}


@pytest.fixture(autouse=True)
def _restore_kia_provider_properties():
    """Save and restore KiaProvider class-level property descriptors.

    Some tests use `type(provider).login_error = PropertyMock(...)` which
    permanently replaces the class property. This fixture ensures cleanup.
    """
    try:
        from providers.kia.adapter import KiaProvider

        saved = {}
        for attr in (
            "authenticated",
            "otp_pending",
            "otp_destination",
            "login_error",
            "provider_type",
        ):
            if attr in KiaProvider.__dict__:
                saved[attr] = KiaProvider.__dict__[attr]
        yield
        for attr, descriptor in saved.items():
            setattr(KiaProvider, attr, descriptor)
        # Remove any PropertyMock-added attrs not in original
        for attr in (
            "authenticated",
            "otp_pending",
            "otp_destination",
            "login_error",
            "provider_type",
        ):
            if attr not in saved and attr in KiaProvider.__dict__:
                delattr(KiaProvider, attr)
    except ImportError:
        yield


# ====================================================================
# 5A — Provider registration (parametrized)
# ====================================================================


def _make_mock_provider(provider_type: str) -> MagicMock:
    """Create a minimal mock VehicleProvider."""
    p = MagicMock()
    p.provider_type = provider_type
    p.authenticated = True
    p.otp_pending = False
    p.otp_destination = None
    p.login_error = None
    p.authenticate = AsyncMock(return_value=True)
    p.start_keepalive = AsyncMock()
    p.get_vehicles = AsyncMock(return_value=[])
    p.close = AsyncMock()
    return p


def _build_mock_settings(**overrides):
    """Build a MagicMock that mimics the Settings object for startup() tests.

    All provider username/config attributes default to "" and all getter
    methods return "fake-password" unless overridden.
    """
    mock_settings = MagicMock()

    # All provider username / trigger attributes default to empty string
    provider_attrs = [
        "ford_username",
        "bmw_username",
        "rivian_username",
        "mercedes_client_id",
        "hyundai_kia_username",
        "renault_username",
        "subaru_username",
        "volkswagen_username",
        "mazda_email",
        "porsche_username",
        "skoda_username",
        "jlr_username",
        "audi_username",
        "onstar_username",
        "volvo_username",
        "polestar_username",
        "toyota_username",
        "nissan_username",
        "honda_username",
        "stellantis_username",
        "cupra_username",
        "seat_username",
        "lucid_username",
        "byd_username",
        "nio_username",
        "xpeng_username",
        "kia_username",
        "kia_username_encrypted",
        "tesla_access_token",
        "tesla_username",
        "acura_username",
        "acura_username_encrypted",
        "bmw_region",
        "hyundai_kia_brand",
        "hyundai_kia_region",
        "renault_locale",
        "renault_account_id",
        "subaru_device_id",
        "subaru_device_name",
        "mazda_region",
        "audi_country",
        "ford_vin",
        "onstar_vin",
        "volvo_vcc_api_key",
        "toyota_region",
        "nissan_region",
        "honda_region",
        "stellantis_brand",
        "stellantis_client_id",
        "rivian_otp_notify_type",
        "token_persist_path",
    ]
    for attr in provider_attrs:
        setattr(mock_settings, attr, "")

    mock_settings.demo_enabled = False

    # All getter methods return "fake-password" by default
    getter_methods = [
        "get_kia_username",
        "get_password",
        "get_kia_otp_notify_type",
        "get_kia_vehicle_id",
        "get_tesla_access_token",
        "get_tesla_username",
        "get_tesla_password",
        "get_acura_username",
        "get_acura_password",
        "get_bmw_password",
        "get_hyundai_kia_password",
        "get_hyundai_kia_pin",
        "get_renault_password",
        "get_subaru_password",
        "get_subaru_pin",
        "get_volkswagen_password",
        "get_mazda_password",
        "get_porsche_password",
        "get_skoda_password",
        "get_jlr_password",
        "get_audi_password",
        "get_audi_spin",
        "get_ford_password",
        "get_onstar_password",
        "get_onstar_pin",
        "get_mercedes_client_secret",
        "get_mercedes_access_token",
        "get_mercedes_refresh_token",
        "get_volvo_password",
        "get_polestar_password",
        "get_toyota_password",
        "get_nissan_password",
        "get_honda_password",
        "get_stellantis_password",
        "get_stellantis_client_secret",
        "get_rivian_password",
        "get_cupra_password",
        "get_seat_password",
        "get_lucid_password",
        "get_byd_password",
        "get_nio_password",
        "get_xpeng_password",
        # username / email getters — all default to "" to skip registration
        "get_stellantis_username",
        "get_bmw_username",
        "get_hyundai_kia_username",
        "get_renault_username",
        "get_subaru_username",
        "get_volkswagen_username",
        "get_mazda_email",
        "get_porsche_username",
        "get_skoda_username",
        "get_jlr_username",
        "get_audi_username",
        "get_ford_username",
        "get_onstar_username",
        "get_volvo_username",
        "get_polestar_username",
        "get_toyota_username",
        "get_nissan_username",
        "get_honda_username",
        "get_rivian_username",
        "get_cupra_username",
        "get_seat_username",
        "get_lucid_username",
        "get_byd_username",
        "get_nio_username",
        "get_xpeng_username",
        "get_tesla_refresh_token",
        "get_tesla_client_id",
        "get_tesla_client_secret",
    ]
    for method in getter_methods:
        setattr(mock_settings, method, MagicMock(return_value="fake-password"))

    # By default, these getters return "" to skip registration
    mock_settings.get_kia_username.return_value = ""
    mock_settings.get_tesla_access_token.return_value = ""
    mock_settings.get_tesla_username.return_value = ""
    mock_settings.get_acura_username.return_value = ""
    mock_settings.get_stellantis_username.return_value = ""
    mock_settings.get_bmw_username.return_value = ""
    mock_settings.get_hyundai_kia_username.return_value = ""
    mock_settings.get_renault_username.return_value = ""
    mock_settings.get_subaru_username.return_value = ""
    mock_settings.get_volkswagen_username.return_value = ""
    mock_settings.get_mazda_email.return_value = ""
    mock_settings.get_porsche_username.return_value = ""
    mock_settings.get_skoda_username.return_value = ""
    mock_settings.get_jlr_username.return_value = ""
    mock_settings.get_audi_username.return_value = ""
    mock_settings.get_ford_username.return_value = ""
    mock_settings.get_onstar_username.return_value = ""
    mock_settings.get_volvo_username.return_value = ""
    mock_settings.get_polestar_username.return_value = ""
    mock_settings.get_toyota_username.return_value = ""
    mock_settings.get_nissan_username.return_value = ""
    mock_settings.get_honda_username.return_value = ""
    mock_settings.get_rivian_username.return_value = ""
    mock_settings.get_cupra_username.return_value = ""
    mock_settings.get_seat_username.return_value = ""
    mock_settings.get_lucid_username.return_value = ""
    mock_settings.get_byd_username.return_value = ""
    mock_settings.get_nio_username.return_value = ""
    mock_settings.get_xpeng_username.return_value = ""
    mock_settings.get_tesla_refresh_token.return_value = ""
    mock_settings.get_tesla_client_id.return_value = ""
    mock_settings.get_tesla_client_secret.return_value = ""

    # Apply caller overrides — also mirror username/email attributes to their getters
    # (main.py reads via get_*() methods, not direct attribute access)
    for key, value in overrides.items():
        setattr(mock_settings, key, value)
        getter_name = f"get_{key}"
        existing_getter = getter_methods  # already set above
        if getter_name in existing_getter:
            getattr(mock_settings, getter_name).return_value = value

    return mock_settings


@pytest.mark.parametrize(
    "provider_name, config_attr, config_value, adapter_module, adapter_class",
    [
        (
            "ford",
            "ford_username",
            "ford@example.com",
            "providers.ford.adapter",
            "FordProvider",
        ),
        (
            "tesla",
            # Tesla uses the getter get_tesla_access_token rather than a simple attr
            None,
            "fake-tesla-token",
            "providers.tesla.adapter",
            "TeslaProvider",
        ),
        (
            "bmw",
            "bmw_username",
            "bmw@example.com",
            "providers.bmw.adapter",
            "BmwProvider",
        ),
        (
            "rivian",
            "rivian_username",
            "rivian@example.com",
            "providers.rivian.adapter",
            "RivianProvider",
        ),
        (
            "mercedes",
            "mercedes_client_id",
            "merc-client-id",
            "providers.mercedes.adapter",
            "MercedesProvider",
        ),
    ],
    ids=["ford", "tesla", "bmw", "rivian", "mercedes"],
)
async def test_provider_registration(
    provider_name,
    config_attr,
    config_value,
    adapter_module,
    adapter_class,
):
    """Setting a provider config causes register_provider() to be called during startup."""
    import sys

    import uniclaw.main as main_mod

    mock_provider_instance = _make_mock_provider(provider_name)
    mock_cls = MagicMock(return_value=mock_provider_instance)

    # Build a mock settings with all providers disabled
    mock_settings_overrides = {}

    # Set the one config we actually want
    if config_attr is not None:
        mock_settings_overrides[config_attr] = config_value

    # For Tesla, we need to mock the getter
    if provider_name == "tesla":
        tesla_getter = MagicMock(return_value=config_value)
        mock_settings_overrides["get_tesla_access_token"] = tesla_getter

    mock_settings = _build_mock_settings(**mock_settings_overrides)

    # Create a mock module with the mock class
    mock_module = MagicMock()
    setattr(mock_module, adapter_class, mock_cls)
    sys.modules[adapter_module] = mock_module

    with (
        patch.object(main_mod, "settings", mock_settings),
        patch("asyncio.create_task"),
    ):
        try:
            # Run startup
            await main_mod.startup()

            # Check that the provider was registered
            assert main_mod.registry is not None
            # Tesla Fleet API is registered as "tesla_fleet"
            if provider_name == "tesla":
                assert "tesla_fleet" in main_mod.registry._providers
            else:
                assert provider_name in main_mod.registry._providers
        finally:
            # Clean up the mock module
            sys.modules.pop(adapter_module, None)
            # Reset registry
            main_mod.registry = None


async def test_demo_provider_registration():
    """When DEMO_ENABLED=true, DemoProvider is registered."""
    import uniclaw.main as main_mod

    mock_settings = _build_mock_settings(demo_enabled=True)

    with (
        patch.object(main_mod, "settings", mock_settings),
        patch("asyncio.create_task"),
    ):
        try:
            await main_mod.startup()
            assert main_mod.registry is not None
            assert "demo" in main_mod.registry._providers
        finally:
            main_mod.registry = None


async def test_no_provider_registration_when_config_empty():
    """When no provider configs are set, no providers are registered."""
    import uniclaw.main as main_mod

    mock_settings = _build_mock_settings()

    with (
        patch.object(main_mod, "settings", mock_settings),
        patch("asyncio.create_task"),
    ):
        try:
            await main_mod.startup()
            assert main_mod.registry is not None
            assert len(main_mod.registry._providers) == 0
        finally:
            main_mod.registry = None


# ====================================================================
# 5B — Error handlers
# ====================================================================


async def test_error_handler_auth_error(app_client, mock_registry):
    """AuthError raised by provider returns 401 with auth_error body."""
    from uniclaw.errors import AuthError

    provider = mock_registry._providers["kia"]
    provider.get_vehicle_status = AsyncMock(side_effect=AuthError("Token expired"))

    resp = await app_client.get("/vehicles/TEST123/status", headers=AUTH_HEADER)
    assert resp.status_code == 401
    data = resp.json()
    assert data["error"] == "auth_error"
    assert "Token expired" in data["message"]
    assert "hint" in data


async def test_error_handler_rate_error(app_client, mock_registry):
    """RateError raised by provider returns 429 with rate_limited body."""
    from uniclaw.errors import RateError

    provider = mock_registry._providers["kia"]
    provider.get_vehicle_status = AsyncMock(side_effect=RateError("Too many requests"))

    resp = await app_client.get("/vehicles/TEST123/status", headers=AUTH_HEADER)
    assert resp.status_code == 429
    data = resp.json()
    assert data["error"] == "rate_limited"
    assert "Too many requests" in data["message"]
    assert "hint" in data


async def test_error_handler_action_in_progress(app_client, mock_registry):
    """ActionAlreadyInProgressError returns 409."""
    from uniclaw.errors import ActionAlreadyInProgressError

    provider = mock_registry._providers["kia"]
    provider.lock = AsyncMock(side_effect=ActionAlreadyInProgressError("Lock already pending"))

    headers = await _confirm_headers(app_client, "lock")
    resp = await app_client.post("/vehicles/TEST123/lock", headers=headers)
    assert resp.status_code == 409
    data = resp.json()
    assert data["error"] == "action_in_progress"
    assert "Lock already pending" in data["message"]
    assert "hint" in data


async def test_error_handler_vehicle_not_found(app_client, mock_registry):
    """VehicleNotFoundError raised by registry returns 404."""

    # Access a vehicle_id not in the registry
    resp = await app_client.get("/vehicles/NONEXISTENT/status", headers=AUTH_HEADER)
    assert resp.status_code == 404
    data = resp.json()
    assert data["error"] == "vehicle_not_found"


async def test_error_handler_provider_not_found(app_client, mock_registry):
    """ProviderNotFoundError returns 404 for unknown provider."""
    resp = await app_client.get("/providers/nonexistent/auth/status", headers=AUTH_HEADER)
    assert resp.status_code == 404
    data = resp.json()
    assert data["error"] == "provider_not_found"


async def test_error_handler_vehicle_api_error(app_client, mock_registry):
    """VehicleApiError returns 502."""
    from uniclaw.errors import VehicleApiError

    provider = mock_registry._providers["kia"]
    provider.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("Upstream API failure"))

    resp = await app_client.get("/vehicles/TEST123/status", headers=AUTH_HEADER)
    assert resp.status_code == 502
    data = resp.json()
    assert data["error"] == "vehicle_api_error"
    assert "Upstream API failure" in data["message"]


# ====================================================================
# 5C — _get_provider() helper
# ====================================================================


async def test_get_provider_invalid_id_empty(app_client):
    """Empty vehicle_id returns 400."""
    # The route itself requires a path parameter, but we can call _get_provider directly
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    with pytest.raises(Exception) as exc_info:
        await _get_provider("", reg)
    assert exc_info.value.status_code == 400
    assert "Invalid vehicle ID format" in exc_info.value.detail


async def test_get_provider_invalid_id_special_chars(app_client):
    """Vehicle ID with special characters returns 400."""
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    with pytest.raises(Exception) as exc_info:
        await _get_provider("../etc/passwd", reg)
    assert exc_info.value.status_code == 400
    assert "Invalid vehicle ID format" in exc_info.value.detail


async def test_get_provider_invalid_id_spaces(app_client):
    """Vehicle ID with spaces returns 400."""
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    with pytest.raises(Exception) as exc_info:
        await _get_provider("has spaces", reg)
    assert exc_info.value.status_code == 400
    assert "Invalid vehicle ID format" in exc_info.value.detail


async def test_get_provider_invalid_id_sql_injection(app_client):
    """Vehicle ID with SQL injection characters returns 400."""
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.registry import VehicleRegistry

    reg = VehicleRegistry()
    with pytest.raises(Exception) as exc_info:
        await _get_provider("'; DROP TABLE--", reg)
    assert exc_info.value.status_code == 400


async def test_get_provider_vehicle_not_found(app_client):
    """Valid format but unknown vehicle_id raises VehicleNotFoundError."""
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.registry import VehicleNotFoundError, VehicleRegistry

    reg = VehicleRegistry()
    with pytest.raises(VehicleNotFoundError):
        await _get_provider("UNKNOWN_VEHICLE", reg)


async def test_get_provider_authenticated(app_client, mock_registry):
    """If provider is already authenticated, return it directly."""
    from uniclaw.deps import get_provider as _get_provider

    provider = mock_registry._providers["kia"]
    type(provider).authenticated = PropertyMock(return_value=True)

    result = await _get_provider("TEST123", mock_registry)
    assert result is provider


async def test_get_provider_not_authenticated_auth_succeeds(app_client, mock_registry):
    """If provider is not authenticated, authenticate() succeeds, return provider."""
    from uniclaw.deps import get_provider as _get_provider

    provider = mock_registry._providers["kia"]
    # First call: not authenticated. After authenticate(), authenticated = True
    auth_states = iter([False, True])
    type(provider).authenticated = PropertyMock(side_effect=lambda: next(auth_states))
    provider.authenticate = AsyncMock(return_value=True)

    result = await _get_provider("TEST123", mock_registry)
    assert result is provider
    provider.authenticate.assert_called_once()


async def test_get_provider_not_authenticated_otp_pending(app_client, mock_registry):
    """If provider not authenticated and OTP is pending, raise 401 with OTP details."""
    from uniclaw.deps import get_provider as _get_provider

    provider = mock_registry._providers["kia"]
    type(provider).authenticated = PropertyMock(return_value=False)
    provider.authenticate = AsyncMock(return_value=False)
    type(provider).otp_pending = PropertyMock(return_value=True)
    type(provider).otp_destination = PropertyMock(return_value="EMAIL")
    type(provider).provider_type = PropertyMock(return_value="kia")

    with pytest.raises(Exception) as exc_info:
        await _get_provider("TEST123", mock_registry)
    assert exc_info.value.status_code == 401
    assert "OTP required" in exc_info.value.detail


async def test_get_provider_not_authenticated_auth_fails(app_client, mock_registry):
    """If authenticate fails and no OTP pending, raise 401 Not authenticated."""
    from uniclaw.deps import get_provider as _get_provider

    provider = mock_registry._providers["kia"]
    type(provider).authenticated = PropertyMock(return_value=False)
    provider.authenticate = AsyncMock(return_value=False)
    type(provider).otp_pending = PropertyMock(return_value=False)

    with pytest.raises(Exception) as exc_info:
        await _get_provider("TEST123", mock_registry)
    assert exc_info.value.status_code == 401
    assert "Not authenticated" in exc_info.value.detail


async def test_get_provider_valid_id_with_hyphens_underscores(app_client, mock_registry):
    """Vehicle IDs with hyphens and underscores are valid."""
    from uniclaw.deps import get_provider as _get_provider
    from uniclaw.provider import VehicleInfo

    # Add a vehicle with hyphens and underscores
    mock_registry._vehicles["my-vehicle_123"] = "kia"
    mock_registry._vehicle_info["my-vehicle_123"] = VehicleInfo(
        id="my-vehicle_123",
        name="Test Car",
        model="EV9",
        year="2024",
        provider_type="kia",
    )

    provider = mock_registry._providers["kia"]
    type(provider).authenticated = PropertyMock(return_value=True)

    result = await _get_provider("my-vehicle_123", mock_registry)
    assert result is provider


# ====================================================================
# 5D — Provider auth endpoints
# ====================================================================


async def test_provider_login_success(app_client, mock_registry):
    """POST /providers/{id}/auth/login — success path."""
    provider = mock_registry._providers["kia"]
    provider.authenticate = AsyncMock(return_value=True)

    # Mock discover_vehicles to avoid side effects
    with patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock):
        resp = await app_client.post("/providers/kia/auth/login", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "authenticated"


async def test_provider_login_otp_pending(app_client, mock_registry):
    """POST /providers/{id}/auth/login — OTP pending path."""
    provider = mock_registry._providers["kia"]
    provider.authenticate = AsyncMock(return_value=False)
    type(provider).otp_pending = PropertyMock(return_value=True)
    type(provider).otp_destination = PropertyMock(return_value="EMAIL")

    resp = await app_client.post("/providers/kia/auth/login", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "otp_pending"
    assert data["otp_destination"] == "EMAIL"
    assert "/providers/kia/auth/otp" in data["message"]


async def test_provider_login_failure(app_client, mock_registry):
    """POST /providers/{id}/auth/login — auth failure returns 401."""
    provider = mock_registry._providers["kia"]
    provider.authenticate = AsyncMock(return_value=False)
    type(provider).otp_pending = PropertyMock(return_value=False)
    type(provider).login_error = PropertyMock(return_value="Bad credentials")

    resp = await app_client.post("/providers/kia/auth/login", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 401
    data = resp.json()
    assert "Bad credentials" in data["detail"]


async def test_provider_login_failure_no_error_message(app_client, mock_registry):
    """POST /providers/{id}/auth/login — failure with no login_error falls back."""
    provider = mock_registry._providers["kia"]
    provider.authenticate = AsyncMock(return_value=False)
    type(provider).otp_pending = PropertyMock(return_value=False)
    type(provider).login_error = PropertyMock(return_value=None)

    resp = await app_client.post("/providers/kia/auth/login", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 401
    data = resp.json()
    assert "Login failed" in data["detail"]


async def test_provider_login_discovers_vehicles(app_client, mock_registry):
    """POST /providers/{id}/auth/login calls discover_vehicles on success."""
    provider = mock_registry._providers["kia"]
    provider.authenticate = AsyncMock(return_value=True)

    with patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock) as mock_discover:
        resp = await app_client.post("/providers/kia/auth/login", headers=WRITE_AUTH_HEADER)

    assert resp.status_code == 200
    mock_discover.assert_called_once_with("kia")


async def test_provider_otp_success(app_client, mock_registry):
    """POST /providers/{id}/auth/otp — OTP verified, auth complete."""
    provider = mock_registry._providers["kia"]
    type(provider).otp_pending = PropertyMock(return_value=True)
    type(provider).authenticated = PropertyMock(return_value=True)
    provider.submit_otp = MagicMock()
    provider.start_keepalive = AsyncMock()

    with (
        patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock),
        patch("asyncio.sleep", new_callable=AsyncMock),
    ):
        resp = await app_client.post(
            "/providers/kia/auth/otp",
            headers=WRITE_AUTH_HEADER,
            json={"code": "123456"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "authenticated"
    assert "OTP verified" in data["message"]
    provider.submit_otp.assert_called_once_with("123456")


async def test_provider_otp_processing(app_client, mock_registry):
    """POST /providers/{id}/auth/otp — OTP submitted but not yet verified."""
    provider = mock_registry._providers["kia"]
    type(provider).otp_pending = PropertyMock(return_value=True)
    type(provider).authenticated = PropertyMock(return_value=False)
    provider.submit_otp = MagicMock()

    with patch("asyncio.sleep", new_callable=AsyncMock):
        resp = await app_client.post(
            "/providers/kia/auth/otp",
            headers=WRITE_AUTH_HEADER,
            json={"code": "123456"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "processing"
    assert "in progress" in data["message"]


async def test_provider_otp_no_pending(app_client, mock_registry):
    """POST /providers/{id}/auth/otp without pending OTP returns 400."""
    provider = mock_registry._providers["kia"]
    type(provider).otp_pending = PropertyMock(return_value=False)

    resp = await app_client.post(
        "/providers/kia/auth/otp",
        headers=WRITE_AUTH_HEADER,
        json={"code": "123456"},
    )

    assert resp.status_code == 400
    data = resp.json()
    assert "No OTP is pending" in data["detail"]


async def test_provider_otp_invalid_code_too_short(app_client, mock_registry):
    """POST /providers/{id}/auth/otp with code that is too short returns 422."""
    resp = await app_client.post(
        "/providers/kia/auth/otp",
        headers=WRITE_AUTH_HEADER,
        json={"code": "12"},
    )
    assert resp.status_code == 422


async def test_provider_otp_calls_start_keepalive(app_client, mock_registry):
    """On successful OTP auth, start_keepalive and discover_vehicles are called."""
    provider = mock_registry._providers["kia"]
    type(provider).otp_pending = PropertyMock(return_value=True)
    type(provider).authenticated = PropertyMock(return_value=True)
    provider.submit_otp = MagicMock()
    provider.start_keepalive = AsyncMock()

    with (
        patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock) as mock_discover,
        patch("asyncio.sleep", new_callable=AsyncMock),
    ):
        resp = await app_client.post(
            "/providers/kia/auth/otp",
            headers=WRITE_AUTH_HEADER,
            json={"code": "654321"},
        )

    assert resp.status_code == 200
    provider.start_keepalive.assert_called_once()
    mock_discover.assert_called_once_with("kia")


async def test_provider_login_not_found(app_client, mock_registry):
    """POST /providers/{id}/auth/login for unknown provider returns 404."""
    resp = await app_client.post("/providers/nonexistent/auth/login", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 404
    data = resp.json()
    assert data["error"] == "provider_not_found"


async def test_provider_otp_not_found(app_client, mock_registry):
    """POST /providers/{id}/auth/otp for unknown provider returns 404."""
    resp = await app_client.post(
        "/providers/nonexistent/auth/otp",
        headers=WRITE_AUTH_HEADER,
        json={"code": "123456"},
    )
    assert resp.status_code == 404
    data = resp.json()
    assert data["error"] == "provider_not_found"


async def test_tesla_authenticate_oauth_required(app_client, mock_registry):
    """POST /providers/tesla_personal/auth/authenticate returns oauth_required when stdin flow fails."""
    tesla_provider = MagicMock()
    tesla_provider.authenticate = AsyncMock(return_value=False)
    tesla_provider.login_error = "EOF when reading a line"
    tesla_provider.get_oauth_authorization_url = MagicMock(
        return_value="https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi"
    )
    mock_registry.register_provider("tesla_personal", tesla_provider)

    resp = await app_client.post(
        "/providers/tesla_personal/auth/authenticate",
        headers=WRITE_AUTH_HEADER,
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "oauth_required"
    assert data["provider_id"] == "tesla_personal"
    assert data["authorization_url"].startswith("https://auth.tesla.com/")


async def test_tesla_authenticate_callback_success(app_client, mock_registry):
    """POST /providers/tesla_personal/auth/authenticate completes with callback URL."""
    tesla_provider = MagicMock()
    tesla_provider.complete_oauth_callback = AsyncMock(return_value=True)
    tesla_provider.authenticate = AsyncMock(return_value=False)
    tesla_provider.login_error = None
    mock_registry.register_provider("tesla_personal", tesla_provider)

    with patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock) as mock_discover:
        resp = await app_client.post(
            "/providers/tesla_personal/auth/authenticate",
            headers=WRITE_AUTH_HEADER,
            json={"callback_url": "https://auth.tesla.com/void/callback?code=test-code"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "authenticated"
    assert data["provider_id"] == "tesla_personal"
    tesla_provider.complete_oauth_callback.assert_called_once()
    tesla_provider.authenticate.assert_not_called()
    mock_discover.assert_called_once_with("tesla_personal")


async def test_tesla_authenticate_callback_state_mismatch_returns_oauth_required(
    app_client, mock_registry
):
    """State mismatch during callback should return a fresh OAuth URL for retry."""
    tesla_provider = MagicMock()
    tesla_provider.complete_oauth_callback = AsyncMock(
        side_effect=Exception(
            "(mismatching_state) CSRF Warning! State not equal in request and response."
        )
    )
    tesla_provider.get_oauth_authorization_url = MagicMock(
        return_value="https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi"
    )
    tesla_provider.authenticate = AsyncMock(return_value=False)
    tesla_provider.login_error = None
    mock_registry.register_provider("tesla_personal", tesla_provider)

    resp = await app_client.post(
        "/providers/tesla_personal/auth/authenticate",
        headers=WRITE_AUTH_HEADER,
        json={
            "callback_url": "https://auth.tesla.com/void/callback?code=test-code&state=stale-state"
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "oauth_required"
    assert data["provider_id"] == "tesla_personal"
    assert data["authorization_url"].startswith("https://auth.tesla.com/")
    tesla_provider.get_oauth_authorization_url.assert_called_once()


async def test_tesla_authenticate_force_oauth_includes_login_prompt(app_client, mock_registry):
    """force_oauth should return an authorization URL that forces Tesla login prompt."""
    tesla_provider = MagicMock()
    tesla_provider.get_oauth_authorization_url = MagicMock(
        return_value="https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi&state=test"
    )
    tesla_provider.authenticate = AsyncMock(return_value=True)
    tesla_provider.login_error = None
    mock_registry.register_provider("tesla_personal", tesla_provider)

    resp = await app_client.post(
        "/providers/tesla_personal/auth/authenticate",
        headers=WRITE_AUTH_HEADER,
        json={"force_oauth": True},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "oauth_required"
    assert "prompt=login" in data["authorization_url"]
    assert "max_age=0" in data["authorization_url"]
    tesla_provider.authenticate.assert_not_called()


async def test_tesla_authenticate_autoregisters_when_missing(app_client, mock_registry):
    """Tesla auth endpoint should auto-register tesla_personal in clean-start state."""
    tesla_provider = MagicMock()
    tesla_provider.authenticate = AsyncMock(return_value=False)
    tesla_provider.login_error = "EOF when reading a line"
    tesla_provider.get_oauth_authorization_url = MagicMock(
        return_value="https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi"
    )

    with patch("providers.tesla.teslapy_adapter.TeslaPyProvider", return_value=tesla_provider):
        resp = await app_client.post(
            "/providers/tesla_personal/auth/authenticate",
            headers=WRITE_AUTH_HEADER,
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "oauth_required"
    assert data["provider_id"] == "tesla_personal"
    assert data["authorization_url"].startswith("https://auth.tesla.com/")


async def test_tesla_authenticate_callback_failure_returns_500(app_client, mock_registry):
    """Non-state callback failures should bubble as server error for visibility."""
    tesla_provider = MagicMock()
    tesla_provider.complete_oauth_callback = AsyncMock(
        side_effect=Exception("token exchange failed")
    )
    tesla_provider.authenticate = AsyncMock(return_value=False)
    tesla_provider.login_error = None
    mock_registry.register_provider("tesla_personal", tesla_provider)

    resp = await app_client.post(
        "/providers/tesla_personal/auth/authenticate",
        headers=WRITE_AUTH_HEADER,
        json={"callback_url": "https://auth.tesla.com/void/callback?code=test-code&state=ok"},
    )

    assert resp.status_code == 500
    assert "Authentication failed" in resp.json()["detail"]


async def test_tesla_authenticate_success_discovers_vehicles(app_client, mock_registry):
    """Successful default authenticate flow should trigger discovery."""
    tesla_provider = MagicMock()
    tesla_provider.authenticate = AsyncMock(return_value=True)
    tesla_provider.login_error = None
    mock_registry.register_provider("tesla_personal", tesla_provider)

    with patch.object(mock_registry, "discover_vehicles", new_callable=AsyncMock) as mock_discover:
        resp = await app_client.post(
            "/providers/tesla_personal/auth/authenticate",
            headers=WRITE_AUTH_HEADER,
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "authenticated"
    assert data["provider_id"] == "tesla_personal"
    mock_discover.assert_called_once_with("tesla_personal")


# ====================================================================
# 5E — Background auth + shutdown
# ====================================================================


async def test_background_auth_success():
    """_background_auth() calls registry.authenticate_all()."""
    import uniclaw.main as main_mod

    mock_reg = MagicMock()
    mock_reg.authenticate_all = AsyncMock()

    original_registry = main_mod.registry
    main_mod.registry = mock_reg
    try:
        await main_mod._background_auth()
        mock_reg.authenticate_all.assert_called_once()
    finally:
        main_mod.registry = original_registry


async def test_background_auth_exception_logged():
    """_background_auth() logs error on exception, does not re-raise."""
    import uniclaw.main as main_mod

    mock_reg = MagicMock()
    mock_reg.authenticate_all = AsyncMock(side_effect=Exception("Connection refused"))

    original_registry = main_mod.registry
    main_mod.registry = mock_reg
    try:
        with patch.object(main_mod.logger, "error") as mock_log:
            # Should NOT raise
            await main_mod._background_auth()
            mock_log.assert_called_once()
            assert "Background authentication failed" in mock_log.call_args[0][0]
    finally:
        main_mod.registry = original_registry


async def test_shutdown_calls_close_all():
    """shutdown() calls registry.close_all()."""
    import uniclaw.main as main_mod

    mock_reg = MagicMock()
    mock_reg.close_all = AsyncMock()

    original_registry = main_mod.registry
    main_mod.registry = mock_reg
    try:
        await main_mod.shutdown()
        mock_reg.close_all.assert_called_once()
    finally:
        main_mod.registry = original_registry


async def test_shutdown_handles_none_registry():
    """shutdown() handles registry being None gracefully."""
    import uniclaw.main as main_mod

    original_registry = main_mod.registry
    main_mod.registry = None
    try:
        # Should not raise
        await main_mod.shutdown()
    finally:
        main_mod.registry = original_registry


async def test_startup_creates_background_auth_task():
    """startup() creates a background task for _background_auth."""
    import uniclaw.main as main_mod

    mock_settings = _build_mock_settings()

    with (
        patch.object(main_mod, "settings", mock_settings),
        patch("asyncio.create_task") as mock_create_task,
    ):
        try:
            await main_mod.startup()
            mock_create_task.assert_called_once()
        finally:
            main_mod.registry = None


# ====================================================================
# Additional edge-case and integration tests
# ====================================================================


async def test_error_handler_auth_error_via_lock(app_client, mock_registry):
    """AuthError during a lock command returns 401."""
    from uniclaw.errors import AuthError

    provider = mock_registry._providers["kia"]
    provider.lock = AsyncMock(side_effect=AuthError("Session expired"))

    headers = await _confirm_headers(app_client, "lock")
    resp = await app_client.post("/vehicles/TEST123/lock", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["error"] == "auth_error"


async def test_error_handler_rate_error_via_unlock(app_client, mock_registry):
    """RateError during an unlock command returns 429."""
    from uniclaw.errors import RateError

    provider = mock_registry._providers["kia"]
    provider.unlock = AsyncMock(side_effect=RateError("Rate limit hit"))

    headers = await _confirm_headers(app_client, "unlock")
    resp = await app_client.post("/vehicles/TEST123/unlock", headers=headers)
    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limited"


async def test_error_handler_vehicle_api_error_via_climate(app_client, mock_registry):
    """VehicleApiError during climate start returns 502."""
    from uniclaw.errors import VehicleApiError

    provider = mock_registry._providers["kia"]
    provider.start_climate = AsyncMock(side_effect=VehicleApiError("Climate API down"))

    headers = await _confirm_headers(app_client, "climate_start", {"temp": 72})
    resp = await app_client.post(
        "/vehicles/TEST123/climate/start",
        headers=headers,
        json={"temp": 72},
    )
    assert resp.status_code == 502
    assert resp.json()["error"] == "vehicle_api_error"


async def test_get_provider_via_status_endpoint_invalid_id(app_client, mock_registry):
    """Requesting status for vehicle with invalid chars triggers 400."""
    resp = await app_client.get("/vehicles/bad%20id!@%23/status", headers=AUTH_HEADER)
    # FastAPI URL-decodes the path, so "bad id!@#" has invalid chars
    assert resp.status_code == 400


async def test_verify_token_missing_bearer_prefix(app_client):
    """Authorization header without 'Bearer ' prefix returns 401."""
    resp = await app_client.get("/vehicles", headers={"Authorization": "Token test-token"})
    assert resp.status_code == 401
    assert "Missing bearer token" in resp.json()["detail"]


async def test_verify_token_no_header(app_client):
    """Missing Authorization header returns 401."""
    resp = await app_client.get("/vehicles")
    assert resp.status_code == 401
    assert "Missing bearer token" in resp.json()["detail"]
