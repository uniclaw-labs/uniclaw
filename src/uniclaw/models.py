from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class OtpSubmit(BaseModel):
    code: str = Field(..., min_length=4, max_length=8, pattern=r"^\d{4,8}$")


class ClimateStartRequest(BaseModel):
    temp: int = Field(default=72, ge=62, le=82)
    defrost: bool = False
    heating: bool = False
    duration: int | None = Field(default=None, ge=1, le=60)
    steering_wheel_heat: int = Field(default=0, ge=0, le=2)
    driver_seat: int = Field(default=0, ge=0, le=6)
    passenger_seat: int = Field(default=0, ge=0, le=6)
    left_rear_seat: int = Field(default=0, ge=0, le=6)
    right_rear_seat: int = Field(default=0, ge=0, le=6)


class ChargeLimitsRequest(BaseModel):
    ac: int = Field(default=90, ge=50, le=100)
    dc: int = Field(default=90, ge=50, le=100)


class ProviderRegistrationRequest(BaseModel):
    """Request to register and authenticate a provider with credentials."""
    provider_type: str = Field(..., pattern=r"^[a-z_]+$")
    credentials: dict = Field(...)  # Provider-specific credentials


class TeslaAuthRequest(BaseModel):
    callback_url: str | None = Field(default=None, max_length=4096)
    force_oauth: bool = False

    @field_validator("callback_url")
    @classmethod
    def validate_callback_url_scheme(cls, v: str | None) -> str | None:
        if v is None:
            return v
        scheme = urlsplit(v).scheme
        if scheme not in ("http", "https"):
            raise ValueError("callback_url must be an http or https URL")
        return v
