from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Kia Connect USA ──────────────────────────────────────────
    kia_username: str = ""
    kia_username_encrypted: str = ""
    kia_password: str = ""
    kia_password_encrypted: str = ""
    kia_vehicle_id: str = ""
    kia_vehicle_id_encrypted: str = ""
    kia_otp_notify_type: str = ""
    kia_otp_notify_type_encrypted: str = ""

    # ── BMW ───────────────────────────────────────────────────────
    bmw_username: str = ""
    bmw_username_encrypted: str = ""
    bmw_password: str = ""
    bmw_password_encrypted: str = ""
    bmw_region: str = "NORTH_AMERICA"

    # ── Tesla ─────────────────────────────────────────────────────
    # Fleet API (Business accounts — official OAuth2 via developer.tesla.com)
    tesla_client_id: str = ""
    tesla_client_id_encrypted: str = ""
    tesla_client_secret: str = ""
    tesla_client_secret_encrypted: str = ""
    tesla_fleet_region: str = "NA"  # NA, EU, or CN
    tesla_fleet_domain: str = ""  # Must be a real public domain registered on developer.tesla.com
    # Fleet API — stored access token (written after registration flow)
    tesla_access_token: str = ""
    tesla_access_token_encrypted: str = ""
    # Fleet API — stored refresh token (written after OAuth callback)
    tesla_refresh_token: str = ""
    tesla_refresh_token_encrypted: str = ""
    # Personal Account (TeslaPy — reverse-engineered)
    tesla_username: str = ""
    tesla_username_encrypted: str = ""
    tesla_password: str = ""
    tesla_password_encrypted: str = ""

    # ── Hyundai / Kia / Genesis (Extended) ────────────────────────
    hyundai_kia_username: str = ""
    hyundai_kia_username_encrypted: str = ""
    hyundai_kia_password: str = ""
    hyundai_kia_password_encrypted: str = ""
    hyundai_kia_brand: int = 2
    hyundai_kia_region: int = 2
    hyundai_kia_pin: str = ""
    hyundai_kia_pin_encrypted: str = ""

    # ── Renault ───────────────────────────────────────────────────
    renault_username: str = ""
    renault_username_encrypted: str = ""
    renault_password: str = ""
    renault_password_encrypted: str = ""
    renault_locale: str = "en_US"
    renault_account_id: str = ""

    # ── Subaru ────────────────────────────────────────────────────
    subaru_username: str = ""
    subaru_username_encrypted: str = ""
    subaru_password: str = ""
    subaru_password_encrypted: str = ""
    subaru_device_id: str = ""
    subaru_pin: str = ""
    subaru_pin_encrypted: str = ""
    subaru_device_name: str = "UniClaw"

    # ── Volkswagen ────────────────────────────────────────────────
    volkswagen_username: str = ""
    volkswagen_username_encrypted: str = ""
    volkswagen_password: str = ""
    volkswagen_password_encrypted: str = ""

    # ── Mazda ─────────────────────────────────────────────────────
    mazda_email: str = ""
    mazda_email_encrypted: str = ""
    mazda_password: str = ""
    mazda_password_encrypted: str = ""
    mazda_region: str = "MNAO"

    # ── Porsche ───────────────────────────────────────────────────
    porsche_username: str = ""
    porsche_username_encrypted: str = ""
    porsche_password: str = ""
    porsche_password_encrypted: str = ""

    # ── Skoda ─────────────────────────────────────────────────────
    skoda_username: str = ""
    skoda_username_encrypted: str = ""
    skoda_password: str = ""
    skoda_password_encrypted: str = ""

    # ── Jaguar / Land Rover ───────────────────────────────────────
    jlr_username: str = ""
    jlr_username_encrypted: str = ""
    jlr_password: str = ""
    jlr_password_encrypted: str = ""

    # ── Audi ──────────────────────────────────────────────────────
    audi_username: str = ""
    audi_username_encrypted: str = ""
    audi_password: str = ""
    audi_password_encrypted: str = ""
    audi_country: str = "US"
    audi_spin: str = ""
    audi_spin_encrypted: str = ""

    # ── Ford ──────────────────────────────────────────────────────
    ford_username: str = ""
    ford_username_encrypted: str = ""
    ford_password: str = ""
    ford_password_encrypted: str = ""
    ford_vin: str = ""

    # ── Chevrolet / GM (OnStar) ──────────────────────────────────
    onstar_username: str = ""
    onstar_username_encrypted: str = ""
    onstar_password: str = ""
    onstar_password_encrypted: str = ""
    onstar_pin: str = ""
    onstar_pin_encrypted: str = ""
    onstar_vin: str = ""

    # ── Mercedes-Benz ─────────────────────────────────────────────
    mercedes_client_id: str = ""
    mercedes_client_secret: str = ""
    mercedes_client_secret_encrypted: str = ""
    mercedes_access_token: str = ""
    mercedes_access_token_encrypted: str = ""
    mercedes_refresh_token: str = ""
    mercedes_refresh_token_encrypted: str = ""

    # ── Volvo ─────────────────────────────────────────────────────
    volvo_username: str = ""
    volvo_username_encrypted: str = ""
    volvo_password: str = ""
    volvo_password_encrypted: str = ""
    volvo_vcc_api_key: str = ""
    volvo_vcc_api_key_encrypted: str = ""

    # ── Polestar ──────────────────────────────────────────────────
    polestar_username: str = ""
    polestar_username_encrypted: str = ""
    polestar_password: str = ""
    polestar_password_encrypted: str = ""

    # ── Toyota ────────────────────────────────────────────────────
    toyota_username: str = ""
    toyota_username_encrypted: str = ""
    toyota_password: str = ""
    toyota_password_encrypted: str = ""
    toyota_region: str = "NA"

    # ── Nissan ────────────────────────────────────────────────────
    nissan_username: str = ""
    nissan_username_encrypted: str = ""
    nissan_password: str = ""
    nissan_password_encrypted: str = ""
    nissan_region: str = "US"

    # ── Honda ─────────────────────────────────────────────────────
    honda_username: str = ""
    honda_username_encrypted: str = ""
    honda_password: str = ""
    honda_password_encrypted: str = ""
    honda_region: str = "NA"

    # ── Stellantis ────────────────────────────────────────────────
    stellantis_username: str = ""
    stellantis_username_encrypted: str = ""
    stellantis_password: str = ""
    stellantis_password_encrypted: str = ""
    stellantis_brand: str = "peugeot"
    stellantis_client_id: str = ""
    stellantis_client_secret: str = ""
    stellantis_client_secret_encrypted: str = ""

    # ── Rivian ────────────────────────────────────────────────────
    rivian_username: str = ""
    rivian_username_encrypted: str = ""
    rivian_password: str = ""
    rivian_password_encrypted: str = ""
    rivian_otp_notify_type: str = "EMAIL"

    # ── CUPRA ─────────────────────────────────────────────────────
    cupra_username: str = ""
    cupra_username_encrypted: str = ""
    cupra_password: str = ""
    cupra_password_encrypted: str = ""
    cupra_client_id: str = ""
    cupra_api_key: str = ""
    cupra_api_key_encrypted: str = ""
    # ── SEAT ──────────────────────────────────────────────────────
    seat_username: str = ""
    seat_username_encrypted: str = ""
    seat_password: str = ""
    seat_password_encrypted: str = ""

    # ── Lucid ─────────────────────────────────────────────────────
    lucid_username: str = ""
    lucid_username_encrypted: str = ""
    lucid_password: str = ""
    lucid_password_encrypted: str = ""

    # ── BYD ───────────────────────────────────────────────────────
    byd_username: str = ""
    byd_username_encrypted: str = ""
    byd_password: str = ""
    byd_password_encrypted: str = ""
    byd_app_key: str = "byd_eu_app"
    byd_app_secret: str = ""
    byd_app_secret_encrypted: str = ""
    # ── NIO ───────────────────────────────────────────────────────
    nio_username: str = ""
    nio_username_encrypted: str = ""
    nio_password: str = ""
    nio_password_encrypted: str = ""
    nio_client_id: str = "nio_app_default"
    nio_client_secret: str = ""
    nio_client_secret_encrypted: str = ""
    # ── XPeng ─────────────────────────────────────────────────────
    xpeng_username: str = ""
    xpeng_username_encrypted: str = ""
    xpeng_password: str = ""
    xpeng_password_encrypted: str = ""
    xpeng_client_id: str = "xpeng_app_default"
    xpeng_client_secret: str = ""
    xpeng_client_secret_encrypted: str = ""
    # ── Framework-level settings ──────────────────────────────────
    vehicle_api_token: str = Field(
        default="",
        validation_alias=AliasChoices("VEHICLE_API_TOKEN", "KIA_API_TOKEN"),
    )
    vehicle_api_token_encrypted: str = ""
    vehicle_service_host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("VEHICLE_SERVICE_HOST", "KIA_SERVICE_HOST"),
    )
    vehicle_service_port: int = Field(
        default=8100,
        validation_alias=AliasChoices("VEHICLE_SERVICE_PORT", "KIA_SERVICE_PORT"),
    )
    token_persist_path: str = Field(
        default="./vehicle_session.json",
        validation_alias=AliasChoices("TOKEN_PERSIST_PATH", "KIA_TOKEN_PATH"),
    )
    secrets_key_path: str = "/app/secrets/encryption.key"
    audit_log_path: str = "/app/secrets/audit.log"

    # Demo provider
    demo_enabled: bool = False

    # ── OAuth2 Authorization Server ───────────────────────────────
    oauth_jwt_secret: str = ""
    oauth_jwt_secret_encrypted: str = ""

    # Access-token lifetime in seconds. Default 15 minutes — short enough to
    # bound a leaked token, long enough to avoid churny refreshes. Tokens can
    # be killed immediately via the revocation store regardless of this value.
    oauth_token_expiry_seconds: int = 900

    # Built-in OAuth2 clients (zeroclaw, alexa, google-home)
    oauth_zeroclaw_client_id: str = ""
    oauth_zeroclaw_client_secret: str = ""
    oauth_zeroclaw_client_secret_encrypted: str = ""

    oauth_alexa_client_id: str = ""
    oauth_alexa_client_secret: str = ""
    oauth_alexa_client_secret_encrypted: str = ""

    oauth_google_home_client_id: str = ""
    oauth_google_home_client_secret: str = ""
    oauth_google_home_client_secret_encrypted: str = ""

    oauth_command_router_client_id: str = ""
    oauth_command_router_client_secret: str = ""
    oauth_command_router_client_secret_encrypted: str = ""

    oauth_desktop_client_id: str = ""
    oauth_desktop_client_secret: str = ""
    oauth_desktop_client_secret_encrypted: str = ""

    # ── Channel OAuth2 ────────────────────────────────────────────
    # Base URL used to build OAuth2 redirect URIs (e.g. http://localhost:8100)
    uniclaw_public_url: str = "http://localhost:8100"

    # Slack OAuth2 app credentials (from api.slack.com)
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_client_secret_encrypted: str = ""

    # Discord bot invite URL (client_id only — bot token is static)
    discord_client_id: str = ""

    # Meta app credentials for WhatsApp Business (from developers.facebook.com)
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_app_secret_encrypted: str = ""

    # Lark/Feishu re-uses existing lark_app_id / lark_app_secret fields
    lark_app_id: str = ""
    lark_app_secret: str = ""
    lark_app_secret_encrypted: str = ""

    model_config = {
        "env_file": __import__("os").environ.get("ENV_FILE", ".env"),
        "extra": "ignore",
    }

    @model_validator(mode="after")
    def _warn_insecure_public_url(self) -> "Settings":
        url = self.uniclaw_public_url or ""
        if url.startswith("http://"):
            host = urlsplit(url).hostname or ""
            if host not in ("localhost", "127.0.0.1", "::1"):
                import warnings

                warnings.warn(
                    f"UNICLAW_PUBLIC_URL is set to a non-HTTPS URL '{url}'. "
                    "Use HTTPS in production to protect OAuth2 redirect URIs.",
                    stacklevel=2,
                )
        return self

    def _decrypt(self, encrypted_value: str) -> str:
        from .crypto import decrypt_value, load_key

        key_path = Path(self.secrets_key_path)
        if not key_path.exists():
            raise ValueError(f"Encrypted value set but key file not found: {self.secrets_key_path}")
        key = load_key(key_path)
        return decrypt_value(encrypted_value, key)

    def _get_or_decrypt(self, plain: str, encrypted: str, name: str, required: bool = False) -> str:
        from .secret_resolver import resolve_secret

        value = resolve_secret(name, encrypted=encrypted, plain=plain, decrypt=self._decrypt)
        if value:
            return value
        if required:
            raise ValueError(f"Set {name} or {name}_ENCRYPTED in your .env")
        return ""

    # ── Kia getters ───────────────────────────────────────────────

    def get_password(self) -> str:
        return self._get_or_decrypt(
            self.kia_password,
            self.kia_password_encrypted,
            "KIA_PASSWORD",
            required=True,
        )

    def get_vehicle_api_token(self) -> str:
        return self._get_or_decrypt(
            self.vehicle_api_token,
            self.vehicle_api_token_encrypted,
            "VEHICLE_API_TOKEN",
            required=False,
        )

    def get_kia_username(self) -> str:
        return self._get_or_decrypt(
            self.kia_username,
            self.kia_username_encrypted,
            "KIA_USERNAME",
        )

    def get_kia_vehicle_id(self) -> str:
        return self._get_or_decrypt(
            self.kia_vehicle_id,
            self.kia_vehicle_id_encrypted,
            "KIA_VEHICLE_ID",
        )

    def get_kia_otp_notify_type(self) -> str:
        return (
            self._get_or_decrypt(
                self.kia_otp_notify_type,
                self.kia_otp_notify_type_encrypted,
                "KIA_OTP_NOTIFY_TYPE",
            )
            or "EMAIL"
        )

    # ── Provider password getters ─────────────────────────────────

    def get_bmw_username(self) -> str:
        return self._get_or_decrypt(self.bmw_username, self.bmw_username_encrypted, "BMW_USERNAME")

    def get_bmw_password(self) -> str:
        return self._get_or_decrypt(self.bmw_password, self.bmw_password_encrypted, "BMW_PASSWORD")

    def get_tesla_client_id(self) -> str:
        return self._get_or_decrypt(
            self.tesla_client_id, self.tesla_client_id_encrypted, "TESLA_CLIENT_ID"
        )

    def get_tesla_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.tesla_client_secret, self.tesla_client_secret_encrypted, "TESLA_CLIENT_SECRET"
        )

    def get_tesla_access_token(self) -> str:
        return self._get_or_decrypt(
            self.tesla_access_token, self.tesla_access_token_encrypted, "TESLA_ACCESS_TOKEN"
        )

    def get_tesla_refresh_token(self) -> str:
        return self._get_or_decrypt(
            self.tesla_refresh_token, self.tesla_refresh_token_encrypted, "TESLA_REFRESH_TOKEN"
        )

    def get_tesla_username(self) -> str:
        return self._get_or_decrypt(
            self.tesla_username, self.tesla_username_encrypted, "TESLA_USERNAME"
        )

    def get_tesla_password(self) -> str:
        return self._get_or_decrypt(
            self.tesla_password, self.tesla_password_encrypted, "TESLA_PASSWORD"
        )

    def get_hyundai_kia_username(self) -> str:
        return self._get_or_decrypt(
            self.hyundai_kia_username, self.hyundai_kia_username_encrypted, "HYUNDAI_KIA_USERNAME"
        )

    def get_hyundai_kia_password(self) -> str:
        return self._get_or_decrypt(
            self.hyundai_kia_password, self.hyundai_kia_password_encrypted, "HYUNDAI_KIA_PASSWORD"
        )

    def get_hyundai_kia_pin(self) -> str:
        return self._get_or_decrypt(
            self.hyundai_kia_pin, self.hyundai_kia_pin_encrypted, "HYUNDAI_KIA_PIN"
        )

    def get_renault_username(self) -> str:
        return self._get_or_decrypt(
            self.renault_username, self.renault_username_encrypted, "RENAULT_USERNAME"
        )

    def get_renault_password(self) -> str:
        return self._get_or_decrypt(
            self.renault_password, self.renault_password_encrypted, "RENAULT_PASSWORD"
        )

    def get_subaru_username(self) -> str:
        return self._get_or_decrypt(
            self.subaru_username, self.subaru_username_encrypted, "SUBARU_USERNAME"
        )

    def get_subaru_password(self) -> str:
        return self._get_or_decrypt(
            self.subaru_password, self.subaru_password_encrypted, "SUBARU_PASSWORD"
        )

    def get_subaru_pin(self) -> str:
        return self._get_or_decrypt(self.subaru_pin, self.subaru_pin_encrypted, "SUBARU_PIN")

    def get_volkswagen_username(self) -> str:
        return self._get_or_decrypt(
            self.volkswagen_username, self.volkswagen_username_encrypted, "VOLKSWAGEN_USERNAME"
        )

    def get_volkswagen_password(self) -> str:
        return self._get_or_decrypt(
            self.volkswagen_password, self.volkswagen_password_encrypted, "VOLKSWAGEN_PASSWORD"
        )

    def get_mazda_email(self) -> str:
        return self._get_or_decrypt(self.mazda_email, self.mazda_email_encrypted, "MAZDA_EMAIL")

    def get_mazda_password(self) -> str:
        return self._get_or_decrypt(
            self.mazda_password, self.mazda_password_encrypted, "MAZDA_PASSWORD"
        )

    def get_porsche_username(self) -> str:
        return self._get_or_decrypt(
            self.porsche_username, self.porsche_username_encrypted, "PORSCHE_USERNAME"
        )

    def get_porsche_password(self) -> str:
        return self._get_or_decrypt(
            self.porsche_password, self.porsche_password_encrypted, "PORSCHE_PASSWORD"
        )

    def get_skoda_username(self) -> str:
        return self._get_or_decrypt(
            self.skoda_username, self.skoda_username_encrypted, "SKODA_USERNAME"
        )

    def get_skoda_password(self) -> str:
        return self._get_or_decrypt(
            self.skoda_password, self.skoda_password_encrypted, "SKODA_PASSWORD"
        )

    def get_jlr_username(self) -> str:
        return self._get_or_decrypt(self.jlr_username, self.jlr_username_encrypted, "JLR_USERNAME")

    def get_jlr_password(self) -> str:
        return self._get_or_decrypt(self.jlr_password, self.jlr_password_encrypted, "JLR_PASSWORD")

    def get_audi_username(self) -> str:
        return self._get_or_decrypt(
            self.audi_username, self.audi_username_encrypted, "AUDI_USERNAME"
        )

    def get_audi_password(self) -> str:
        return self._get_or_decrypt(
            self.audi_password, self.audi_password_encrypted, "AUDI_PASSWORD"
        )

    def get_audi_spin(self) -> str:
        return self._get_or_decrypt(self.audi_spin, self.audi_spin_encrypted, "AUDI_SPIN")

    def get_ford_username(self) -> str:
        return self._get_or_decrypt(
            self.ford_username, self.ford_username_encrypted, "FORD_USERNAME"
        )

    def get_ford_password(self) -> str:
        return self._get_or_decrypt(
            self.ford_password, self.ford_password_encrypted, "FORD_PASSWORD"
        )

    def get_onstar_username(self) -> str:
        return self._get_or_decrypt(
            self.onstar_username, self.onstar_username_encrypted, "ONSTAR_USERNAME"
        )

    def get_onstar_password(self) -> str:
        return self._get_or_decrypt(
            self.onstar_password, self.onstar_password_encrypted, "ONSTAR_PASSWORD"
        )

    def get_onstar_pin(self) -> str:
        return self._get_or_decrypt(self.onstar_pin, self.onstar_pin_encrypted, "ONSTAR_PIN")

    def get_mercedes_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.mercedes_client_secret,
            self.mercedes_client_secret_encrypted,
            "MERCEDES_CLIENT_SECRET",
        )

    def get_mercedes_access_token(self) -> str:
        return self._get_or_decrypt(
            self.mercedes_access_token,
            self.mercedes_access_token_encrypted,
            "MERCEDES_ACCESS_TOKEN",
        )

    def get_mercedes_refresh_token(self) -> str:
        return self._get_or_decrypt(
            self.mercedes_refresh_token,
            self.mercedes_refresh_token_encrypted,
            "MERCEDES_REFRESH_TOKEN",
        )

    def get_volvo_username(self) -> str:
        return self._get_or_decrypt(
            self.volvo_username, self.volvo_username_encrypted, "VOLVO_USERNAME"
        )

    def get_volvo_password(self) -> str:
        return self._get_or_decrypt(
            self.volvo_password, self.volvo_password_encrypted, "VOLVO_PASSWORD"
        )

    def get_volvo_vcc_api_key(self) -> str:
        return self._get_or_decrypt(
            self.volvo_vcc_api_key, self.volvo_vcc_api_key_encrypted, "VOLVO_VCC_API_KEY"
        )

    def get_polestar_username(self) -> str:
        return self._get_or_decrypt(
            self.polestar_username, self.polestar_username_encrypted, "POLESTAR_USERNAME"
        )

    def get_polestar_password(self) -> str:
        return self._get_or_decrypt(
            self.polestar_password, self.polestar_password_encrypted, "POLESTAR_PASSWORD"
        )

    def get_toyota_username(self) -> str:
        return self._get_or_decrypt(
            self.toyota_username, self.toyota_username_encrypted, "TOYOTA_USERNAME"
        )

    def get_toyota_password(self) -> str:
        return self._get_or_decrypt(
            self.toyota_password, self.toyota_password_encrypted, "TOYOTA_PASSWORD"
        )

    def get_nissan_username(self) -> str:
        return self._get_or_decrypt(
            self.nissan_username, self.nissan_username_encrypted, "NISSAN_USERNAME"
        )

    def get_nissan_password(self) -> str:
        return self._get_or_decrypt(
            self.nissan_password, self.nissan_password_encrypted, "NISSAN_PASSWORD"
        )

    def get_honda_username(self) -> str:
        return self._get_or_decrypt(
            self.honda_username, self.honda_username_encrypted, "HONDA_USERNAME"
        )

    def get_honda_password(self) -> str:
        return self._get_or_decrypt(
            self.honda_password, self.honda_password_encrypted, "HONDA_PASSWORD"
        )

    def get_stellantis_username(self) -> str:
        return self._get_or_decrypt(
            self.stellantis_username, self.stellantis_username_encrypted, "STELLANTIS_USERNAME"
        )

    def get_stellantis_password(self) -> str:
        return self._get_or_decrypt(
            self.stellantis_password, self.stellantis_password_encrypted, "STELLANTIS_PASSWORD"
        )

    def get_stellantis_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.stellantis_client_secret,
            self.stellantis_client_secret_encrypted,
            "STELLANTIS_CLIENT_SECRET",
        )

    def get_rivian_username(self) -> str:
        return self._get_or_decrypt(
            self.rivian_username, self.rivian_username_encrypted, "RIVIAN_USERNAME"
        )

    def get_rivian_password(self) -> str:
        return self._get_or_decrypt(
            self.rivian_password, self.rivian_password_encrypted, "RIVIAN_PASSWORD"
        )

    def get_cupra_username(self) -> str:
        return self._get_or_decrypt(
            self.cupra_username, self.cupra_username_encrypted, "CUPRA_USERNAME"
        )

    def get_cupra_password(self) -> str:
        return self._get_or_decrypt(
            self.cupra_password, self.cupra_password_encrypted, "CUPRA_PASSWORD"
        )

    def get_cupra_api_key(self) -> str:
        return self._get_or_decrypt(
            self.cupra_api_key, self.cupra_api_key_encrypted, "CUPRA_API_KEY"
        )

    def get_seat_username(self) -> str:
        return self._get_or_decrypt(
            self.seat_username, self.seat_username_encrypted, "SEAT_USERNAME"
        )

    def get_seat_password(self) -> str:
        return self._get_or_decrypt(
            self.seat_password, self.seat_password_encrypted, "SEAT_PASSWORD"
        )

    def get_lucid_username(self) -> str:
        return self._get_or_decrypt(
            self.lucid_username, self.lucid_username_encrypted, "LUCID_USERNAME"
        )

    def get_lucid_password(self) -> str:
        return self._get_or_decrypt(
            self.lucid_password, self.lucid_password_encrypted, "LUCID_PASSWORD"
        )

    def get_byd_username(self) -> str:
        return self._get_or_decrypt(self.byd_username, self.byd_username_encrypted, "BYD_USERNAME")

    def get_byd_password(self) -> str:
        return self._get_or_decrypt(self.byd_password, self.byd_password_encrypted, "BYD_PASSWORD")

    def get_byd_app_secret(self) -> str:
        return (
            self._get_or_decrypt(
                self.byd_app_secret, self.byd_app_secret_encrypted, "BYD_APP_SECRET", required=False
            )
            or "byd_eu_secret_2023"
        )

    def get_nio_username(self) -> str:
        return self._get_or_decrypt(self.nio_username, self.nio_username_encrypted, "NIO_USERNAME")

    def get_nio_password(self) -> str:
        return self._get_or_decrypt(self.nio_password, self.nio_password_encrypted, "NIO_PASSWORD")

    def get_nio_client_secret(self) -> str:
        return (
            self._get_or_decrypt(
                self.nio_client_secret,
                self.nio_client_secret_encrypted,
                "NIO_CLIENT_SECRET",
                required=False,
            )
            or "nio_app_secret_2023"
        )

    def get_xpeng_username(self) -> str:
        return self._get_or_decrypt(
            self.xpeng_username, self.xpeng_username_encrypted, "XPENG_USERNAME"
        )

    def get_xpeng_password(self) -> str:
        return self._get_or_decrypt(
            self.xpeng_password, self.xpeng_password_encrypted, "XPENG_PASSWORD"
        )

    def get_xpeng_client_secret(self) -> str:
        return (
            self._get_or_decrypt(
                self.xpeng_client_secret,
                self.xpeng_client_secret_encrypted,
                "XPENG_CLIENT_SECRET",
                required=False,
            )
            or "xpeng_app_secret"
        )

    # ── OAuth2 getters ────────────────────────────────────────────

    def get_oauth_jwt_secret(self) -> str:
        secret = self._get_or_decrypt(
            self.oauth_jwt_secret, self.oauth_jwt_secret_encrypted, "OAUTH_JWT_SECRET"
        )
        if secret and len(secret) < 32:
            raise ValueError("OAUTH_JWT_SECRET must be at least 32 characters (256 bits) for HS256")
        return secret

    def get_oauth_token_expiry_seconds(self) -> int:
        expiry = int(self.oauth_token_expiry_seconds)
        if expiry <= 0:
            raise ValueError("OAUTH_TOKEN_EXPIRY_SECONDS must be a positive integer")
        return expiry

    def get_oauth_zeroclaw_client_id(self) -> str:
        return self.oauth_zeroclaw_client_id

    def get_oauth_zeroclaw_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.oauth_zeroclaw_client_secret,
            self.oauth_zeroclaw_client_secret_encrypted,
            "OAUTH_ZEROCLAW_CLIENT_SECRET",
        )

    def get_oauth_alexa_client_id(self) -> str:
        return self.oauth_alexa_client_id

    def get_oauth_alexa_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.oauth_alexa_client_secret,
            self.oauth_alexa_client_secret_encrypted,
            "OAUTH_ALEXA_CLIENT_SECRET",
        )

    def get_oauth_google_home_client_id(self) -> str:
        return self.oauth_google_home_client_id

    def get_oauth_google_home_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.oauth_google_home_client_secret,
            self.oauth_google_home_client_secret_encrypted,
            "OAUTH_GOOGLE_HOME_CLIENT_SECRET",
        )

    def get_oauth_command_router_client_id(self) -> str:
        return self.oauth_command_router_client_id

    def get_oauth_command_router_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.oauth_command_router_client_secret,
            self.oauth_command_router_client_secret_encrypted,
            "OAUTH_COMMAND_ROUTER_CLIENT_SECRET",
        )

    def get_oauth_desktop_client_id(self) -> str:
        return self.oauth_desktop_client_id

    def get_oauth_desktop_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.oauth_desktop_client_secret,
            self.oauth_desktop_client_secret_encrypted,
            "OAUTH_DESKTOP_CLIENT_SECRET",
        )

    # ── Channel OAuth2 getters ────────────────────────────────────

    def get_slack_client_secret(self) -> str:
        return self._get_or_decrypt(
            self.slack_client_secret, self.slack_client_secret_encrypted, "SLACK_CLIENT_SECRET"
        )

    def get_meta_app_secret(self) -> str:
        return self._get_or_decrypt(
            self.meta_app_secret, self.meta_app_secret_encrypted, "META_APP_SECRET"
        )

    def get_lark_app_secret(self) -> str:
        return self._get_or_decrypt(
            self.lark_app_secret, self.lark_app_secret_encrypted, "LARK_APP_SECRET"
        )
