from sqlalchemy import select
from starlette.responses import RedirectResponse

from account.models import User
from auth_privileged.opt_slc import get_privileged_user, privileged
from db_config.storage_config import async_session
from make_an_appointment.models import ReserveServicerFor
from options_select.opt_slc import service_comment
from utils import owned, script_json, templates

from .create_update import child_img_create, child_img_update
from .img import im_service, img
from .models import Item, ScheduleService, Service


@privileged()
async def service_create(request):
    return await child_img_create(request, Item, Service, "service", im_service)


@privileged()
async def service_update(request):
    return await child_img_update(request, Service, request.path_params["id"], "service", im_service)


@privileged()
async def service_delete(request):
    async with async_session() as session:
        # У privileged-пользователя нет request.user.user_id.
        prv = await get_privileged_user(request, session)
        row = await owned(session, Service, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "service/delete.html", {"i": row})
        user = await session.get(User, row.owner)
        item_id, service_id = row.service_belongs, row.id
        await session.delete(row)
        await session.commit()
    await img.del_service(user.email, item_id, service_id)
    return RedirectResponse("/item/service/list", status_code=303)


async def service_list(request):
    async with async_session() as session:
        obj_list = (await session.execute(select(Service).order_by(Service.id))).scalars().all()
        return templates.TemplateResponse(request, "service/list.html", {"obj_list": obj_list})


async def service_details(request):
    id_ = request.path_params["id"]
    async with async_session() as session:
        row = await session.get(Service, id_)
        if row is None:
            return RedirectResponse("/item/service/list", status_code=303)
        reserved = select(ReserveServicerFor.rsf_sch_s_id).where(
            ReserveServicerFor.rsf_sch_s_id.is_not(None)
        )
        free = (
            await session.execute(
                select(ScheduleService).where(
                    ScheduleService.sch_s_service_id == id_,
                    ScheduleService.id.not_in(reserved),
                )
            )
        ).scalars().all()
        sch_json = script_json([
            {
                "id": x.id,
                "name": x.name,
                "type_on": x.type_on.name if x.type_on else None,
                "number_on": x.number_on,
                "there_is": x.there_is.strftime("%H:%M") if x.there_is else None,
                "description": x.description,
            }
            for x in free
        ])
        context = {"i": row, "cmt_list": await service_comment(session, id_), "sch_json": sch_json}
        return templates.TemplateResponse(request, "service/details.html", context)
