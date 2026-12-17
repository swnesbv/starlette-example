from __future__ import annotations

from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db_config.storage_config import (
    Base,
    intpk,
    chapter,
    affair,
    pictures,
    points,
    user_fk,
)


class GroupChat(Base):
    __tablename__ = "groups_ch"

    id: Mapped[intpk]
    title: Mapped[chapter]
    description: Mapped[affair]
    file: Mapped[pictures]
    created_at: Mapped[points]
    modified_at: Mapped[points]
    owner: Mapped[user_fk]

    # В таблице groups_ch находится FK owner -> users.id, поэтому связь M:1.
    group_admin: Mapped["User"] = relationship(back_populates="user_group")
    group_chat: Mapped[list["MessageGroup"]] = relationship(
        back_populates="chat_group", cascade="all, delete-orphan",
        passive_deletes=True,
    )
    group_request: Mapped[list["PersonParticipant"]] = relationship(
        back_populates="request_group", cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __str__(self) -> str:
        return str(self.id)


class MessageGroup(Base):
    __tablename__ = "message_ch"

    id: Mapped[intpk]
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    file: Mapped[pictures]
    created_at: Mapped[points]
    modified_at: Mapped[points]
    owner: Mapped[user_fk]
    id_group: Mapped[int] = mapped_column(
        ForeignKey("groups_ch.id", ondelete="CASCADE"), nullable=False, index=True
    )

    chat_user: Mapped["User"] = relationship(back_populates="user_chat")
    chat_group: Mapped["GroupChat"] = relationship(back_populates="group_chat")

    def __str__(self) -> str:
        return str(self.id)


class OneChat(Base):
    __tablename__ = "one_ch"

    id: Mapped[intpk]
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    file: Mapped[pictures]
    created_at: Mapped[points]
    modified_at: Mapped[points]
    owner: Mapped[user_fk]

    chat_one: Mapped["User"] = relationship(back_populates="one_chat")

    def __str__(self) -> str:
        return str(self.id)


class OneOneChat(Base):
    __tablename__ = "one_one_ch"

    id: Mapped[intpk]
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    file: Mapped[pictures]
    created_at: Mapped[points]
    modified_at: Mapped[points]
    owner: Mapped[user_fk]
    one_one: Mapped[int] = mapped_column(
        ForeignKey("collocutor.id", ondelete="CASCADE"), nullable=False, index=True
    )

    one_one_user: Mapped["User"] = relationship(back_populates="user_one_one")
    one_collocutor: Mapped["PersonCollocutor"] = relationship(
        back_populates="collocutor_one"
    )

    def __str__(self) -> str:
        return str(self.id)
