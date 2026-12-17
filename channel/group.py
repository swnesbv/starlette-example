"""HTTP-обработчики групповых чатов."""

from datetime import datetime

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.models import User
from account.opt_slc import auth
from auth_privileged.opt_slc import get_privileged_user
from db_config.storage_config import async_session
from utils import templates
from participant.models import PersonParticipant
from .models import GroupChat, MessageGroup
from .opt_slc import in_obj_participant, in_obj_accepted





def _account_user(request):
    user = request.scope.get("user")
    return user if getattr(user, "is_authenticated", False) else None


async def _owner_id(request, session):
    user = _account_user(request)
    if user is not None:
        return int(user.user_id)
    privileged_user = await get_privileged_user(request, session)
    return int(privileged_user.id) if privileged_user is not None else None


async def group_create(request):
    async with async_session() as session:
        if request.method == "GET":
            if await _owner_id(request, session) is None:
                return RedirectResponse("/account/login", status_code=303)
            return templates.TemplateResponse(request, "/group/create.html")

        owner_id = await _owner_id(request, session)
        if owner_id is None:
            raise HTTPException(401, "Требуется авторизация")
        form = await request.form()
        title = str(form.get("title", "")).strip()
        description = str(form.get("description", "")).strip()
        if not title or len(title) > 30:
            raise HTTPException(400, "Название группы должно содержать 1–30 символов")
        if not description:
            raise HTTPException(400, "Укажите описание группы")

        owner = await session.get(User, owner_id)
        if owner is None:
            raise HTTPException(401, "Пользователь не найден")

        # Одна транзакция: группа, создатель-участник и системное сообщение
        # либо сохраняются все вместе, либо не сохраняется ничего.
        group = GroupChat(
            title=title,
            description=description,
            owner=owner_id,
            created_at=datetime.now(),
        )
        session.add(group)
        await session.flush()
        session.add(
            PersonParticipant(
                permission=True,
                created_at=datetime.now(),
                owner=owner_id,
                community=group.id,
            )
        )
        session.add(
            MessageGroup(
                owner=owner_id,
                id_group=group.id,
                message=f"Создана группа «{title}».",
                created_at=datetime.now(),
            )
        )
        await session.flush()
        group_id = group.id
        await session.commit()
        return RedirectResponse(f"/chat/group/{group_id}", status_code=303)


async def group_update(request):
    group_id = int(request.path_params["id"])
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        if owner_id is None:
            return RedirectResponse("/account/login", status_code=303)
        group = (
            await session.execute(
                select(GroupChat).where(GroupChat.id == group_id, GroupChat.owner == owner_id)
            )
        ).scalars().first()
        if group is None:
            raise HTTPException(404, "Группа не найдена или вы не её владелец")

        if request.method == "GET":
            return templates.TemplateResponse(request, "/group/update.html", {"detail": group})

        form = await request.form()
        title = str(form.get("title", "")).strip()
        description = str(form.get("description", "")).strip()
        if not title or len(title) > 30 or not description:
            raise HTTPException(400, "Проверьте название (до 30 символов) и описание группы")
        group.title = title
        group.description = description
        group.modified_at = datetime.now()
        await session.commit()
        return RedirectResponse(f"/chat/group/{group.id}", status_code=303)


async def group_delete(request):
    group_id = int(request.path_params["id"])
    async with async_session() as session:
        owner_id = await _owner_id(request, session)
        if owner_id is None:
            return RedirectResponse("/account/login", status_code=303)
        group = (
            await session.execute(
                select(GroupChat).where(GroupChat.id == group_id, GroupChat.owner == owner_id)
            )
        ).scalars().first()
        if group is None:
            raise HTTPException(404, "Группа не найдена или вы не её владелец")

        if request.method == "GET":
            return templates.TemplateResponse(request, "/group/delete.html", {"i": group})
        await session.delete(group)
        await session.commit()
        return RedirectResponse("/chat/group/list", status_code=303)


@auth()
async def group_details(request):
    group_id = int(request.path_params["id"])
    async with async_session() as session:
        group = await session.get(GroupChat, group_id)
        if group is None:
            raise HTTPException(404, "Группа не найдена")

        user = _account_user(request)
        privileged_user = await get_privileged_user(request, session)
        owner_id = int(user.user_id) if user else (int(privileged_user.id) if privileged_user else None)
        prv = privileged_user
        context = {
            "i": group,
            "prv": prv,
            "id_group": group_id,
            "for_prv": None,
            "for_prv_accepted": None,
            "for_user": None,
            "for_user_accepted": None,
            "group_chat": [],
        }

        if owner_id is not None:
            pending = await in_obj_participant(session, owner_id, group_id)
            accepted = await in_obj_accepted(session, owner_id, group_id)
            is_owner = group.owner == owner_id
            if user is not None:
                context["for_user"] = pending
                context["for_user_accepted"] = accepted or (True if is_owner else None)
            else:
                context["for_prv"] = pending
                context["for_prv_accepted"] = accepted or (True if is_owner else None)
            if is_owner or accepted:
                context["group_chat"] = (
                    await session.execute(
                        select(MessageGroup)
                        .where(MessageGroup.id_group == group_id)
                        .order_by(MessageGroup.created_at.asc(), MessageGroup.id.asc())
                    )
                ).scalars().all()

        return templates.TemplateResponse(request, "/group/details.html", context)


async def group_list(request):
    async with async_session() as session:
        result = (
            await session.execute(select(GroupChat).order_by(GroupChat.created_at.desc()))
        ).scalars().all()
        return templates.TemplateResponse(request, "/group/list.html", {"result": result})
