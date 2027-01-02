"""Application configuration and startup validation."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import AnyHttpUrl, Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _is_valid_http_origin(origin: str) -> bool:
    parsed = urlparse(origin)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and parsed.path in {"", "/"}


class Settings(BaseSettings):
    """Validated runtime settings for the Marketly El Posts FastAPI service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "staging", "production"]
    supabase_url: AnyHttpUrl
    supabase_anon_key: SecretStr = Field(min_length=1)
    supabase_service_role_key: SecretStr = Field(min_length=1)
    database_url: SecretStr = Field(min_length=1)
    cors_origins: Annotated[list[str], NoDecode]
    jwt_mode: Literal["jwks", "hs256"] = "jwks"
    supabase_jwt_secret: SecretStr | None = None
    caption_timeout_s: float = Field(default=60.0, ge=1, le=300)
    image_timeout_s: float = Field(default=120.0, ge=1, le=600)
    verify_timeout_s: float = Field(default=8.0, gt=0, le=10)
    fake_providers: bool = False
    # PEM text of the CA that signs the database's TLS certificate (for Supabase, the
    # project's root certificate). Required for any non-loopback DATABASE_URL.
    database_ssl_root_cert: str | None = None
    git_sha: str = "unknown"
    sentry_dsn: SecretStr | None = None

    @field_validator("supabase_anon_key", "supabase_service_role_key", mode="after")
    @classmethod
    def _validate_non_empty_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must be non-empty")
        return value

    @field_validator("database_url", mode="after")
    @classmethod
    def _validate_database_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not (raw.startswith("postgres://") or raw.startswith("postgresql://")):
            raise ValueError("must start with postgres:// or postgresql://")
        parsed = urlparse(raw)
        if not parsed.netloc:
            raise ValueError("must include host")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            origins = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            origins = [str(item).strip() for item in value if str(item).strip()]
        else:
            raise ValueError("must be a comma-separated list of absolute origins")
        if not origins:
            raise ValueError("must specify at least one origin")
        for origin in origins:
            if not _is_valid_http_origin(origin):
                raise ValueError("each entry must be an absolute http(s) origin")
        return origins

    @field_validator("sentry_dsn", mode="before")
    @classmethod
    def _empty_sentry_dsn_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("sentry_dsn", mode="after")
    @classmethod
    def _validate_sentry_dsn(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("must be a valid http(s) URL")
        return value

    @field_validator("supabase_url", mode="after")
    @classmethod
    def _validate_supabase_url_transport(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        # The JWKS endpoint is the root of trust for bearer identity: plain HTTP is only
        # acceptable for the local loopback stack.
        if value.scheme != "https" and value.host not in {"localhost", "127.0.0.1", "[::1]", "::1"}:
            raise ValueError("must use https unless the host is localhost or 127.0.0.1")
        return value

    @model_validator(mode="after")
    def _validate_cross_field_rules(self) -> Settings:
        if self.environment != "development" and self.fake_providers:
            raise ValueError("FAKE_PROVIDERS must be false unless ENVIRONMENT=development")
        if self.environment != "development" and any(
            urlparse(origin).scheme != "https" for origin in self.cors_origins
        ):
            raise ValueError("CORS_ORIGINS must use https unless ENVIRONMENT=development")
        if (
            self.database_requires_verified_tls()
            and not (self.database_ssl_root_cert or "").strip()
        ):
            raise ValueError(
                "DATABASE_SSL_ROOT_CERT is required when DATABASE_URL is not a local "
                "loopback host: provider keys travel over this connection"
            )
        if self.jwt_mode == "hs256":
            secret = self.supabase_jwt_secret
            if secret is None or not secret.get_secret_value().strip():
                raise ValueError("SUPABASE_JWT_SECRET is required when JWT_MODE=hs256")
        return self

    def database_requires_verified_tls(self) -> bool:
        """Whether DATABASE_URL points anywhere but this machine (TLS must be verified)."""
        host = urlparse(self.database_url.get_secret_value().strip()).hostname or ""
        return host not in LOOPBACK_HOSTS


def _extract_variable_name(loc: tuple[int | str, ...]) -> str:
    if loc:
        return str(loc[0]).upper()
    return "SETTINGS"


def format_validation_errors(exc: ValidationError) -> list[str]:
    """Format Pydantic validation errors without ever exposing setting values."""
    lines: list[str] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        msg = str(err.get("msg", "invalid value"))
        if msg.startswith("Value error, "):
            msg = msg.removeprefix("Value error, ")
        if not loc and "FAKE_PROVIDERS" in msg:
            var_name = "FAKE_PROVIDERS"
        elif not loc and "CORS_ORIGINS" in msg:
            var_name = "CORS_ORIGINS"
        elif not loc and "SUPABASE_JWT_SECRET" in msg:
            var_name = "SUPABASE_JWT_SECRET"
        else:
            var_name = _extract_variable_name(loc)
        lines.append(f"config error: {var_name}: {msg}")
    return lines


@lru_cache
def get_settings() -> Settings:
    """Return cached validated application settings."""
    return Settings()  # type: ignore[call-arg]


def openapi_export_settings() -> Settings:
    """Return placeholder non-production settings for deterministic OpenAPI export."""
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        environment="development",
        supabase_url=AnyHttpUrl("http://127.0.0.1:54321"),
        supabase_anon_key=SecretStr("export-only-anon-key"),
        supabase_service_role_key=SecretStr("export-only-service-role-key"),
        database_url=SecretStr("postgresql://postgres:postgres@127.0.0.1:54322/postgres"),
        cors_origins=["http://localhost:3000"],
        git_sha="openapi-export",
    )
