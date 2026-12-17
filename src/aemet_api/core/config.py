from datetime import date

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


# Alembic reads only these settings, so migrations run without AEMET_API_KEY
class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    log_level: str = "INFO"


class Settings(DatabaseSettings):
    aemet_api_key: SecretStr
    aemet_base_url: str = "https://opendata.aemet.es/opendata/api"

    stations: list[str] = ["89064", "89070"]  # Juan Carlos I, Gabriel de Castilla
    sync_start_date: date = date(2025, 1, 1)
    sync_interval_minutes: int = 60
    sync_retry_minutes: int = 10
