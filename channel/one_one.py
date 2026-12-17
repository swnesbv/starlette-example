"""HTTP-обработчики личных сообщений."""

from datetime import datetime

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.opt_slc import auth
from auth_privileged.opt_slc import get_privileged_user
from db_config.storage_config import async_session
from utils import templates
from .models import OneOneChat
from .opt_slc import one_one_select, one_one_group





def _account_user(request):
    user = request.scope.get("user")
    return user if getattr(user, "is_authenticated", False) else None


async def _owner_id(request, session):
    user = _account_user(request)
    if user is not None:
        return int(user.user_id)
    privileged_user = await get_privileged_user(request, session)
    return int(privileged_user.id) if privileged_user is not None else None


@auth()
async def one_one_details(request):
    ref_num = request.path_params["ref_num"]
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        relation = await one_one_select(session, ref_num, owner_id) if owner_id else None
        if relation is None:
            raise HTTPException(404, "Личный чат не найден или у вас нет доступа")
        messages = await one_one_group(session, ref_num, owner_id)
        prv = await get_privileged_user(request, session)
        return templates.TemplateResponse(
            request,
            "/one_one/details.html",
            {"prv": prv, "ref_num": ref_num, "user": relation, "obj_list": messages},
        )


@auth()
async def one_one_update(request):
    message_id = int(request.path_params["id"])
    ref_num = request.path_params["ref_num"]
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        relation = await one_one_select(session, ref_num, owner_id) if owner_id else None
        if relation is None:
            raise HTTPException(404, "Личный чат не найден или у вас нет доступа")
        row = (
            await session.execute(
                select(OneOneChat).where(
                    OneOneChat.id == message_id,
                    OneOneChat.one_one == relation.id,
                    OneOneChat.owner == owner_id,
                )
            )
        ).scalars().first()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено или нет прав на изменение")

        if request.method == "GET":
            return templates.TemplateResponse(request, "/one_one/update.html", {"i": row})
        form = await request.form()
        message = str(form.get("message", "")).strip()
        if not message or len(message) > 2000:
            raise HTTPException(400, "Сообщение должно содержать от 1 до 2000 символов")
        row.message = message
        row.modified_at = datetime.now()
        await session.commit()
        return RedirectResponse(f"/chat/user/{ref_num}", status_code=303)


@auth()
async def one_one_delete(request):
    message_id = int(request.path_params["id"])
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        if owner_id is None:
            raise HTTPException(401, "Требуется авторизация")
        row = (
            await session.execute(
                select(OneOneChat).where(
                    OneOneChat.id == message_id,
                    OneOneChat.owner == owner_id,
                )
            )
        ).scalars().first()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено или нет прав на удаление")
        if request.method == "GET":
            return templates.TemplateResponse(request, "/one_one/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
        return RedirectResponse("/", status_code=303)
