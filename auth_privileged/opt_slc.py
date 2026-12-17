import functools
import secrets

from sqlalchemy import select

from starlette.responses import RedirectResponse

from db_config.storage_config import async_session

from account.models import User
from item.models import DumpService, ScheduleService

from .models import Privileged
from .token import decode_privileged


def _login_redirect() -> RedirectResponse:
    # Starlette 1.10: код по умолчанию 307, браузер повторяет POST.
    return RedirectResponse("/privileged/login", status_code=303)


async def get_token_privileged(request):
    """prv_key из cookie или None. Невалидный JWT не роняет запрос."""
    token = request.cookies.get("privileged")
    if not token:
        return None
    payload = decode_privileged(token)
    if payload is None:
        return None
    return payload["prv_key"]


async def get_privileged(request, session):
    prv_key = await get_token_privileged(request)
    if not prv_key:
        return None
    stmt = await session.execute(
        select(Privileged).where(Privileged.prv_key == prv_key)
    )
    return stmt.scalars().first()


async def get_privileged_user(request, session):
    prv = await get_privileged(request, session)
    if prv is None or prv.prv_in is None:
        return None
    stmt = await session.execute(
        select(User).where(
            User.id == prv.prv_in,
            User.privileged.is_(True),
            User.is_active.is_(True),
            User.email_verified.is_(True),
        )
    )
    return stmt.scalars().first()


async def token_privileged(request, session, model):
    """Объекты model текущего привилегированного владельца, либо None."""
    user = await get_privileged_user(request, session)
    if user is None:
        return None
    stmt = await session.execute(select(model).where(model.owner == user.id))
    return stmt.scalars().all()


async def get_owner_prv(request, session, model):
    return await token_privileged(request, session, model)


def privileged():
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(request, *a, **ka):
            async with async_session() as session:
                user = await get_privileged_user(request, session)
            if user is not None:
                return await func(request, *a, **ka)
            return _login_redirect()

        return wrapper

    return decorator


async def id_and_owner_prv(request, session, model, id_):
    prv = await get_privileged_user(request, session)
    if prv is None:
        return None
    stmt = await session.execute(
        select(model).where(model.id == id_, model.owner == prv.id)
    )
    return stmt.scalars().first()


async def owner_prv(session, model, prv):
    if prv is None:
        return []
    stmt = await session.execute(select(model).where(model.owner == prv.id))
    return stmt.scalars().all()


async def _schedule_rows(session, prv, id_, columns=None, first=False):
    if prv is None:
        return None if first else []
    stmt = select(*(columns or (ScheduleService,))).where(
        ScheduleService.sch_s_service_id == id_,
        ScheduleService.owner == prv.id,
    )
    if not first:
        stmt = stmt.order_by(ScheduleService.id.desc())
    result = await session.execute(stmt)
    scalars = result.scalars()
    return scalars.first() if first else scalars.all()


async def sch_sv_service_owner_id(request, session, id_):
    prv = await get_privileged_user(request, session)
    rows = await _schedule_rows(session, prv, id_)
    return rows or []


async def sch_sv_id(request, session, id_):
    prv = await get_privileged_user(request, session)
    if prv is None:
        return []
    stmt = await session.execute(
        select(ScheduleService.id)
        .where(
            ScheduleService.sch_s_service_id == id_,
            ScheduleService.owner == prv.id,
        )
        .order_by(ScheduleService.id.desc())
    )
    return stmt.scalars().all()


async def sch_sv_user(request, session, id_):
    prv = await get_privileged_user(request, session)
    return await _schedule_rows(session, prv, id_, first=True)


async def dump_schedule_service(request, session, id_):
    prv = await get_privileged_user(request, session)
    if prv is None:
        return []
    stmt = await session.execute(
        select(DumpService)
        .where(
            DumpService.dump_s_service_id == id_,
            DumpService.owner == prv.id,
        )
        .order_by(DumpService.id.desc())
    )
    return stmt.scalars().all()


async def get_random_string() -> str:
    return secrets.token_urlsafe(32)
