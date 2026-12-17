"""HTTP-обработчики общего чата и операций с сообщениями групп."""

from datetime import datetime

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.opt_slc import auth
from auth_privileged.opt_slc import get_privileged_user
from db_config.storage_config import async_session
from utils import templates
from .models import MessageGroup, OneChat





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
async def all_chat(request):
    async with async_session() as session:
        rows = (
            await session.execute(
                select(OneChat).order_by(OneChat.created_at.asc(), OneChat.id.asc())
            )
        ).scalars().all()
        prv = await get_privileged_user(request, session)
        return templates.TemplateResponse(
            request,
            "/chat/chat.html",
            {"result": rows, "prv": prv},
        )


@auth()
async def chat_update(request):
    message_id = int(request.path_params["id"])
    group_id = int(request.path_params["id_group"])
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        if owner_id is None:
            raise HTTPException(401, "Требуется авторизация")
        row = (
            await session.execute(
                select(MessageGroup).where(
                    MessageGroup.id == message_id,
                    MessageGroup.id_group == group_id,
                    MessageGroup.owner == owner_id,
                )
            )
        ).scalars().first()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено или нет прав на изменение")

        if request.method == "GET":
            return templates.TemplateResponse(request, "/chat/update.html", {"i": row})

        form = await request.form()
        message = str(form.get("message", "")).strip()
        if not message or len(message) > 2000:
            raise HTTPException(400, "Сообщение должно содержать от 1 до 2000 символов")
        row.message = message
        row.modified_at = datetime.now()
        await session.commit()
        return RedirectResponse(f"/chat/group/{group_id}", status_code=303)


@auth()
async def chat_delete(request):
    message_id = int(request.path_params["id"])
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        if owner_id is None:
            raise HTTPException(401, "Требуется авторизация")
        row = (
            await session.execute(
                select(MessageGroup).where(
                    MessageGroup.id == message_id,
                    MessageGroup.owner == owner_id,
                )
            )
        ).scalars().first()
        if row is None:
            raise HTTPException(404, "Сообщение не найдено или нет прав на удаление")

        if request.method == "GET":
            return templates.TemplateResponse(request, "/chat/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
        return RedirectResponse("/chat/group/list", status_code=303)
