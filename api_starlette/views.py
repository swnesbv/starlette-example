from datetime import datetime

from sqlalchemy import select
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, RedirectResponse

from account.models import User
from db_config.storage_config import async_session
from item.img import img
from item.models import Item, ScheduleRent, ScheduleService
from utils import clean_html, owned, templates, text_field

from .schemas import DBItem, FormCreate, FormUpdate, ListItem

BASEWIDTH = 800


def _login():
    return RedirectResponse("/account/login", status_code=303)


def _upload(form):
    file = form.get("file")
    return file if isinstance(file, UploadFile) and file.filename else None


async def item_create(request):
    if not request.user.is_authenticated:
        return _login()
    if request.method != "POST":
        return templates.TemplateResponse(request, "item/create.html")
    async with async_session() as session, request.form() as form:
        data = FormCreate(
            title=text_field(form, "title", 30),
            description=clean_html(text_field(form, "description", 20000, required=False)),
            created_at=datetime.now(),
            owner=request.user.user_id,
        )
        new = Item(**data.model_dump())
        session.add(new)
        await session.flush()
        if file := _upload(form):
            user = await session.get(User, new.owner)
            new.file = await img.item_img_creat(file, user.email, new.id, BASEWIDTH)
        await session.commit()
    return RedirectResponse(f"/item/item/details/{new.id}", status_code=303)


async def item_update(request):
    if not request.user.is_authenticated:
        return _login()
    async with async_session() as session:
        row = await owned(session, Item, request.path_params["id"], request.user.user_id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "item/update.html", {"i": row})
        async with request.form() as form:
            data = FormUpdate(
                title=text_field(form, "title", 30),
                description=clean_html(text_field(form, "description", 20000, required=False)),
                modified_at=datetime.now(),
            )
            old_file = row.file
            if file := _upload(form):
                user = await session.get(User, row.owner)
                row.file = await img.item_img_creat(file, user.email, row.id, BASEWIDTH)
            elif form.get("del_bool"):
                row.file = None
            for key, value in data.model_dump().items():
                setattr(row, key, value)
            await session.commit()
    if old_file and old_file != row.file:
        img.remove_web_path(old_file)
    return RedirectResponse(f"/item/item/details/{row.id}", status_code=303)


async def all_list(request):
    return templates.TemplateResponse(request, "api/list.html")


async def item_list(request):
    async with async_session() as session:
        rows = (await session.execute(select(Item).order_by(Item.id))).scalars().all()
        data = ListItem(each_item=[DBItem.model_validate(r) for r in rows])
    return JSONResponse(data.model_dump(mode="json"))


async def item_details(request):
    async with async_session() as session:
        row = await session.get(Item, request.path_params["id"])
        if row is None:
            raise HTTPException(404, "Не найдено")
        data = DBItem.model_validate(row)
    return JSONResponse(data.model_dump(mode="json"))


async def _schedule(model, fields):
    async with async_session() as session:
        rows = (await session.execute(select(model).order_by(model.id.desc()))).scalars().all()
        data = [{f: getattr(r, f) for f in fields} for r in rows]
    for row in data:
        for key, value in row.items():
            if hasattr(value, "isoformat"):
                row[key] = value.isoformat()
    return JSONResponse(data)


async def schedule_rent_list(request):
    return await _schedule(ScheduleRent, ("id", "title", "start", "end"))


async def schedule_service_list(request):
    return await _schedule(ScheduleService, ("id", "title", "description", "number_on"))
