"""Запросы и проверки доступа к групповым и личным чатам."""

from sqlalchemy import and_, or_, select

from participant.models import PersonParticipant
from collocutor.models import PersonCollocutor
from channel.models import GroupChat
from .models import OneOneChat


async def prv_true(self, websocket, session):
    prv = websocket.scope.get("prv")
    if not getattr(prv, "is_authenticated", False):
        return None
    return await _participant(session, prv.user_id, self.group_name)


async def user_true(self, websocket, session):
    user = websocket.scope.get("user")
    if not getattr(user, "is_authenticated", False):
        return None
    return await _participant(session, user.user_id, self.group_name)


async def _participant(session, user_id: int, group_id: int):
    result = await session.execute(
        select(PersonParticipant).where(
            PersonParticipant.owner == user_id,
            PersonParticipant.community == int(group_id),
            PersonParticipant.permission.is_(True),
        )
    )
    return result.scalars().first()


async def prv_admin_true(self, websocket, session):
    prv = websocket.scope.get("prv")
    if not getattr(prv, "is_authenticated", False):
        return None
    return await _group_owner(session, prv.user_id, self.group_name)


async def user_admin_true(self, websocket, session):
    user = websocket.scope.get("user")
    if not getattr(user, "is_authenticated", False):
        return None
    return await _group_owner(session, user.user_id, self.group_name)


async def _group_owner(session, user_id: int, group_id: int):
    result = await session.execute(
        select(GroupChat).where(GroupChat.id == int(group_id), GroupChat.owner == user_id)
    )
    return result.scalars().first()


async def in_obj_participant(session, obj, id_):
    result = await session.execute(
        select(PersonParticipant).where(
            PersonParticipant.owner == obj,
            PersonParticipant.permission.is_(False),
            PersonParticipant.community == id_,
        )
    )
    return result.scalars().first()


async def in_obj_accepted(session, obj, id_):
    result = await session.execute(
        select(PersonParticipant).where(
            PersonParticipant.owner == obj,
            PersonParticipant.permission.is_(True),
            PersonParticipant.community == id_,
        )
    )
    return result.scalars().first()


async def prv_owner(self, websocket, session):
    prv = websocket.scope.get("prv")
    if not getattr(prv, "is_authenticated", False):
        return None
    return await _collocutor_for_user(session, self.group_name, prv.user_id)


async def user_owner(self, websocket, session):
    user = websocket.scope.get("user")
    if not getattr(user, "is_authenticated", False):
        return None
    return await _collocutor_for_user(session, self.group_name, user.user_id)


async def prv_community(self, websocket, session):
    prv = websocket.scope.get("prv")
    if not getattr(prv, "is_authenticated", False):
        return None
    return await _collocutor_for_user(session, self.group_name, prv.user_id)


async def user_community(self, websocket, session):
    user = websocket.scope.get("user")
    if not getattr(user, "is_authenticated", False):
        return None
    return await _collocutor_for_user(session, self.group_name, user.user_id)


async def _collocutor_for_user(session, ref_num: str, user_id: int):
    result = await session.execute(
        select(PersonCollocutor).where(
            PersonCollocutor.ref_num == ref_num,
            or_(PersonCollocutor.owner == user_id, PersonCollocutor.community == user_id),
        )
    )
    return result.scalars().first()


async def group_ref_num(self, session):
    """Возвращает связь личного чата; проверка участника выполняется отдельно."""
    result = await session.execute(
        select(PersonCollocutor).where(PersonCollocutor.ref_num == self.group_name)
    )
    return result.scalars().first()


async def one_one_group(session, ref_num, user_id=None):
    stmt = (
        select(OneOneChat)
        .join(PersonCollocutor, OneOneChat.one_one == PersonCollocutor.id)
        .where(PersonCollocutor.ref_num == ref_num)
        .order_by(OneOneChat.created_at.asc(), OneOneChat.id.asc())
    )
    if user_id is not None:
        stmt = stmt.where(
            or_(PersonCollocutor.owner == user_id, PersonCollocutor.community == user_id)
        )
    result = await session.execute(stmt)
    return result.scalars().all()


async def one_one_select(session, ref_num, obj):
    result = await session.execute(
        select(PersonCollocutor).where(
            PersonCollocutor.ref_num == ref_num,
            or_(PersonCollocutor.owner == obj, PersonCollocutor.community == obj),
        )
    )
    return result.scalars().first()
