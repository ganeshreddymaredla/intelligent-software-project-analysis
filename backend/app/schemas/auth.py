import re

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.user import normalize_email
from app.schemas.user import UserResponse

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


def _validate_and_normalize_email(value: str) -> str:
    normalized = normalize_email(value)
    if len(normalized) > 255 or not EMAIL_PATTERN.match(normalized):
        raise ValueError("Please provide a valid email address.")
    return normalized


class RegisterRequest(BaseModel):
    """Request payload for user registration."""

    name: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name must not be empty.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_and_normalize_email(value)

    @model_validator(mode="after")
    def validate_passwords_match(self) -> "RegisterRequest":
        if self.password != self.confirm_password:
            raise ValueError("Password and confirm_password must match.")
        return self


class LoginRequest(BaseModel):
    """Request payload for user login."""

    email: str = Field(..., max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_and_normalize_email(value)


class AuthResponse(BaseModel):
    """Safe authentication response; access token is set via HttpOnly cookie."""

    message: str
    user: UserResponse


class LogoutResponse(BaseModel):
    """Response payload for user logout."""

    message: str


class CSRFTokenResponse(BaseModel):
    """Response payload for CSRF token bootstrap endpoint."""

    csrf_token: str
