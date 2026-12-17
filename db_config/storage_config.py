"""Единая конфигурация SQLAlchemy 2.1 и асинхронного PostgreSQL."""
from __future__ import annotations

from datetime import datetime
from typing_extensions import Annotated

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.ext.asyncio import AsyncAttrs, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, mapped_column

from db_config.settings import settings


engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    echo=settings.DEBUG,
)

async_session = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    autoflush=True,
)


class Base(AsyncAttrs, DeclarativeBase):
    """Базовый класс всех ORM-моделей."""


intpk = Annotated[int, mapped_column(primary_key=True, index=True)]
chapter = Annotated[str, mapped_column(String(30), unique=True, index=True)]
affair = Annotated[str | None, mapped_column(Text, nullable=True)]
pictures = Annotated[str | None, mapped_column(String, nullable=True)]
points = Annotated[
    datetime | None,
    mapped_column(DateTime(timezone=False), nullable=True),
]
user_fk = Annotated[
    int,
    mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
]
