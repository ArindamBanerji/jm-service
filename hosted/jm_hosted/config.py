"""Hosted API settings captured once for the application."""
from functools import cached_property
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from sqlalchemy.exc import ArgumentError
from jm_hosted.storage.database_url import normalize_database_url
from jm_hosted.storage.erasure import async_url, validate_journal_url

APP_VERSION = "3.3.0"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore", frozen=True)
    jm_env: str = "development"
    jm_version: str = APP_VERSION
    database_url: str = Field(default="", repr=False)
    key_pepper: str = Field(default="", repr=False)
    zdr_master_key: str = Field(default="", repr=False)
    zdr_key_version: int = Field(default=1, ge=1)
    zdr_previous_keys: dict[int, str] = Field(default_factory=dict, repr=False)
    cursor_signing_key: str = Field(default="", repr=False)
    operator_token: str = Field(default="", repr=False)
    jm_db_schema: str = ""
    jm_purge_journal_url: str = Field(default="", repr=False)
    port: int = 8000
    cors_origins: list[str] = Field(default_factory=list)
    log_level: str = "INFO"
    jm_hosted_enabled: bool = False
    entity_features_enabled: bool = False
    entity_cache_enabled: bool = False
    entity_mutation_limit: int = Field(default=1000, ge=1)
    jm_expertise_calibrations: dict[str, dict[str, object]] = Field(default_factory=dict)
    jm_v3_agents: bool = False
    jm_v3_propagation: bool = False
    jm_v3_act_spaces: set[str] = Field(default_factory=set)
    jm_rate_limit_exempt_keys: Annotated[set[str], NoDecode] = Field(default_factory=set, repr=False)
    jm_v3_propagation_fields: dict[str, dict[str, set[str]]] = Field(default_factory=dict)
    jm_cohort_drop_pp: float = Field(default=10, gt=0, le=100)
    jm_cohort_stale_days: int = Field(default=7, ge=1, le=3650)
    jm_cohort_baseline_days: int = Field(default=30, ge=1, le=365)
    jm_extractor_tenant_daily_calls: int = Field(default=1000, ge=0)
    jm_extractor_registration_daily_calls: int = Field(default=100, ge=0)
    brain_engine_enabled: bool = False
    brain_max_concurrent: int = Field(default=3, ge=1, le=32)
    brain_max_concurrent_per_tenant: int = Field(default=1, ge=1, le=32)
    brain_scan_tiers: dict[str, Literal["free", "starter", "pro"]] = Field(default_factory=dict)
    dream_enabled: bool = True
    dream_poll_seconds: int = Field(default=15, ge=1, le=60)
    dream_lease_seconds: int = Field(default=45, ge=15, le=300)
    dream_shutdown_grace_seconds: int = Field(default=15, ge=1, le=60)
    dream_worker_slots: int = Field(default=2, ge=1, le=2)

    @field_validator("jm_rate_limit_exempt_keys", mode="before")
    @classmethod
    def _parse_rate_limit_exempt_keys(cls, value: object) -> object:
        if isinstance(value, str):
            return {item.strip() for item in value.split(",") if item.strip()}
        return value

    @cached_property
    def configuration_errors(self) -> dict[str, str]:
        errors = {}
        for name, value, minimum in (
            ("KEY_PEPPER", self.key_pepper, 16),
            ("ZDR_MASTER_KEY", self.zdr_master_key, 32),
            ("CURSOR_SIGNING_KEY", self.cursor_signing_key.strip(), 32),
        ):
            if not value.strip() or len(value.encode()) < minimum:
                errors[name] = f"requires at least {minimum} UTF-8 bytes"
        if (self.zdr_key_version in self.zdr_previous_keys or
                any(version < 1 or len(key.strip().encode()) < 32 for version, key in self.zdr_previous_keys.items())):
            errors["ZDR_PREVIOUS_KEYS"] = "requires distinct positive versions and valid historical keys"
        if not self.operator_token.strip() or not self.operator_token.isascii():
            errors["OPERATOR_TOKEN"] = "requires a nonblank ASCII bearer token"
        if self.jm_db_schema != "jm":
            errors["JM_DB_SCHEMA"] = "must be jm"
        urls = {}
        for name, value in (("DATABASE_URL", self.database_url),
                            ("JM_PURGE_JOURNAL_URL", self.jm_purge_journal_url)):
            try:
                urls[name] = async_url(normalize_database_url(value)[0])
            except (ArgumentError, ValueError, KeyError):
                errors[name] = "requires a PostgreSQL or SQLite URL"
        if "JM_PURGE_JOURNAL_URL" in urls:
            try:
                validate_journal_url(urls["JM_PURGE_JOURNAL_URL"], urls.get("DATABASE_URL"))
            except ValueError:
                errors["JM_PURGE_JOURNAL_URL"] = "requires a separate durable database"
        return errors

    def master_secret(self, version: int) -> bytes:
        if version == self.zdr_key_version:
            return self.zdr_master_key.encode()
        return self.zdr_previous_keys[version].encode()

    def validate_startup(self, *, railway_cutover: bool = False) -> None:
        errors = dict(self.configuration_errors)
        if railway_cutover and self.jm_env != "production":
            errors["JM_ENV"] = "must be production for Railway cutover"
        if errors:
            raise RuntimeError("Invalid JM configuration: " + ", ".join(
                f"{name} ({reason})" for name, reason in sorted(errors.items())))
