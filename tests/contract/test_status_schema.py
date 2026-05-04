"""Contract tests: get_vehicle_status must return a normalized status schema.

Every provider's _parse_status (or equivalent) is tested here with
representative inputs. This catches schema drift: if a provider's
get_vehicle_status stops returning an expected key, the functional
and integration tests may still pass but this contract test will fail.
"""

import pytest

from tests.providers.conftest import EXPECTED_STATUS_KEYS, assert_normalized_status

pytestmark = pytest.mark.contract

# ── Providers with a static _parse_status class method ───────────────
# These can be tested directly without making any async calls.

_STATIC_PARSE_PROVIDERS = [
    ("tesla_fleet", "providers.tesla.adapter", "TeslaProvider", "_parse_status"),
    ("kia", "providers.kia.adapter", "KiaProvider", "_parse_status"),
]


@pytest.mark.parametrize(
    "provider_id,module,cls,method",
    _STATIC_PARSE_PROVIDERS,
    ids=[p[0] for p in _STATIC_PARSE_PROVIDERS],
)
def test_parse_status_returns_all_required_keys(provider_id, module, cls, method):
    """_parse_status({}) must return all EXPECTED_STATUS_KEYS even on empty input."""
    import importlib

    mod = importlib.import_module(module)
    klass = getattr(mod, cls)
    parse_fn = getattr(klass, method)
    # Call with empty dict — should not raise and should return all required keys
    result = parse_fn({})
    missing = EXPECTED_STATUS_KEYS - set(result.keys())
    assert not missing, f"{provider_id}._parse_status({{}}) missing keys: {missing}"


@pytest.mark.parametrize(
    "provider_id,module,cls,method",
    _STATIC_PARSE_PROVIDERS,
    ids=[p[0] for p in _STATIC_PARSE_PROVIDERS],
)
def test_parse_status_fully_populated_passes_assertion(provider_id, module, cls, method):
    """_parse_status with a fully-populated dict passes assert_normalized_status."""
    import importlib

    mod = importlib.import_module(module)
    klass = getattr(mod, cls)
    parse_fn = getattr(klass, method)

    # Minimal but structurally complete input
    data = {
        "charge_state": {
            "battery_level": 70,
            "charging_state": "Charging",
            "minutes_to_full_charge": 30,
            "battery_range": 200.0,
            "charge_limit_soc": 90,
        },
        "climate_state": {"is_climate_on": False},
        "vehicle_state": {"locked": True, "df": 0, "pf": 0, "dr": 0, "pr": 0, "ft": 0, "rt": 0},
        "drive_state": {"latitude": 37.5, "longitude": -122.0},
    }
    result = parse_fn(data)
    assert_normalized_status(result)


# ── All providers: status dict shape contract ─────────────────────────
# For providers where we can't call _parse_status directly (because the
# output depends on complex library-specific state), we verify the shape
# via the mock-backed get_vehicle_status in the unit tests. Here we just
# verify that any provider which exposes _parse_status satisfies the schema.


def test_expected_status_keys_are_documented():
    """Smoke test: EXPECTED_STATUS_KEYS is non-empty and contains required fields."""
    required_fields = {"battery_percent", "is_charging", "doors_locked", "location"}
    assert required_fields.issubset(EXPECTED_STATUS_KEYS), (
        f"EXPECTED_STATUS_KEYS is missing required fields: {required_fields - EXPECTED_STATUS_KEYS}"
    )
