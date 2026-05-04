"""Contract tests: every VehicleProvider must implement the full interface.

These tests run against all 30+ providers using the provider_instance fixture
from conftest.py. A new provider passes these tests automatically once it is
added to ALL_PROVIDERS in conftest.py.

What is NOT tested here (covered elsewhere):
- Correctness of individual provider implementations (tests/providers/)
- HTTP error mapping and session lifecycle (tests/providers/test_contract.py)
- Full request path (tests/functional/)
"""

import inspect

import pytest

from uniclaw.provider import VehicleProvider

pytestmark = pytest.mark.contract

# ── Abstract interface completeness ───────────────────────────────────


def test_is_vehicleprovider_subclass(provider_instance):
    """Every provider must be a concrete VehicleProvider subclass."""
    assert isinstance(provider_instance, VehicleProvider), (
        f"{type(provider_instance).__name__} does not inherit VehicleProvider"
    )


def test_provider_type_is_non_empty_string(provider_instance):
    """provider_type must return a non-empty lowercase string."""
    pt = provider_instance.provider_type
    assert isinstance(pt, str), f"provider_type must be str, got {type(pt)}"
    assert pt, "provider_type must not be empty"
    assert pt == pt.lower(), f"provider_type should be lowercase, got '{pt}'"


def test_authenticated_is_bool(provider_instance):
    """authenticated must return a bool."""
    val = provider_instance.authenticated
    assert isinstance(val, bool), (
        f"{type(provider_instance).__name__}.authenticated must be bool, got {type(val)}"
    )


def test_otp_pending_is_bool(provider_instance):
    """otp_pending must return a bool."""
    val = provider_instance.otp_pending
    assert isinstance(val, bool)


def test_login_error_is_str_or_none(provider_instance):
    """login_error must return str or None."""
    val = provider_instance.login_error
    assert val is None or isinstance(val, str), f"login_error must be str | None, got {type(val)}"


# ── Required async methods exist and are coroutines ───────────────────

_REQUIRED_ASYNC_METHODS = [
    "authenticate",
    "get_vehicles",
    "get_vehicle_status",
    "lock",
    "unlock",
    "start_climate",
    "stop_climate",
    "start_charge",
    "stop_charge",
    "refresh_session",
]


@pytest.mark.parametrize("method_name", _REQUIRED_ASYNC_METHODS)
def test_required_async_method_exists(provider_instance, method_name):
    """Every VehicleProvider must implement all required async methods."""
    assert hasattr(provider_instance, method_name), (
        f"{type(provider_instance).__name__} is missing required method '{method_name}'"
    )
    method = getattr(provider_instance, method_name)
    assert callable(method), f"{method_name} must be callable"
    assert inspect.iscoroutinefunction(method), f"{method_name} must be a coroutine (async def)"


# ── get_auth_status returns required keys ─────────────────────────────


def test_get_auth_status_returns_required_keys(provider_instance):
    """get_auth_status() must return a dict with the four required keys.

    Providers that have not yet implemented get_auth_status are marked xfail
    so they are visible in CI without blocking the build. Fix them to turn
    these into passes.
    """
    # Providers known to be missing get_auth_status — remove entries as fixed
    _MISSING_GET_AUTH_STATUS = {"mercedes", "nissan", "honda", "stellantis"}
    pt = provider_instance.provider_type
    if pt in _MISSING_GET_AUTH_STATUS:
        pytest.xfail(f"{pt} has not implemented get_auth_status() yet")

    if not hasattr(provider_instance, "get_auth_status"):
        pytest.xfail(f"{type(provider_instance).__name__} missing get_auth_status()")
    status = provider_instance.get_auth_status()
    assert isinstance(status, dict)
    required = {"authenticated", "otp_pending", "otp_destination", "login_error"}
    missing = required - status.keys()
    assert not missing, (
        f"{type(provider_instance).__name__}.get_auth_status() missing keys: {missing}"
    )


# ── No concrete class has un-overridden ABC stubs ─────────────────────


def test_no_notimplemented_stub(provider_instance):
    """Provider must not leave abstract method stubs as NotImplemented."""
    # Python's ABC enforcement already prevents instantiation for missing methods,
    # but some providers might define a method that just raises NotImplementedError
    # without the @abstractmethod decorator. Detect those.
    for name in _REQUIRED_ASYNC_METHODS:
        method = getattr(provider_instance, name, None)
        if method is None:
            continue
        src = inspect.getsource(method)
        # If the entire method body is `raise NotImplementedError`, flag it
        stripped = src.strip()
        if "raise NotImplementedError" in stripped:
            lines = [l.strip() for l in stripped.splitlines()]
            body = [
                l
                for l in lines
                if l
                and not l.startswith("async def")
                and not l.startswith("def")
                and not l.startswith("#")
            ]
            if body and all("raise NotImplementedError" in l or not l for l in body):
                pytest.fail(f"{type(provider_instance).__name__}.{name} is a NotImplemented stub")
