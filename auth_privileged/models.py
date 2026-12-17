from __future__ import annotations

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from db_config.storage_config import Base, intpk


class Privileged(Base):
    __tablename__ = "privileged"

    id: Mapped[intpk]
    prv_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    # Mapped[int] при nullable=True противоречит SQLAlchemy 2.0.
    # FK с CASCADE: удаление users не оставляет висячую сессию.
    # На уже созданной таблице create_all колонку сам не перепишет.
    prv_in: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    def __str__(self) -> str:
        return str(self.prv_key)
