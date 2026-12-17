
import shutil

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from account.img import UPLOAD_ROOT, _safe_id, _safe_segment
from sqlalchemy import func, and_
from sqlalchemy import select

from comment.models import Comment



async def all_total(session, model):
    stmt = await session.execute(select(func.count(model.id)))
    result = stmt.scalars().all()
    return result


async def for_in(session, model):
    stmt = await session.execute(select(model))
    result = stmt.scalars().all()
    return result

async def for_id(session, model, id):
    stmt = await session.execute(
        select(model)
        .where(model.id == id)
    )
    result = stmt.scalars().first()
    return result


async def in_all(session, model):
    stmt = await session.execute(select(model))
    result = stmt.scalars().all()
    return result


async def left_right_first(session, model, left, right):
    stmt = await session.execute(
        select(model)
        .where(left == right)
    )
    result = stmt.scalars().first()
    return result

async def left_right_all(session, model, left, right):
    stmt = await session.execute(
        select(model)
        .where(left == right)
    )
    result = stmt.scalars().all()
    return result


async def id_and_owner(session, model, owner, id):
    stmt = await session.execute(
        select(model).where(
            and_(
                model.id == id,
                model.owner == owner,
            )
        )
    )
    result = stmt.scalars().first()
    return result


async def owner_request(session, model, owner):
    stmt = await session.execute(
        select(model).where(model.owner == owner)
    )
    result = stmt.scalars().all()
    return result


# ..
async def item_comment(session, id):
    stmt = await session.execute(
        select(Comment)
        .where(Comment.cmt_item_id == id)
        .order_by(Comment.created_at.desc())
    )
    result = stmt.scalars()
    return result


async def rent_comment(session, id):
    stmt = await session.execute(
        select(Comment)
        .where(Comment.cmt_rent_id == id)
        .order_by(Comment.created_at.desc())
    )
    result = stmt.scalars()
    return result


async def service_comment(session, id):
    stmt = await session.execute(
        select(Comment)
        .where(Comment.cmt_service_id == id)
        .order_by(Comment.created_at.desc())
    )
    result = stmt.scalars()
    return result


async def id_fle_delete(request, mdl, id_fle):
    """Безопасное удаление каталога загрузок внутри UPLOAD_ROOT."""
    user = getattr(request, "user", None)
    email = getattr(user, "email", None) if user is not None else None
    if not email:
        privileged = request.scope.get("prv")
        email = getattr(privileged, "email", None)
    if not email:
        raise HTTPException(401, "Требуется авторизация")

    model = _safe_segment(mdl, "mdl")
    safe_email = _safe_segment(email, "email")
    safe_id = _safe_id(id_fle)
    directory = (UPLOAD_ROOT / model / safe_email / safe_id).resolve()
    if not directory.is_relative_to(UPLOAD_ROOT) or directory == UPLOAD_ROOT:
        raise HTTPException(400, "Некорректный путь")
    if directory.is_dir():
        await run_in_threadpool(shutil.rmtree, directory, True)
