"""Настройки из переменных окружения (.env на сервере)."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://ways:ways@db:5432/ways"
    # Секрет для подписи сессий и шифрования ключей сервисов. Сменить его = потерять сохранённые ключи.
    secret_key: str = "change-me"
    media_dir: str = "/app/media"
    # Служебные файлы (состояние модуля обновления). Не раздаются наружу, в отличие от media.
    state_dir: str = "/app/state"
    # Адрес сайта снаружи, например https://ways.example.com. Нужен, чтобы Higgsfield мог скачать
    # загруженные вами картинки-референсы.
    public_base_url: str = "http://localhost:8000"
    # Владелец создаётся при первом запуске, если в базе ещё нет пользователей.
    owner_email: str = ""
    owner_password: str = ""
    higgsfield_api_url: str = "https://api.higgsfield.ai"
    higgsfield_docs_url: str = "https://docs.higgsfield.ai/docs"
    session_days: int = 30
    cookie_secure: bool = False
    worker_interval: float = 3.0
    frontend_dist: str = "/app/frontend/dist"


settings = Settings()
