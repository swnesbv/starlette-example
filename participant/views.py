from datetime import datetime

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.opt_slc import auth
from channel.models import GroupChat
from db_config.storage_config import async_session
from utils import current_user_id, owned, templates, text_field

from .models import PersonParticipant
from .opt_slc import all_false, all_true


async def _membership(session, user_id, group_id):
    stmt = select(PersonParticipant).where(
        PersonParticipant.owner == user_id, PersonParticipant.community == group_id
    )
    return (await session.execute(stmt)).scalars().first()


@auth()
async def participant_create(request):
    group_id = request.path_params["id"]
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        # Блокируем родительскую группу, чтобы два параллельных POST
        # не создали две одинаковые заявки одного пользователя.
        group = await session.scalar(
            select(GroupChat)
            .where(GroupChat.id == group_id)
            .with_for_update()
        )
        if group is None:
            raise HTTPException(404, "Группа не найдена")
        if await _membership(session, user_id, group_id):
            return RedirectResponse(f"/chat/group/{group_id}", status_code=303)
        if request.method != "POST":
            return templates.TemplateResponse(request, "participant/create.html")

        form = await request.form()
        session.add(PersonParticipant(
            owner=user_id,
            community=group_id,
            permission=False,
            explanatory_note=text_field(form, "explanatory_note", required=False),
            created_at=datetime.now(),
        ))
        await session.commit()
    return RedirectResponse(f"/chat/group/{group_id}", status_code=303)


@auth()
async def participant_list(request):
    group_id = request.path_params["id"]
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        # Заявки видит только владелец ЭТОЙ группы.
        await owned(session, GroupChat, group_id, user_id)
        context = {
            "in_true": await all_true(session, group_id),
            "in_false": await all_false(session, group_id),
        }
        return templates.TemplateResponse(request, "participant/list.html", context)


@auth()
async def participant_add(request):
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        row = await session.get(PersonParticipant, request.path_params["id"])
        if row is None:
            raise HTTPException(404, "Заявка не найдена")
        await owned(session, GroupChat, row.community, user_id)
        row.permission = True
        row.modified_at = datetime.now()
        await session.commit()
    return RedirectResponse("/chat/group/list", status_code=303)


@auth()
async def participant_delete(request):
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        row = await session.get(PersonParticipant, request.path_params["id"])
        if row is None:
            raise HTTPException(404, "Участник не найден")
        group = await session.get(GroupChat, row.community)
        if user_id != row.owner and (group is None or user_id != group.owner):
            raise HTTPException(403, "Нет прав")
        # Удаление выполняется только POST-формой; GET не меняет состояние.
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/chat/group/list", status_code=303)
