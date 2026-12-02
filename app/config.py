from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Diary"
    secret_key: str = "change-me"
    database_url: str = "mysql+pymysql://diary:diary@127.0.0.1:3306/diary?charset=utf8mb4"
    data_dir: str = "/app/data"
    access_token_expire_hours: int = 24 * 14
    allow_register: bool = False
    max_revisions_per_entry: int = 50
    trash_retain_days: int = 90


@lru_cache
def get_settings() -> Settings:
    return Settings()
