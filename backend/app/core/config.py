import base64
import binascii
from functools import lru_cache
import json
import re
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

MIN_JWT_SECRET_BYTES = 32  # 256-bit minimum entropy requirement for HS256 secrets
GITHUB_ENCRYPTION_KEY_BYTES = 32  # AES-256 key length in bytes


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application metadata
    APP_NAME: str = "intelligent-software-project-analysis"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # Service URLs
    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_URL: str = "http://localhost:8000"

    # PostgreSQL database configuration
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "software_intelligence_db"
    DB_USER: str = "postgres"
    DB_PASSWORD: Optional[str] = Field(default=None)
    DATABASE_URL: Optional[str] = Field(default=None)

    # Authentication configuration
    JWT_SECRET: Optional[str] = Field(default=None)
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # Cookie & CSRF configuration
    AUTH_COOKIE_NAME: str = "access_token"
    AUTH_COOKIE_SECURE: Optional[bool] = Field(default=None)
    AUTH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    AUTH_COOKIE_PATH: str = "/api/v1"
    CSRF_COOKIE_NAME: str = "csrf_token"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"
    CSRF_COOKIE_PATH: str = "/api/v1"

    # Rate-limiting configuration (in-memory sliding window per client IP & endpoint)
    AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS: int = 5
    AUTH_RATE_LIMIT_LOGIN_WINDOW_SECONDS: int = 60
    AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS: int = 5
    AUTH_RATE_LIMIT_REGISTER_WINDOW_SECONDS: int = 60
    TRUST_PROXY_HEADERS: bool = False
    TRUSTED_PROXY_IPS: str = ""

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        """Strictly allow only HS256 for JWT signing and verification."""
        if value != "HS256":
            raise ValueError("JWT_ALGORITHM must be 'HS256'.")
        return value

    @field_validator("JWT_ACCESS_TOKEN_EXPIRE_MINUTES")
    @classmethod
    def validate_access_token_expire_minutes(cls, value: int) -> int:
        """Ensure access token lifetime is a positive integer."""
        if value <= 0:
            raise ValueError("JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be greater than 0.")
        return value

    @field_validator("AUTH_COOKIE_SAMESITE", mode="before")
    @classmethod
    def normalize_samesite(cls, value: str) -> str:
        """Normalize SameSite cookie attribute to lowercase."""
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator(
        "AUTH_RATE_LIMIT_LOGIN_MAX_REQUESTS",
        "AUTH_RATE_LIMIT_LOGIN_WINDOW_SECONDS",
        "AUTH_RATE_LIMIT_REGISTER_MAX_REQUESTS",
        "AUTH_RATE_LIMIT_REGISTER_WINDOW_SECONDS",
    )
    @classmethod
    def validate_positive_rate_limits(cls, value: int) -> int:
        """Ensure rate-limit thresholds and windows are positive."""
        if value <= 0:
            raise ValueError("Rate-limit configuration values must be greater than 0.")
        return value

    @property
    def auth_cookie_secure(self) -> bool:
        """Enforce Secure cookies in production; allow explicit toggle in non-production."""
        if self.APP_ENV.strip().lower() == "production":
            return True
        if self.AUTH_COOKIE_SECURE is not None:
            return self.AUTH_COOKIE_SECURE
        return False

    @property
    def trusted_proxy_ip_set(self) -> set[str]:
        """Return set of trusted reverse-proxy IP addresses."""
        return {ip.strip() for ip in self.TRUSTED_PROXY_IPS.split(",") if ip.strip()}

    def require_jwt_secret(self) -> str:
        """Return validated JWT_SECRET with at least 256 bits (32 bytes) of entropy."""
        secret = self.JWT_SECRET or ""
        if not secret.strip() or len(secret.encode("utf-8")) < MIN_JWT_SECRET_BYTES:
            raise ValueError(
                "JWT_SECRET must be configured with at least 32 bytes (256 bits) of entropy."
            )
        return secret

    # GitHub App & OAuth integration configuration
    GITHUB_APP_CLIENT_ID: Optional[str] = Field(default=None)
    GITHUB_APP_CLIENT_SECRET: Optional[str] = Field(default=None)
    GITHUB_APP_ID: Optional[str] = Field(default=None)
    GITHUB_APP_SLUG: Optional[str] = Field(default=None)
    GITHUB_APP_PRIVATE_KEY: Optional[str] = Field(default=None)
    GITHUB_APP_CALLBACK_URL: str = "http://localhost:8000/api/v1/integrations/github/callback"
    GITHUB_TOKEN_ENCRYPTION_KEYS: Optional[str] = Field(default=None)
    GITHUB_TOKEN_ACTIVE_KEY_VERSION: str = "1"
    GITHUB_APP_FRONTEND_SUCCESS_URL: str = "http://localhost:5173/repositories?github=connected"
    GITHUB_APP_FRONTEND_FAILURE_URL: str = "http://localhost:5173/repositories?github=error"
    GITHUB_OAUTH_STATE_EXPIRE_MINUTES: int = 10
    GITHUB_TOKEN_REFRESH_LEEWAY_SECONDS: int = 300
    GITHUB_API_BASE_URL: str = "https://api.github.com"
    GITHUB_API_TIMEOUT_SECONDS: float = 15.0
    GITHUB_API_MAX_RETRIES: int = 2
    GITHUB_OAUTH_AUTHORIZE_URL: str = "https://github.com/login/oauth/authorize"
    GITHUB_OAUTH_TOKEN_URL: str = "https://github.com/login/oauth/access_token"

    # Repository artifact synchronization & background worker configuration (Phase 3.4)
    SYNC_HISTORY_LOOKBACK_DAYS: int = 90
    SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT: int = 500
    SYNC_PAGE_SIZE: int = 100
    SYNC_MAX_PAGES_PER_STAGE: int = 100
    SYNC_WORKER_POLL_INTERVAL_SECONDS: float = 2.0
    SYNC_WORKER_HEARTBEAT_INTERVAL_SECONDS: float = 10.0
    SYNC_JOB_STALE_TIMEOUT_SECONDS: int = 120
    SYNC_JOB_MAX_RETRIES: int = 3
    SYNC_RETRY_BASE_DELAY_SECONDS: int = 15
    SYNC_RETRY_MAX_DELAY_SECONDS: int = 300

    # Extended artifact synchronization bounds (Phase 3.5)
    SYNC_COMMIT_LOOKBACK_DAYS: int = 90
    SYNC_MAX_COMMITS_PER_RUN: int = 500
    SYNC_MAX_FILES_PER_COMMIT: int = 300
    SYNC_MAX_COMMENTS_PER_TYPE: int = 500
    SYNC_MAX_RELEASES_PER_RUN: int = 100
    SYNC_DOC_MAX_FILE_SIZE_BYTES: int = 1048576
    SYNC_DOC_MAX_FILES_PER_RUN: int = 100
    SYNC_DOC_SUPPORTED_EXTENSIONS: str = ".md,.mdx,.txt,.rst,.adoc"

    @field_validator(
        "SYNC_HISTORY_LOOKBACK_DAYS",
        "SYNC_HISTORY_MAX_RECORDS_PER_ARTIFACT",
        "SYNC_JOB_MAX_RETRIES",
        "SYNC_COMMIT_LOOKBACK_DAYS",
        "SYNC_MAX_COMMITS_PER_RUN",
        "SYNC_MAX_FILES_PER_COMMIT",
        "SYNC_MAX_COMMENTS_PER_TYPE",
        "SYNC_MAX_RELEASES_PER_RUN",
        "SYNC_DOC_MAX_FILES_PER_RUN",
    )
    @classmethod
    def validate_non_negative_sync_limits(cls, value: int) -> int:
        """Ensure historical limits and max retry counts are zero or positive."""
        if value < 0:
            raise ValueError("Synchronization limit values must be non-negative.")
        return value

    @field_validator("SYNC_DOC_MAX_FILE_SIZE_BYTES")
    @classmethod
    def validate_doc_size_limit(cls, value: int) -> int:
        """Ensure documentation file-size limit is positive and safely bounded."""
        if value <= 0:
            raise ValueError("SYNC_DOC_MAX_FILE_SIZE_BYTES must be greater than 0.")
        return value

    @field_validator("SYNC_PAGE_SIZE")
    @classmethod
    def validate_sync_page_size(cls, value: int) -> int:
        """Clamp GitHub REST per_page bounds (1-100)."""
        if value < 1 or value > 100:
            raise ValueError("SYNC_PAGE_SIZE must be between 1 and 100.")
        return value

    @field_validator(
        "SYNC_MAX_PAGES_PER_STAGE",
        "SYNC_JOB_STALE_TIMEOUT_SECONDS",
        "SYNC_RETRY_BASE_DELAY_SECONDS",
        "SYNC_RETRY_MAX_DELAY_SECONDS",
    )
    @classmethod
    def validate_positive_sync_ints(cls, value: int) -> int:
        """Ensure positive integer thresholds for worker polling, retries, and stale recovery."""
        if value <= 0:
            raise ValueError("Synchronization timing and page thresholds must be greater than 0.")
        return value

    @field_validator("SYNC_WORKER_POLL_INTERVAL_SECONDS", "SYNC_WORKER_HEARTBEAT_INTERVAL_SECONDS")
    @classmethod
    def validate_positive_sync_floats(cls, value: float) -> float:
        """Ensure positive worker polling and heartbeat intervals."""
        if value <= 0:
            raise ValueError("Worker interval settings must be greater than 0.")
        return value

    # Legacy reserved placeholders retained for compatibility
    GITHUB_CLIENT_ID: Optional[str] = Field(default=None)
    GITHUB_CLIENT_SECRET: Optional[str] = Field(default=None)
    GITHUB_ACCESS_TOKEN: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("GITHUB_ACCESS_TOKEN", "GITHUB_TOKEN"),
    )

    # Neo4j configuration (Reserved for future phase)
    NEO4J_URI: str = "bolt://localhost:7687"
    NEO4J_USERNAME: str = "neo4j"
    NEO4J_PASSWORD: Optional[str] = Field(default=None)

    # ChromaDB configuration (Reserved for future phase)
    CHROMA_HOST: str = "localhost"
    CHROMA_PORT: int = 8001

    # LLM configuration (Reserved for future phase)
    LLM_PROVIDER: str = ""
    LLM_API_KEY: Optional[str] = Field(default=None)

    @property
    def resolved_database_url(self) -> Optional[str | URL]:
        """Return explicit DATABASE_URL or build a psycopg URL when DB_PASSWORD is provided."""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        if self.DB_PASSWORD:
            return URL.create(
                drivername="postgresql+psycopg",
                username=self.DB_USER,
                password=self.DB_PASSWORD,
                host=self.DB_HOST,
                port=self.DB_PORT,
                database=self.DB_NAME,
            )
        return None

    @property
    def effective_log_level(self) -> str:
        """Resolve log level, preferring DEBUG when DEBUG mode is enabled."""
        if self.DEBUG and self.LOG_LEVEL.upper() == "INFO":
            return "DEBUG"
        return self.LOG_LEVEL.upper()

    @property
    def cors_origins(self) -> list[str]:
        """Return an explicit allow-list of trusted frontend origins."""
        origins = [
            origin.strip().rstrip("/")
            for origin in self.FRONTEND_URL.split(",")
            if origin.strip() and origin.strip() != "*"
        ]
        return origins or ["http://localhost:5173"]

    @property
    def github_app_install_url(self) -> str:
        """Return safe GitHub App installation URL from configured slug or fallback settings URL."""
        slug = (self.GITHUB_APP_SLUG or "").strip()
        if slug and re.fullmatch(r"[A-Za-z0-9-]+", slug):
            return f"https://github.com/apps/{slug}/installations/new"
        return "https://github.com/settings/installations"

    @property
    def normalized_github_app_private_key(self) -> Optional[str]:
        """Normalize multi-line or \\n-escaped PEM private key for GitHub App JWT signing."""
        raw = (self.GITHUB_APP_PRIVATE_KEY or "").strip()
        if not raw:
            return None
        return raw.replace("\\n", "\n")

    @property
    def has_github_app_signing_credentials(self) -> bool:
        """Return True when both GITHUB_APP_ID and a non-empty GITHUB_APP_PRIVATE_KEY are configured."""
        return bool((self.GITHUB_APP_ID or "").strip() and self.normalized_github_app_private_key)

    @property
    def supported_doc_extension_set(self) -> frozenset[str]:
        """Return lowercase allow-listed text documentation file extensions."""
        items = {
            ext.strip().lower()
            for ext in self.SYNC_DOC_SUPPORTED_EXTENSIONS.split(",")
            if ext.strip() and ext.strip().startswith(".")
        }
        return frozenset(items or {".md", ".txt", ".rst", ".adoc"})

    @staticmethod
    def _decode_aes256_key(raw_key: str, version: str) -> bytes:
        cleaned = raw_key.strip()
        if not cleaned:
            raise ValueError(f"Encryption key for version '{version}' must not be empty.")
        # Support both standard and URL-safe Base64 (with or without trailing '=' padding).
        padded = cleaned + "=" * (-len(cleaned) % 4)
        for decoder in (base64.urlsafe_b64decode, base64.b64decode):
            try:
                decoded = decoder(padded.encode("ascii"))
                if len(decoded) == GITHUB_ENCRYPTION_KEY_BYTES:
                    return decoded
            except (binascii.Error, ValueError):
                continue
        raise ValueError(
            f"Encryption key for version '{version}' must decode to exactly {GITHUB_ENCRYPTION_KEY_BYTES} bytes."
        )

    def parse_github_encryption_keys(self) -> dict[str, bytes]:
        """Parse and validate configured multi-version AES-256 keys without fallback secrets."""
        raw = (self.GITHUB_TOKEN_ENCRYPTION_KEYS or "").strip()
        if not raw:
            raise ValueError("GITHUB_TOKEN_ENCRYPTION_KEYS is not configured.")

        raw_map: dict[str, str] = {}
        if raw.startswith("{"):
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("GITHUB_TOKEN_ENCRYPTION_KEYS JSON is invalid.") from exc
            if not isinstance(loaded, dict) or not loaded:
                raise ValueError("GITHUB_TOKEN_ENCRYPTION_KEYS JSON must be a non-empty object.")
            for version, key_val in loaded.items():
                if not isinstance(version, str) or not version.strip() or not isinstance(key_val, str):
                    raise ValueError("Invalid key entry in GITHUB_TOKEN_ENCRYPTION_KEYS.")
                raw_map[version.strip()] = key_val
        else:
            for item in raw.split(","):
                entry = item.strip()
                if not entry:
                    continue
                if "=" in entry:
                    version, key_val = entry.split("=", 1)
                elif ":" in entry:
                    version, key_val = entry.split(":", 1)
                else:
                    raise ValueError(
                        "GITHUB_TOKEN_ENCRYPTION_KEYS entries must use 'version=base64key' or JSON object format."
                    )
                version = version.strip()
                if not version:
                    raise ValueError("Key version identifier in GITHUB_TOKEN_ENCRYPTION_KEYS cannot be empty.")
                raw_map[version] = key_val

        if not raw_map:
            raise ValueError("GITHUB_TOKEN_ENCRYPTION_KEYS contains no valid key entries.")

        return {
            version: self._decode_aes256_key(key_val, version)
            for version, key_val in raw_map.items()
        }

    def require_github_encryption_keyring(self) -> tuple[dict[str, bytes], str]:
        """Return validated (keyring, active_key_version) for GitHub token encryption."""
        keyring = self.parse_github_encryption_keys()
        active_version = (self.GITHUB_TOKEN_ACTIVE_KEY_VERSION or "").strip()
        if not active_version:
            raise ValueError("GITHUB_TOKEN_ACTIVE_KEY_VERSION must be configured.")
        if active_version not in keyring:
            raise ValueError(
                f"Active encryption key version '{active_version}' is missing from GITHUB_TOKEN_ENCRYPTION_KEYS."
            )
        return keyring, active_version

    @staticmethod
    def _origin_of(url: str) -> str:
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return ""
        return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")

    def validate_github_app_config(self, *, require_oauth: bool = True, require_encryption: bool = True) -> None:
        """Validate GitHub App OAuth settings, redirect URL allow-lists, and encryption keyring."""
        if require_oauth:
            if not (self.GITHUB_APP_CLIENT_ID or "").strip():
                raise ValueError("GITHUB_APP_CLIENT_ID is not configured.")
            if not (self.GITHUB_APP_CLIENT_SECRET or "").strip():
                raise ValueError("GITHUB_APP_CLIENT_SECRET is not configured.")
            if not (self.GITHUB_APP_ID or "").strip():
                raise ValueError("GITHUB_APP_ID is not configured.")
            if not self._origin_of(self.GITHUB_APP_CALLBACK_URL):
                raise ValueError("GITHUB_APP_CALLBACK_URL must be an absolute http(s) URL.")
            trusted_origins = set(self.cors_origins)
            if self._origin_of(self.GITHUB_APP_FRONTEND_SUCCESS_URL) not in trusted_origins:
                raise ValueError("GITHUB_APP_FRONTEND_SUCCESS_URL origin must match FRONTEND_URL.")
            if self._origin_of(self.GITHUB_APP_FRONTEND_FAILURE_URL) not in trusted_origins:
                raise ValueError("GITHUB_APP_FRONTEND_FAILURE_URL origin must match FRONTEND_URL.")
            if self.GITHUB_OAUTH_STATE_EXPIRE_MINUTES <= 0:
                raise ValueError("GITHUB_OAUTH_STATE_EXPIRE_MINUTES must be positive.")

        if require_encryption:
            self.require_github_encryption_keyring()


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
