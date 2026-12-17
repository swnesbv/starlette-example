from datetime import datetime

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, RedirectResponse

from account.opt_slc import auth
from db_config.storage_config import async_session
from item.models import ScheduleService, Service
from options_select.opt_slc import owner_request
from utils import current_user_id, owned, templates, text_field

from .models import ReserveServicerFor


@auth()
async def create_reserve_service(request):
    id_ = request.path_params["id"]
    service_id = request.path_params["service"]
    async with async_session() as session:
        owner = await current_user_id(request, session)
        stmt = select(ScheduleService).where(ScheduleService.id == id_)
        if request.method == "POST":
            stmt = stmt.with_for_update()  # защита от двойной брони
        sch = (await session.execute(stmt)).scalars().first()
        if sch is None or sch.sch_s_service_id != service_id:
            raise HTTPException(404, "Расписание не найдено")
        if request.method != "POST":
            return templates.TemplateResponse(
                request, "make_an_appointment/create_reserve_time.html",
                {"i": await session.get(Service, service_id), "sch": sch, "there_is": sch.there_is},
            )
        if await session.scalar(
            select(ReserveServicerFor.id).where(ReserveServicerFor.rsf_sch_s_id == id_).limit(1)
        ):
            raise HTTPException(409, "Это время уже занято")
        form = await request.form()
        new = ReserveServicerFor(
            owner=owner,
            rsf_sch_s_id=id_,
            rsf_service_id=service_id,
            description=text_field(form, "description", required=False),
            reserve_time=sch.there_is,
            created_at=datetime.now(),
        )
        session.add(new)
        await session.commit()
    return RedirectResponse(f"/reserve/detail-service/{new.id}", status_code=303)


@auth()
async def reserve_list_service(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        rows = await owner_request(session, ReserveServicerFor, owner)
        if not rows:
            return PlainTextResponse("you don't have a reservation.!")
        return templates.TemplateResponse(
            request, "make_an_appointment/list_service.html", {"obj_list": rows}
        )


@auth()
async def reserve_detail_service(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveServicerFor, request.path_params["id"], owner)
        return templates.TemplateResponse(
            request, "make_an_appointment/details_service.html", {"i": row}
        )


@auth()
async def reserve_update_service(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveServicerFor, request.path_params["id"], owner)
        if request.method != "POST":
            return templates.TemplateResponse(
                request, "make_an_appointment/update_service.html", {"i": row}
            )
        form = await request.form()
        schedule = await session.get(ScheduleService, row.rsf_sch_s_id)
        if schedule is None or schedule.there_is is None:
            raise HTTPException(409, "Исходное время больше недоступно")
        # Время производно от ScheduleService и не редактируется пользователем.
        row.reserve_time = schedule.there_is
        row.description = text_field(form, "description", required=False)
        row.modified_at = datetime.now()
        await session.commit()
        return RedirectResponse(f"/reserve/detail-service/{row.id}", status_code=303)


@auth()
async def delete_rsf(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveServicerFor, request.path_params["id"], owner)
        if request.method != "POST":
            return templates.TemplateResponse(request, "make_an_appointment/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/reserve/list-service", status_code=303)
