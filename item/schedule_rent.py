from json2html import json2html
from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from auth_privileged.opt_slc import get_owner_prv, get_privileged_user, privileged
from db_config.storage_config import async_session
from utils import int_value, owned, parse_dt, script_json, templates, text_field

from .create_update import child_create, child_update
from .models import Rent, ScheduleRent


def _fields(form) -> dict:
    start, end = parse_dt(form.get("start")), parse_dt(form.get("end"))
    if start >= end:
        raise HTTPException(400, "Начало должно быть раньше конца")
    return {
        "start": start,
        "end": end,
        "start_end": [start, end],
        "title": text_field(form, "title", 30),
        "description": text_field(form, "description", 2000, required=False),
    }


async def _build(session, form, owner_id):
    # В форме приходит "rent_id,item_id"; item берём из БД, а не от клиента.
    rent_id = int_value(str(form.get("sch_r_rent_id") or "").split(",")[0])
    rent = await owned(session, Rent, rent_id, owner_id)
    return ScheduleRent(**_fields(form), sch_r_rent_id=rent.id, sch_r_item_id=rent.rent_belongs)


@privileged()
async def create_sch_rent(request):
    return await child_create(request, {}, Rent, _build, "schedulerent", "rent")


@privileged()
async def update_sch_rent(request):
    return await child_update(
        request, {}, ScheduleRent, request.path_params["id"], _fields, "schedulerent"
    )


@privileged()
async def schedule_sch_delete(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, ScheduleRent, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "schedulerent/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/item/schedulerent/list", status_code=303)


@privileged()
async def list_sch_rent(request):
    async with async_session() as session:
        obj_list = await get_owner_prv(request, session, ScheduleRent)
        return templates.TemplateResponse(request, "schedulerent/list.html", {"obj_list": obj_list})


@privileged()
async def details_sch_rent(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, ScheduleRent, request.path_params["id"], prv.id)
        rows = (
            await session.execute(select(ScheduleRent).where(ScheduleRent.owner == prv.id))
        ).scalars().all()
        data = [
            {"id": x.id, "title": x.title, "start": str(x.start), "end": str(x.end)} for x in rows
        ]
        table = json2html.convert(
            json=script_json(data),
            table_attributes="style='width:100%' class='table table-bordered'",
        )
        return templates.TemplateResponse(
            request, "schedulerent/details.html", {"i": row, "sch_json": table}
        )
