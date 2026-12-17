"""Настройки приложения.

Секреты и параметры БД задаются через окружение или файл .env.
Почтовые параметры необязательны: отсутствие SMTP не должно мешать запуску
сайта, поскольку отправка уведомлений обрабатывает ошибки отдельно.
"""
from urllib.parse import quote_plus

from decouple import config
from pydantic import BaseModel, field_validator


class Settings(BaseModel):
    PROJECT_TITLE: str = "Starlette ALL auth"
    PROJECT_VERSION: str = "1.0.0"

    POSTGRES_USER: str = config("POSTGRES_USER")
    POSTGRES_PASSWORD: str = config("POSTGRES_PASSWORD")
    POSTGRES_SERVER: str = config("POSTGRES_SERVER", default="127.0.0.1")
    POSTGRES_PORT: int = config("POSTGRES_PORT", default=5432, cast=int)
    POSTGRES_DB: str = config("POSTGRES_DB")

    DATABASE_URL: str = (
        f"postgresql+asyncpg://{quote_plus(POSTGRES_USER)}:"
        f"{quote_plus(POSTGRES_PASSWORD)}@{POSTGRES_SERVER}:"
        f"{POSTGRES_PORT}/{quote_plus(POSTGRES_DB)}"
    )

    FROM: str = config("FROM", default="")
    MAIL_PASSWORD: str = config("MAIL_PASSWORD", default="")
    TO_MAIL: str = config("TO_MAIL", default="")

    SECRET_KEY: str = config("SECRET")
    DEBUG: bool = config("DEBUG", default=False, cast=bool)
    ALLOWED_HOSTS: str = config(
        "ALLOWED_HOSTS", default="localhost,127.0.0.1"
    )

    JWT_ALGORITHM: str = config("JWT_ALGORITHM", default="HS256")
    BASE_URL: str = config("BASE_URL", default="http://127.0.0.1:8000")
    ACCESS_TOKEN_DAYS: int = config("ACCESS_TOKEN_DAYS", default=7, cast=int)
    EMAIL_TOKEN_EXPIRY_MINUTES: int = config(
        "EMAIL_TOKEN_EXPIRY_MINUTES", default=120, cast=int
    )

    TIME_FORMAT: str = "%H:%M:%S"
    DATETIME_FORMAT: str = "%Y-%m-%d %H:%M:%S"
    DATE_TIME: str = "%Y-%m-%d:%H:%M"
    DATE_T: str = "%Y-%m-%dT%H:%M"
    DATE: str = "%Y-%m-%d"
    DATE_POINT: str = "%d.%m.%Y"
    DATE_L: str = "%Y-%m-%dT%H-%M"

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, value: str) -> str:
        if len(value.encode("utf-8")) < 32:
            raise ValueError("SECRET должен содержать не менее 32 байт")
        return value

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        if value not in {"HS256", "HS384", "HS512"}:
            raise ValueError("JWT_ALGORITHM должен быть HS256, HS384 или HS512")
        return value

    @field_validator("ACCESS_TOKEN_DAYS", "EMAIL_TOKEN_EXPIRY_MINUTES")
    @classmethod
    def validate_positive_expiry(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Срок действия токена должен быть положительным")
        return value


settings = Settings()
