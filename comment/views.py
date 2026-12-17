from datetime import datetime

from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.models import User
from account.opt_slc import auth
from db_config.storage_config import async_session
from item.models import Item, Rent, Service
from utils import current_user_id, owned, templates, text_field

from .models import Comment


async def _create(request, parent, field: str, kind: str):
    id_ = request.path_params["id"]
    async with async_session() as session:
        owner_id = await current_user_id(request, session)
        if await session.get(parent, id_) is None:
            raise HTTPException(404, "Объект не найден")
        if request.method != "POST":
            return templates.TemplateResponse(request, "comment/create.html")

        form = await request.form()
        user = await session.get(User, owner_id)
        session.add(Comment(
            opinion=text_field(form, "opinion"),
            owner=owner_id,
            user_on={"name": user.name, "email": user.email},
            created_at=datetime.now(),
            **{field: id_},
        ))
        await session.commit()
    return RedirectResponse(f"/item/{kind}/details/{id_}", status_code=303)


@auth()
async def cmt_item_create(request):
    return await _create(request, Item, "cmt_item_id", "item")


@auth()
async def cmt_rent_create(request):
    return await _create(request, Rent, "cmt_rent_id", "rent")


@auth()
async def cmt_service_create(request):
    return await _create(request, Service, "cmt_service_id", "service")


async def _update(request, field: str, kind: str):
    async with async_session() as session:
        owner_id = await current_user_id(request, session)
        # Проверка владельца действует и для GET, и для POST.
        row = await owned(session, Comment, request.path_params["id"], owner_id)
        parent_id = getattr(row, field)
        if parent_id is None:
            raise HTTPException(404, "Комментарий не найден")
        if request.method != "POST":
            return templates.TemplateResponse(request, "comment/update.html", {"i": row})

        form = await request.form()
        row.opinion = text_field(form, "opinion")
        row.modified_at = datetime.now()
        await session.commit()
    return RedirectResponse(f"/item/{kind}/details/{parent_id}", status_code=303)


@auth()
async def cmt_item_update(request):
    return await _update(request, "cmt_item_id", "item")


@auth()
async def cmt_rent_update(request):
    return await _update(request, "cmt_rent_id", "rent")


@auth()
async def cmt_service_update(request):
    return await _update(request, "cmt_service_id", "service")


@auth()
async def cmt_delete(request):
    async with async_session() as session:
        owner_id = await current_user_id(request, session)
        row = await owned(session, Comment, request.path_params["id"], owner_id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "comment/delete.html", {"detail": row})
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/", status_code=303)
