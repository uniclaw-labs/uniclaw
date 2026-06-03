import ipaddress
import socket
from typing import Any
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


class VehicleIntentRequest(BaseModel):
    action: str = Field(..., pattern=r"^[a-z_]+$")
    params: dict[str, Any] = Field(default_factory=dict)


class VehicleIntentApproveRequest(BaseModel):
    approval_method: str | None = Field(default=None, pattern=r"^[a-z_]+$")
    step_up_proof: str | None = Field(default=None, max_length=4096)


class WebAuthnFinishRequest(BaseModel):
    """A completed WebAuthn registration response (client-side credential)."""

    credential: dict[str, Any] = Field(...)


class ProviderRegistrationRequest(BaseModel):
    """Request to register and authenticate a provider with credentials."""

    provider_type: str = Field(..., pattern=r"^[a-z_]+$")
    credentials: dict = Field(...)  # Provider-specific credentials

    @field_validator("credentials")
    @classmethod
    def validate_credentials_size(cls, v: dict) -> dict:
        if len(v) > 20:
            raise ValueError("credentials must not contain more than 20 keys")
        for key, val in v.items():
            if not isinstance(key, str) or len(key) > 128:
                raise ValueError("credentials keys must be strings of at most 128 characters")
            if not isinstance(val, str) or len(val) > 4096:
                raise ValueError("credentials values must be strings of at most 4096 characters")
        return v


class TeslaAuthRequest(BaseModel):
    callback_url: str | None = Field(default=None, max_length=4096)
    force_oauth: bool = False

    @field_validator("callback_url")
    @classmethod
    def validate_callback_url_scheme(cls, v: str | None) -> str | None:
        if v is None:
            return v
        parsed = urlsplit(v)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("callback_url must be an http or https URL")
        hostname = parsed.hostname
        if not hostname:
            raise ValueError("callback_url must include a hostname")
        # Block private/reserved IP ranges to prevent SSRF
        try:
            addr = ipaddress.ip_address(hostname)
            if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
                raise ValueError("callback_url must not point to a private/internal address")
        except ValueError as exc:
            if "private" in str(exc) or "internal" in str(exc):
                raise
            # Not an IP literal — resolve hostname and check
            try:
                resolved = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
                for _, _, _, _, sockaddr in resolved:
                    addr = ipaddress.ip_address(sockaddr[0])
                    if (
                        addr.is_private
                        or addr.is_loopback
                        or addr.is_reserved
                        or addr.is_link_local
                    ):
                        raise ValueError(
                            "callback_url must not resolve to a private/internal address"
                        )
            except socket.gaierror:
                pass  # DNS failure — will fail at call time
        return v
