from sqlalchemy import select
from starlette.responses import RedirectResponse

from account.models import User
from auth_privileged.opt_slc import get_privileged_user, privileged, token_privileged
from db_config.storage_config import async_session
from options_select.opt_slc import rent_comment
from utils import owned, script_json, templates

from .create_update import child_img_create, child_img_update
from .img import im_rent, img
from .models import Item, Rent, ScheduleRent


@privileged()
async def rent_create(request):
    return await child_img_create(request, Item, Rent, "rent", im_rent)


@privileged()
async def rent_update(request):
    return await child_img_update(request, Rent, request.path_params["id"], "rent", im_rent)


@privileged()
async def rent_delete(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, Rent, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "rent/delete.html")
        user = await session.get(User, row.owner)
        item_id, rent_id = row.rent_belongs, row.id
        await session.delete(row)
        await session.commit()
    await img.del_rent(user.email, item_id, rent_id)
    return RedirectResponse("/item/rent/list", status_code=303)


async def rent_list(request):
    async with async_session() as session:
        obj_list = (
            await session.execute(select(Rent).order_by(Rent.created_at.desc()))
        ).scalars().all()
        return templates.TemplateResponse(request, "rent/list.html", {"obj_list": obj_list})


async def rent_list_prv(request):
    async with async_session() as session:
        rows = await token_privileged(request, session, Rent)
        # None — нет входа; пустой список — просто нет записей (без цикла редиректов).
        if rows is None:
            return RedirectResponse("/privileged/login", status_code=303)
        return templates.TemplateResponse(request, "rent/list_prv.html", {"obj_list": rows})


async def rent_details(request):
    id_ = request.path_params["id"]
    async with async_session() as session:
        row = await session.get(Rent, id_)
        if row is None:
            return RedirectResponse("/item/rent/list", status_code=303)
        obj_list = (
            await session.execute(
                select(ScheduleRent)
                .where(ScheduleRent.sch_r_rent_id == id_)
                .order_by(ScheduleRent.id.desc())
            )
        ).scalars().all()
        context = {
            "i": row,
            "cmt_list": await rent_comment(session, id_),
            "obj_list": obj_list,
            "sch_json": script_json(
                [{"start": x.start, "end": x.end, "title": x.title} for x in obj_list]
            ),
        }
        return templates.TemplateResponse(request, "rent/details.html", context)
