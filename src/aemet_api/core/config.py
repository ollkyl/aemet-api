from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    aemet_api_key: SecretStr
    aemet_base_url: str = "https://opendata.aemet.es/opendata/api"
    database_url: str

    stations: list[str] = ["89064", "89070"]  # Juan Carlos I, Gabriel de Castilla
    sync_history_years: int = 3
    sync_interval_minutes: int = 60
    sync_retry_minutes: int = 10

    log_level: str = "INFO"
