import csv
import io
from datetime import datetime

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, PlainTextResponse, RedirectResponse

from auth_privileged.opt_slc import (
    dump_schedule_service, get_privileged_user, privileged, sch_sv_service_owner_id,
)
from config.settings import BASE_DIR
from db_config.storage_config import async_session
from options_select.csv_export import safe_cell
from utils import owned, templates

from .models import DumpService

# Не в static/: иначе дамп скачает любой, угадавший время в имени.
EXPORT_DIR = BASE_DIR / "exports"
STAMP = "%Y-%m-%d-%H-%M-%S"
COLUMNS = ("id", "name", "title", "description", "type_on", "number_on",
           "there_is", "created_at", "owner", "sch_s_service_id")


def _path(dump: DumpService):
    return EXPORT_DIR / f"{dump.id}.csv"


@privileged()
async def export_csv(request):
    id_ = request.path_params["id"]
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        records = await sch_sv_service_owner_id(request, session, id_)
        if not records:
            raise HTTPException(404, "Нет данных или нет прав")
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(COLUMNS)
        for row in records:
            values = [getattr(row, c) for c in COLUMNS]
            values[4] = row.type_on.name if row.type_on else ""
            writer.writerow([safe_cell(v) for v in values])
        dump = DumpService(title=datetime.now(), owner=prv.id, dump_s_service_id=id_)
        session.add(dump)
        await session.flush()
        EXPORT_DIR.mkdir(exist_ok=True)
        await run_in_threadpool(_path(dump).write_text, out.getvalue(), "utf-8")
        await session.commit()
        dump_id = dump.id
    return RedirectResponse(f"/item/dump-file/{dump_id}", status_code=303)


@privileged()
async def download_csv(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        dump = await owned(session, DumpService, request.path_params["id"], prv.id)
    path = _path(dump)
    if not path.is_file():
        raise HTTPException(404, "Файл не найден")
    return FileResponse(path, media_type="text/csv", filename=f"{dump.title.strftime(STAMP)}.csv")


@privileged()
async def dump_csv(request):
    async with async_session() as session:
        rows = await dump_schedule_service(request, session, request.path_params["id"])
        if not rows:
            return PlainTextResponse("no information available..!")
        return templates.TemplateResponse(
            request, "scheduleservice/dump_csv.html", {"obj_list": rows}
        )


@privileged()
async def delete_user_csv(request):
    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        dump = await owned(session, DumpService, request.path_params["id"], prv.id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "scheduleservice/delete_user_csv.html")
        path = _path(dump)
        await session.delete(dump)
        await session.commit()
    path.unlink(missing_ok=True)
    return RedirectResponse("/item/scheduleservice/list-service", status_code=303)
