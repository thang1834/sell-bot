"""Application settings loaded from the environment, failing fast on bad values."""

from __future__ import annotations

import base64
import binascii
from enum import StrEnum
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDERS = (
    "replace-with",
    "change-me",
    "changeme",
    "example.invalid",
    "your-",
    "placeholder",
)


class TelegramMode(StrEnum):
    POLLING = "polling"
    WEBHOOK = "webhook"


class Settings(BaseSettings):
    """Runtime configuration. Required secrets have no usable defaults."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    default_language: str = "vi"
    timezone: str = "Asia/Ho_Chi_Minh"

    database_url: str = Field(min_length=1)
    redis_url: str = "redis://localhost:6379/0"

    encryption_master_key: str = Field(min_length=1)

    platform_bot_token: str = Field(min_length=1)
    telegram_mode: TelegramMode = TelegramMode.POLLING
    webhook_base_url: str = ""
    webhook_secret: str = ""
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8080

    platform_admin_telegram_ids: str = ""

    payment_intent_ttl_minutes: int = 30
    stock_reservation_ttl_minutes: int = 15
    reconciliation_interval_seconds: int = 60
    rate_limit_per_minute: int = 30

    # Phase 3: Mini App + public API (40, 41). Mini App needs a public
    # HTTPS domain in production; empty disables the bot button.
    mini_app_base_url: str = ""
    public_api_rate_limit_per_minute: int = 120
    partner_api_rate_limit_per_minute: int = 60
    # Google Sheets/Drive sync (optional). Two auth routes: OAuth of the
    # shop's own Google account (preferred when all three values are set;
    # backup files belong to that account, so no service-account quota
    # limit) or a service-account JSON that stays on disk. Secrets never
    # go in the database or chat.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_refresh_token: str = ""
    google_service_account_file: str = ""
    google_sync_interval_minutes: int = 0  # platform default; 0 = manual only
    google_drive_backup_keep: int = 7

    # Phase 3: direct VCB adapter (42). Platform kill switch, off by
    # default. Protocol constants are configuration, never hard-coded;
    # Walter must confirm them against the live bank before enabling.
    vcb_direct_enabled: bool = False
    vcb_base_url: str = ""
    vcb_public_key_pem: str = ""
    vcb_static_auth: str = ""
    vcb_hash_salt: str = ""
    vcb_browser_id: str = ""

    @field_validator("database_url", "encryption_master_key", "platform_bot_token")
    @classmethod
    def reject_placeholders(cls, value: str) -> str:
        lowered = value.strip().lower()
        if any(marker in lowered for marker in _PLACEHOLDERS):
            raise ValueError("value is still a placeholder; set a real value in .env")
        return value.strip()

    @field_validator("default_language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        if value not in {"vi", "en"}:
            raise ValueError("default_language must be 'vi' or 'en'")
        return value

    @field_validator(
        "payment_intent_ttl_minutes",
        "stock_reservation_ttl_minutes",
        "reconciliation_interval_seconds",
        "rate_limit_per_minute",
        "public_api_rate_limit_per_minute",
        "partner_api_rate_limit_per_minute",
        "google_drive_backup_keep",
        "webhook_port",
    )
    @classmethod
    def validate_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("value must be positive")
        return value

    @model_validator(mode="after")
    def validate_cross_fields(self) -> Settings:
        # The master key must decode to exactly 32 bytes for AES-256-GCM.
        try:
            key = base64.b64decode(self.encryption_master_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("encryption_master_key must be base64-encoded") from exc
        if len(key) != 32:
            raise ValueError("encryption_master_key must decode to exactly 32 bytes")
        if ":" not in self.platform_bot_token:
            raise ValueError("platform_bot_token does not look like a Telegram bot token")
        if self.telegram_mode is TelegramMode.WEBHOOK:
            if not self.webhook_base_url.startswith("https://"):
                raise ValueError("webhook mode requires an https webhook_base_url")
            if any(marker in self.webhook_base_url for marker in _PLACEHOLDERS):
                raise ValueError("webhook_base_url is still a placeholder")
            if len(self.webhook_secret) < 16 or any(
                marker in self.webhook_secret.lower() for marker in _PLACEHOLDERS
            ):
                raise ValueError("webhook mode requires a webhook_secret of 16+ characters")
        return self

    @property
    def master_key_bytes(self) -> bytes:
        return base64.b64decode(self.encryption_master_key)

    @property
    def platform_admin_ids(self) -> frozenset[int]:
        ids = set()
        for part in self.platform_admin_telegram_ids.split(","):
            part = part.strip()
            if part:
                ids.add(int(part))
        return frozenset(ids)

    @property
    def google_oauth_configured(self) -> bool:
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.google_oauth_refresh_token
        )

    @property
    def google_configured(self) -> bool:
        return self.google_oauth_configured or bool(self.google_service_account_file)

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
