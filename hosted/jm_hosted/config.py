"""Environment-backed development configuration."""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")
    jm_env: str = "development"
    jm_version: str = "0.1.0"
    database_url: str = ""
    port: int = 8000
    cors_origins: list[str] = Field(default_factory=list)
    log_level: str = "INFO"
