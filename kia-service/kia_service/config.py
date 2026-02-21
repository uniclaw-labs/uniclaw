from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    kia_username: str
    kia_password: str = ""
    kia_password_encrypted: str = ""
    kia_vehicle_id: str = ""
    kia_otp_notify_type: str = "EMAIL"
    kia_api_token: str
    kia_service_host: str = "127.0.0.1"
    kia_service_port: int = 8100
    token_persist_path: str = "./kia_session.json"
    secrets_key_path: str = "/app/secrets/encryption.key"

    model_config = {"env_file": ".env", "extra": "ignore"}

    def get_password(self) -> str:
        """Return the Kia password, decrypting if necessary."""
        if self.kia_password:
            return self.kia_password
        if self.kia_password_encrypted:
            from .crypto import decrypt_value, load_key

            key_path = Path(self.secrets_key_path)
            if not key_path.exists():
                raise ValueError(
                    f"Encrypted password set but key file not found: {self.secrets_key_path}"
                )
            key = load_key(key_path)
            return decrypt_value(self.kia_password_encrypted, key)
        raise ValueError("Set KIA_PASSWORD or KIA_PASSWORD_ENCRYPTED in your .env")
