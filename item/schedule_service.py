from sqlalchemy import func, select
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from auth_privileged.opt_slc import get_privileged_user, privileged, sch_sv_service_owner_id
from db_config.settings import settings
from db_config.storage_config import async_session
from utils import int_value, owned, parse_dt, templates, text_field

from .create_update import child_create, child_update
from .models import MyEnum, ScheduleService, Service


def _fields(form) -> dict:
    type_on = form.get("type_on")
    if type_on not in MyEnum.__members__:
        raise HTTPException(400, "Некорректный тип")
    return {
        "number_on": parse_dt(form.get("number_on"), settings.DATE).date(),
        "there_is": parse_dt(form.get("there_is")),
        "title": text_field(form, "title", 30),
        "name": text_field(form, "name", 30, required=False),
        "description": text_field(form, "description", 2000, required=False),
        "type_on": MyEnum[type_on],
    }


async def _build(session, form, owner_id):
    service_id = int_value(str(form.get("sch_s_service_id") or "").split(",")[0])
    service = await owned(session, Service, service_id, owner_id)
    return ScheduleService(
        **_fields(form), sch_s_service_id=service.id, sch_s_item_id=service.service_belongs
    )


@privileged()
async def list_sch_service(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        obj_list = (
            await session.execute(
                select(Service)
                .where(Service.id.in_(
                    select(ScheduleService.sch_s_service_id).where(ScheduleService.owner == prv.id)
                ))
                .order_by(Service.id.desc())
            )
        ).scalars().all()
        context = {
            "obj_list": obj_list,
            # шаблон применяет |max, поэтому список
            "obj_count": [
                await session.scalar(
                    select(
                        func.count(func.distinct(ScheduleService.sch_s_service_id))
                    ).where(ScheduleService.owner == prv.id)
                )
            ],
        }
        return templates.TemplateResponse(request, "scheduleservice/list_service.html", context)


@privileged()
async def list_sch_service_id(request):
    async with async_session() as session:
        rows = await sch_sv_service_owner_id(request, session, request.path_params["id"])
        return templates.TemplateResponse(
            request, "scheduleservice/list_service_id.html", {"obj_list": rows}
        )


@privileged()
async def details(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, ScheduleService, request.path_params["id"], prv.id)
        return templates.TemplateResponse(request, "scheduleservice/details.html", {"i": row})


# Маршрут /details/{service}/{id}: отдельного шаблона details_service.html нет.
details_sch_service = details


@privileged()
async def create_sch_service(request):
    return await child_create(
        request, {"objects": list(MyEnum)}, Service, _build, "scheduleservice", "service"
    )


@privileged()
async def update_sch_service(request):
    return await child_update(
        request, {"objects": list(MyEnum)}, ScheduleService,
        request.path_params["id"], _fields, "scheduleservice",
    )


@privileged()
async def schedule_sch_delete(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        row = await owned(session, ScheduleService, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "scheduleservice/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/item/scheduleservice/list-service", status_code=303)
