import ast

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from account.models import User
from auth_privileged.opt_slc import get_privileged_user, privileged
from db_config.storage_config import async_session
from options_select.csv_export import export_csv
from options_select.csv_import import import_csv
from options_select.opt_slc import item_comment
from utils import owned, templates

from .create_update import child_img_update, parent_create
from .img import im_item, img
from .models import Item, Rent, Service


async def item_categories(request):
    if request.method == "POST":
        async with request.form() as form:
            params = [
                name for flag, name in zip(form.getlist("on_off"), form.getlist("categories"))
                if flag == "1"
            ]
        return RedirectResponse(f"/item/item/categories/{params}", status_code=303)

    raw = request.path_params["cts"]
    try:
        if len(raw) > 500:
            raise ValueError
        wanted = ast.literal_eval(raw)
        if not isinstance(wanted, list) or not all(isinstance(x, str) for x in wanted):
            raise ValueError
    except (ValueError, SyntaxError, TypeError, RecursionError, MemoryError):
        raise HTTPException(400, "Некорректный список категорий") from None

    async with async_session() as session:
        obj_list = (
            await session.execute(select(Item).where(Item.categories.contains(wanted)))
        ).scalars().all()
        rows = (await session.execute(select(Item.categories))).scalars().all()
        obj_unique = list(dict.fromkeys(c for row in rows if row for c in row))
        return templates.TemplateResponse(
            request, "item/categories.html", {"obj_list": obj_list, "obj_unique": obj_unique}
        )


@privileged()
async def export_item_csv(request):
    async with async_session() as session:
        return await export_csv(request, session)


@privileged()
async def import_item_csv(request):
    if request.method != "POST":
        return templates.TemplateResponse(request, "item/item_import_csv.html")
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        await import_csv(request, session, Item, prv)
        await session.commit()
    return RedirectResponse("/item/list", status_code=303)


@privileged()
async def item_create(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        # Ограничение «один Item на владельца» проверяется и для POST.
        if await session.scalar(select(Item.id).where(Item.owner == prv.id).limit(1)):
            raise HTTPException(400, "owner already registered..!")
    return await parent_create(request, Item, "item", im_item)


@privileged()
async def item_update(request):
    return await child_img_update(request, Item, request.path_params["id"], "item", im_item)


@privileged()
async def item_delete(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, Item, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "item/delete.html", {"i": row})
        user = await session.get(User, row.owner)
        item_id = row.id
        await session.delete(row)
        await session.commit()
    # Файлы удаляем только после успешного commit.
    await img.del_tm(user.email, item_id)
    return RedirectResponse("/item/list", status_code=303)


async def item_list(request):
    async with async_session() as session:
        obj_list = (
            await session.execute(select(Item).order_by(Item.created_at.desc()))
        ).scalars().all()
        return templates.TemplateResponse(request, "item/list.html", {"obj_list": obj_list})


async def item_details(request):
    id_ = request.path_params["id"]
    async with async_session() as session:
        row = await session.get(Item, id_)
        if row is None:
            return RedirectResponse("/item/list", status_code=303)
        context = {
            "i": row,
            "prv": await get_privileged_user(request, session),
            "cmt_list": await item_comment(session, id_),
            "all_rent": (
                await session.execute(select(Rent).where(Rent.rent_belongs == id_))
            ).scalars().all(),
            "all_service": (
                await session.execute(select(Service).where(Service.service_belongs == id_))
            ).scalars().all(),
        }
        return templates.TemplateResponse(request, "item/details.html", context)


async def search(request):
    query = request.query_params.get("query", "").strip()[:100]
    async with async_session() as session:
        found = []
        if query:
            stmt = select(Item).where(Item.title.icontains(query, autoescape=True)).limit(100)
            found = (await session.execute(stmt)).scalars().all()
        return templates.TemplateResponse(request, "item/search.html", {"search_title": found})
