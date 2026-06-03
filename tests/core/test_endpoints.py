"""Tests for centralized endpoint resolution (uniclaw.endpoints)."""

import pytest

from uniclaw import endpoints


class TestVehicleServiceUrl:
    def test_explicit_url_wins(self):
        env = {"VEHICLE_SERVICE_URL": "http://svc:9000/"}
        assert endpoints.vehicle_service_url(env) == "http://svc:9000"

    def test_legacy_api_url_alias(self):
        env = {"VEHICLE_API_URL": "http://legacy:8100"}
        assert endpoints.vehicle_service_url(env) == "http://legacy:8100"

    def test_service_url_preferred_over_legacy(self):
        env = {
            "VEHICLE_SERVICE_URL": "http://new:8100",
            "VEHICLE_API_URL": "http://legacy:8100",
        }
        assert endpoints.vehicle_service_url(env) == "http://new:8100"

    def test_derived_from_host_and_port(self):
        env = {"VEHICLE_SERVICE_HOST": "10.0.0.5", "VEHICLE_SERVICE_PORT": "8200"}
        assert endpoints.vehicle_service_url(env) == "http://10.0.0.5:8200"

    def test_default_when_unset(self):
        assert endpoints.vehicle_service_url({}) == "http://127.0.0.1:8100"

    def test_blank_values_fall_back_to_default(self):
        env = {"VEHICLE_SERVICE_URL": "  ", "VEHICLE_SERVICE_HOST": "", "VEHICLE_SERVICE_PORT": ""}
        assert endpoints.vehicle_service_url(env) == "http://127.0.0.1:8100"


class TestCommandRouterUrl:
    def test_override(self):
        assert endpoints.command_router_url({"COMMAND_ROUTER_URL": "http://r:1/"}) == "http://r:1"

    def test_default(self):
        assert endpoints.command_router_url({}) == "http://command-router:8200"


class TestPublicUrl:
    def test_override(self):
        assert (
            endpoints.public_url({"UNICLAW_PUBLIC_URL": "https://me.example/"})
            == "https://me.example"
        )

    def test_default(self):
        assert endpoints.public_url({}) == "http://localhost:8100"


class TestChannelApiBase:
    @pytest.mark.parametrize(
        ("channel", "expected"),
        [
            ("telegram", "https://api.telegram.org"),
            ("slack", "https://slack.com/api"),
            ("discord", "https://discord.com/api"),
            ("whatsapp", "https://graph.facebook.com/v18.0"),
        ],
    )
    def test_defaults(self, channel, expected):
        assert endpoints.channel_api_base(channel, {}) == expected

    def test_case_insensitive_channel(self):
        assert endpoints.channel_api_base("TELEGRAM", {}) == "https://api.telegram.org"

    def test_override(self):
        env = {"TELEGRAM_API_BASE": "http://mock:8081/"}
        assert endpoints.channel_api_base("telegram", env) == "http://mock:8081"

    def test_unknown_channel_raises(self):
        with pytest.raises(ValueError, match="Unknown channel"):
            endpoints.channel_api_base("signal", {})
