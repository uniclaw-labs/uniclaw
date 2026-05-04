"""Test provider registration during startup.

Verifies that each provider is registered when its credentials are set,
and skipped when they are missing.
"""

import os
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.asyncio

# Provider configs: (env_var_key, env_var_value, registry_id, expected_provider_type)
# Each entry represents the minimum credential needed to trigger registration.
# registry_id is the key used in VehicleRegistry; provider_type is the provider's
# self-reported type (may differ, e.g. hyundai_kia registers as "hyundai_kia" but
# provider_type is "hyundai" because brand=2 defaults to Hyundai).
_PROVIDER_CREDENTIALS = [
    ("BMW_USERNAME", "test@bmw.com", "bmw", "bmw"),
    ("TESLA_ACCESS_TOKEN", "test-tesla-token", "tesla_fleet", "tesla"),
    ("HYUNDAI_KIA_USERNAME", "test@hyundai.com", "hyundai_kia", "hyundai"),
    ("RENAULT_USERNAME", "test@renault.com", "renault", "renault"),
    ("SUBARU_USERNAME", "test@subaru.com", "subaru", "subaru"),
    ("VOLKSWAGEN_USERNAME", "test@vw.com", "volkswagen", "volkswagen"),
    ("MAZDA_EMAIL", "test@mazda.com", "mazda", "mazda"),
    ("PORSCHE_USERNAME", "test@porsche.com", "porsche", "porsche"),
    ("SKODA_USERNAME", "test@skoda.com", "skoda", "skoda"),
    ("JLR_USERNAME", "test@jlr.com", "jlr", "jlr"),
    ("AUDI_USERNAME", "test@audi.com", "audi", "audi"),
    ("FORD_USERNAME", "test@ford.com", "ford", "ford"),
    ("ONSTAR_USERNAME", "test@gm.com", "onstar", "onstar"),
    ("MERCEDES_CLIENT_ID", "test-merc-client", "mercedes", "mercedes"),
    ("VOLVO_USERNAME", "test@volvo.com", "volvo", "volvo"),
    ("POLESTAR_USERNAME", "test@polestar.com", "polestar", "polestar"),
    ("TOYOTA_USERNAME", "test@toyota.com", "toyota", "toyota"),
    ("NISSAN_USERNAME", "test@nissan.com", "nissan", "nissan"),
    ("HONDA_USERNAME", "test@honda.com", "honda", "honda"),
    ("STELLANTIS_USERNAME", "test@stellantis.com", "stellantis", "stellantis"),
    ("RIVIAN_USERNAME", "test@rivian.com", "rivian", "rivian"),
    ("CUPRA_USERNAME", "test@cupra.com", "cupra", "cupra"),
    ("SEAT_USERNAME", "test@seat.com", "seat", "seat"),
    ("LUCID_USERNAME", "test@lucid.com", "lucid", "lucid"),
    ("BYD_USERNAME", "test@byd.com", "byd", "byd"),
    ("NIO_USERNAME", "test@nio.com", "nio", "nio"),
    ("XPENG_USERNAME", "test@xpeng.com", "xpeng", "xpeng"),
]


@pytest.mark.parametrize("env_key,env_val,reg_id,ptype", _PROVIDER_CREDENTIALS)
async def test_startup_registers_provider(env_key, env_val, reg_id, ptype):
    """Setting a provider credential env var causes that provider to register at startup."""
    import uniclaw.main as main_mod

    # Set the credential env var
    env_patch = {env_key: env_val}
    # Provider password/secret env vars (needed for _get_or_decrypt)
    env_patch.setdefault("BMW_PASSWORD", "pass")
    env_patch.setdefault("HYUNDAI_KIA_PASSWORD", "pass")
    env_patch.setdefault("RENAULT_PASSWORD", "pass")
    env_patch.setdefault("SUBARU_PASSWORD", "pass")
    env_patch.setdefault("VOLKSWAGEN_PASSWORD", "pass")
    env_patch.setdefault("MAZDA_PASSWORD", "pass")
    env_patch.setdefault("PORSCHE_PASSWORD", "pass")
    env_patch.setdefault("SKODA_PASSWORD", "pass")
    env_patch.setdefault("JLR_PASSWORD", "pass")
    env_patch.setdefault("AUDI_PASSWORD", "pass")
    env_patch.setdefault("FORD_PASSWORD", "pass")
    env_patch.setdefault("ONSTAR_PASSWORD", "pass")
    env_patch.setdefault("MERCEDES_CLIENT_SECRET", "sec")
    env_patch.setdefault("MERCEDES_ACCESS_TOKEN", "tok")
    env_patch.setdefault("MERCEDES_REFRESH_TOKEN", "rtok")
    env_patch.setdefault("VOLVO_PASSWORD", "pass")
    env_patch.setdefault("POLESTAR_PASSWORD", "pass")
    env_patch.setdefault("TOYOTA_PASSWORD", "pass")
    env_patch.setdefault("NISSAN_PASSWORD", "pass")
    env_patch.setdefault("HONDA_PASSWORD", "pass")
    env_patch.setdefault("STELLANTIS_PASSWORD", "pass")
    env_patch.setdefault("RIVIAN_PASSWORD", "pass")
    env_patch.setdefault("CUPRA_PASSWORD", "pass")
    env_patch.setdefault("SEAT_PASSWORD", "pass")
    env_patch.setdefault("LUCID_PASSWORD", "pass")
    env_patch.setdefault("BYD_PASSWORD", "pass")
    env_patch.setdefault("NIO_PASSWORD", "pass")
    env_patch.setdefault("XPENG_PASSWORD", "pass")
    # Clear all *_ENCRYPTED Settings fields so values from .env don't
    # trigger decryption errors (no encryption key file available in tests).
    from uniclaw.config import Settings as _S

    for field_name in _S.model_fields:
        if field_name.endswith("_encrypted"):
            env_patch[field_name.upper()] = ""

    with patch.dict(os.environ, env_patch, clear=False):
        # Rebuild settings from fresh env
        from uniclaw.config import Settings

        test_settings = Settings()
        main_mod.settings = test_settings
        main_mod.registry = None
        main_mod._oauth_client_registry = None
        main_mod._channel_oauth_registry = None

        await main_mod.startup()

        assert main_mod.registry is not None
        provider = main_mod.registry.get_provider(reg_id)
        assert provider is not None, f"Provider '{reg_id}' not registered"
        assert provider.provider_type == ptype

        # Cleanup
        await main_mod.shutdown()
        main_mod.settings = Settings()


class TestStartupNoCredentials:
    async def test_empty_env_registers_no_extra_providers(self):
        """With only Kia credentials, no other providers should register."""
        import uniclaw.main as main_mod
        from uniclaw.config import Settings

        orig_settings = main_mod.settings

        # Clear all *_ENCRYPTED Settings fields so values from .env
        # don't trigger decryption errors (no encryption key in tests).
        from uniclaw.config import Settings as _S

        env_patch = {}
        for field_name in _S.model_fields:
            if field_name.endswith("_encrypted"):
                env_patch[field_name.upper()] = ""

        with patch.dict(os.environ, env_patch, clear=False):
            main_mod.settings = Settings()
            main_mod.registry = None

            await main_mod.startup()

            # Only kia (from conftest env vars) should be present
            assert main_mod.registry is not None
            provider_ids = [p["id"] for p in main_mod.registry.list_providers()]
            # No BMW, Tesla, etc.
            for s in ("bmw", "tesla", "volkswagen", "ford"):
                assert s not in provider_ids

            await main_mod.shutdown()
            main_mod.settings = orig_settings
