"""Tests for request/response models."""

import pytest
from pydantic import ValidationError

from vehicle_service.models import ChargeLimitsRequest, ClimateStartRequest, OtpSubmit


class TestOtpSubmit:
    def test_valid_code(self):
        otp = OtpSubmit(code="123456")
        assert otp.code == "123456"

    def test_code_too_short(self):
        with pytest.raises(ValidationError):
            OtpSubmit(code="12")

    def test_code_too_long(self):
        with pytest.raises(ValidationError):
            OtpSubmit(code="123456789")

    def test_code_required(self):
        with pytest.raises(ValidationError):
            OtpSubmit()


class TestClimateStartRequest:
    def test_defaults(self):
        req = ClimateStartRequest()
        assert req.temp == 72
        assert req.defrost is False
        assert req.heating is False
        assert req.duration is None
        assert req.steering_wheel_heat == 0

    def test_custom_values(self):
        req = ClimateStartRequest(temp=68, defrost=True, heating=True, duration=15)
        assert req.temp == 68
        assert req.defrost is True
        assert req.duration == 15

    def test_temp_too_low(self):
        with pytest.raises(ValidationError):
            ClimateStartRequest(temp=50)

    def test_temp_too_high(self):
        with pytest.raises(ValidationError):
            ClimateStartRequest(temp=100)

    def test_duration_too_long(self):
        with pytest.raises(ValidationError):
            ClimateStartRequest(duration=120)

    def test_seat_settings(self):
        req = ClimateStartRequest(driver_seat=6, passenger_seat=1)
        assert req.driver_seat == 6  # Heat High
        assert req.passenger_seat == 1  # Cool Low

    def test_invalid_seat(self):
        with pytest.raises(ValidationError):
            ClimateStartRequest(driver_seat=7)


class TestChargeLimitsRequest:
    def test_defaults(self):
        req = ChargeLimitsRequest()
        assert req.ac == 90
        assert req.dc == 90

    def test_custom(self):
        req = ChargeLimitsRequest(ac=80, dc=100)
        assert req.ac == 80
        assert req.dc == 100

    def test_below_minimum(self):
        with pytest.raises(ValidationError):
            ChargeLimitsRequest(ac=40)

    def test_above_maximum(self):
        with pytest.raises(ValidationError):
            ChargeLimitsRequest(dc=110)
