"""Безопасное создание отсутствующих таблиц для новой установки.

Для существующей БД используйте миграции: create_all не меняет структуру
уже созданных таблиц и не заменяет Alembic.
"""
import asyncio

# Импорт моделей регистрирует их таблицы в Base.metadata.
import account.models  # noqa: F401
import auth_privileged.models  # noqa: F401
import channel.models  # noqa: F401
import collocutor.models  # noqa: F401
import comment.models  # noqa: F401
import item.models  # noqa: F401
import make_an_appointment.models  # noqa: F401
import participant.models  # noqa: F401

from db_config.storage_config import Base, engine


async def main() -> None:
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
