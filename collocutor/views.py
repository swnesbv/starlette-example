from datetime import datetime

from sqlalchemy import and_, or_, select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.models import User
from account.opt_slc import auth
from auth_privileged.opt_slc import get_privileged_user, get_random_string
from channel.models import OneOneChat
from db_config.storage_config import async_session
from utils import current_user_id, int_value, templates, text_field

from .models import PersonCollocutor
from .opt_slc import owner_false, owner_true, stop_double, to_user_false, to_user_true


@auth()
async def collocutor_create(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        if request.method != "POST":
            return templates.TemplateResponse(
                request, "collocutor/create.html",
                {"obj_list": await stop_double(session, owner)},
            )
        form = await request.form()
        community = int_value(form.get("community"))
        if community == owner:
            raise HTTPException(400, "Некорректный собеседник")
        # Единый порядок блокировки двух пользователей снижает риск deadlock
        # при одновременных встречных приглашениях.
        locked_users = (
            await session.execute(
                select(User.id)
                .where(User.id.in_(sorted((owner, community))))
                .order_by(User.id)
                .with_for_update()
            )
        ).scalars().all()
        if len(locked_users) != 2:
            raise HTTPException(400, "Некорректный собеседник")
        pair = or_(
            and_(PersonCollocutor.owner == owner, PersonCollocutor.community == community),
            and_(PersonCollocutor.owner == community, PersonCollocutor.community == owner),
        )
        if await session.scalar(select(PersonCollocutor.id).where(pair)):
            raise HTTPException(409, "Приглашение уже существует")
        session.add(PersonCollocutor(
            owner=owner,
            community=community,
            explanatory_note=text_field(form, "explanatory_note", required=False),
            permission=False,
            created_at=datetime.now(),
        ))
        await session.commit()
    return RedirectResponse("/collocutor/owner-list", status_code=303)


@auth()
async def collocutor_add(request):
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        row = await session.scalar(
            select(PersonCollocutor)
            .where(PersonCollocutor.id == request.path_params["id"])
            .with_for_update()
        )
        if row is None or row.community != user_id:
            raise HTTPException(404, "Приглашение не найдено")
        if not row.permission:
            row.permission = True
            row.ref_num = await get_random_string()
            session.add(OneOneChat(
                owner=user_id, one_one=row.id, message="message", created_at=datetime.now()
            ))
            await session.commit()
        return RedirectResponse(f"/chat/user/{row.ref_num}", status_code=303)


@auth()
async def collocutor_delete(request):
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        row = await session.get(PersonCollocutor, request.path_params["id"])
        if row is None or user_id not in (row.owner, row.community):
            raise HTTPException(404, "Запись не найдена")
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/collocutor/owner-list", status_code=303)


async def _list(request, true_query, false_query):
    async with async_session() as session:
        user_id = await current_user_id(request, session)
        context = {
            "prv": await get_privileged_user(request, session),
            "i_true": await true_query(session, user_id),
            "i_false": await false_query(session, user_id),
        }
        return templates.TemplateResponse(request, "collocutor/list.html", context)


@auth()
async def call_owner(request):
    return await _list(request, owner_true, owner_false)


@auth()
async def call_to_user(request):
    return await _list(request, to_user_true, to_user_false)
