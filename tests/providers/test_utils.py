"""Tests for shared provider utility functions."""

from providers._utils import km_to_miles, safe_float, safe_int


class TestSafeFloat:
    def test_none_returns_default(self):
        assert safe_float(None) is None

    def test_none_with_custom_default(self):
        assert safe_float(None, default=0.0) == 0.0

    def test_string_number(self):
        assert safe_float("42.5") == 42.5

    def test_int_value(self):
        assert safe_float(7) == 7.0

    def test_float_passthrough(self):
        assert safe_float(3.14) == 3.14

    def test_dict_with_value_key(self):
        assert safe_float({"value": 42.5}) == 42.5

    def test_dict_with_none_value(self):
        assert safe_float({"value": None}) is None

    def test_dict_without_value_key(self):
        assert safe_float({"other": 42.5}) is None

    def test_invalid_string(self):
        assert safe_float("not-a-number") is None

    def test_invalid_string_with_default(self):
        assert safe_float("bad", default=-1.0) == -1.0

    def test_empty_string(self):
        assert safe_float("") is None

    def test_zero(self):
        assert safe_float(0) == 0.0

    def test_negative(self):
        assert safe_float("-3.5") == -3.5


class TestSafeInt:
    def test_none_returns_default(self):
        assert safe_int(None) is None

    def test_none_with_custom_default(self):
        assert safe_int(None, default=0) == 0

    def test_string_int(self):
        assert safe_int("42") == 42

    def test_string_float(self):
        assert safe_int("42.7") == 42

    def test_float_value(self):
        assert safe_int(3.9) == 3

    def test_int_passthrough(self):
        assert safe_int(7) == 7

    def test_dict_with_value_key(self):
        assert safe_int({"value": 99}) == 99

    def test_dict_with_float_string(self):
        assert safe_int({"value": "42.0"}) == 42

    def test_invalid_string(self):
        assert safe_int("bad") is None

    def test_zero(self):
        assert safe_int(0) == 0

    def test_negative(self):
        assert safe_int("-5") == -5


class TestKmToMiles:
    def test_valid_conversion(self):
        assert km_to_miles(100) == 62.1

    def test_zero(self):
        assert km_to_miles(0) == 0.0

    def test_none_returns_none(self):
        assert km_to_miles(None) is None

    def test_string_number(self):
        assert km_to_miles("160.0") == 99.4

    def test_invalid_returns_none(self):
        assert km_to_miles("bad") is None

    def test_dict_value(self):
        assert km_to_miles({"value": 10}) == 6.2
