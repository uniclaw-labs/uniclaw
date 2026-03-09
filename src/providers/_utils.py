"""Shared utility functions for vehicle provider adapters.

These were previously duplicated across individual provider adapter modules.
Import from here instead of defining locally.
"""


def safe_float(value, default=None) -> float | None:
    """Safely convert a value to float.

    Handles None, dicts with a 'value' key (Toyota/Kia style API responses),
    and any type that is not convertible.
    """
    if value is None:
        return default
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value, default=None) -> int | None:
    """Safely convert a value to int.

    Handles dict unwrapping like safe_float. Uses int(float(value)) to handle
    string values like "42.0".
    """
    if value is None:
        return default
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def km_to_miles(km_value) -> float | None:
    """Convert kilometers to miles, returning None if input is not numeric."""
    val = safe_float(km_value)
    if val is None:
        return None
    return round(val * 0.621371, 1)
