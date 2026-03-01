from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Kia-specific credentials (provider-level, optional for demo-only mode)
    kia_username: str = ""
    kia_username_encrypted: str = ""
    kia_password: str = ""
    kia_password_encrypted: str = ""
    kia_vehicle_id: str = ""
    kia_vehicle_id_encrypted: str = ""
    kia_otp_notify_type: str = ""
    kia_otp_notify_type_encrypted: str = ""

    # Framework-level settings (VEHICLE_* preferred, KIA_* fallback)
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
    token_persist_path: str = "./vehicle_session.json"
    secrets_key_path: str = "/app/secrets/encryption.key"

    # Demo provider
    demo_enabled: bool = False

    model_config = {"env_file": ".env", "extra": "ignore"}

    def _decrypt(self, encrypted_value: str) -> str:
        """Decrypt a Fernet-encrypted value using the secrets key."""
        from .crypto import decrypt_value, load_key

        key_path = Path(self.secrets_key_path)
        if not key_path.exists():
            raise ValueError(
                f"Encrypted value set but key file not found: {self.secrets_key_path}"
            )
        key = load_key(key_path)
        return decrypt_value(encrypted_value, key)

    def _get_or_decrypt(
        self, plain: str, encrypted: str, name: str, required: bool = False
    ) -> str:
        """Return plain value, or decrypt encrypted value, or raise/return empty."""
        if plain:
            return plain
        if encrypted:
            return self._decrypt(encrypted)
        if required:
            raise ValueError(f"Set {name} or {name}_ENCRYPTED in your .env")
        return ""

    def get_password(self) -> str:
        """Return the Kia password, decrypting if necessary."""
        return self._get_or_decrypt(
            self.kia_password, self.kia_password_encrypted,
            "KIA_PASSWORD", required=True,
        )

    def get_vehicle_api_token(self) -> str:
        """Return the vehicle API token, decrypting if necessary."""
        return self._get_or_decrypt(
            self.vehicle_api_token, self.vehicle_api_token_encrypted,
            "VEHICLE_API_TOKEN", required=True,
        )

    def get_kia_username(self) -> str:
        """Return the Kia username, decrypting if necessary."""
        return self._get_or_decrypt(
            self.kia_username, self.kia_username_encrypted, "KIA_USERNAME",
        )

    def get_kia_vehicle_id(self) -> str:
        """Return the Kia vehicle ID, decrypting if necessary."""
        return self._get_or_decrypt(
            self.kia_vehicle_id, self.kia_vehicle_id_encrypted, "KIA_VEHICLE_ID",
        )

    def get_kia_otp_notify_type(self) -> str:
        """Return the OTP notification type, decrypting if necessary."""
        return self._get_or_decrypt(
            self.kia_otp_notify_type, self.kia_otp_notify_type_encrypted,
            "KIA_OTP_NOTIFY_TYPE",
        ) or "EMAIL"
