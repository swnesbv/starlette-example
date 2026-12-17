from datetime import datetime

from sqlalchemy import delete
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from auth_privileged.opt_slc import get_privileged_user, privileged
from db_config.settings import settings
from db_config.storage_config import async_session
from options_select.csv_import import read_csv
from utils import clean_html, owned, parse_dt, templates

from .models import MyEnum, ScheduleService, Service


@privileged()
async def import_sch_csv(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        service = await owned(session, Service, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "scheduleservice/import_csv.html")

        # Читаем ЗАГРУЖЕННЫЙ файл, а не файл на сервере по имени от клиента.
        rows = await read_csv(request, "filename")
        try:
            objects = [
                ScheduleService(
                    name=r["name"][:30],
                    type_on=MyEnum[r["type_on"].strip()],
                    title=r["title"][:30],
                    description=clean_html(r["description"] or ""),
                    number_on=parse_dt(r["number_on"], settings.DATE).date(),
                    there_is=parse_dt(r["there_is"]),
                    created_at=datetime.now(),
                    owner=prv.id,
                    sch_s_service_id=service.id,
                    sch_s_item_id=service.service_belongs,
                )
                for r in rows
            ]
        except (KeyError, TypeError, AttributeError, ValueError):
            raise HTTPException(400, "Некорректный CSV или неизвестный тип события") from None
        if not objects:
            raise HTTPException(400, "Пустой CSV")

        # Удаление и вставка в одной транзакции. Связанные брони удалит CASCADE.
        await session.execute(delete(ScheduleService).where(
            ScheduleService.sch_s_service_id == service.id,
            ScheduleService.owner == prv.id,
        ))
        session.add_all(objects)
        await session.commit()
    return RedirectResponse("/item/scheduleservice/list-service", status_code=303)
