import json
from datetime import date, datetime, timedelta

from sqlalchemy import select
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, RedirectResponse

from account.opt_slc import auth
from db_config.settings import settings
from db_config.storage_config import async_session
from item.models import Rent, ScheduleRent
from options_select.opt_slc import owner_request
from utils import current_user_id, int_value, owned, parse_dt, templates, text_field

from .models import ReserveRentFor
from .opt_slc import find_items, find_rents


def _period(start, end) -> tuple[date, date]:
    first = parse_dt(start, settings.DATE).date()
    last = parse_dt(end, settings.DATE).date()
    if not date.today() <= first < last or (last - first).days > 366:
        raise HTTPException(400, "please enter proper dates")
    return first, last


def period_reserve(start: date, end: date) -> str:
    days = (end - start).days + 1
    return ", ".join((start + timedelta(days=x)).strftime(settings.DATE) for x in range(days))


def _cookie_period(request) -> tuple[date, date]:
    """Cookie подменяется клиентом, поэтому проверяется заново."""
    try:
        data = json.loads(request.cookies["reserve"])
        return _period(data["start"], data["end"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "not reserve token ..!") from None


def _with_period(row: ReserveRentFor) -> ReserveRentFor:
    """Атрибуты, которые ждут шаблоны (в модели хранится occupied)."""
    if row.occupied:
        row.time_start, row.time_end = row.occupied[0], row.occupied[-1]
        row.reserve_period = period_reserve(row.time_start, row.time_end)
    return row


async def reserve_add(request):
    if request.method != "POST":
        return templates.TemplateResponse(request, "make_an_appointment/index.html")
    async with request.form() as form:
        start, end = _period(form.get("time_start"), form.get("time_end"))
    response = RedirectResponse("/reserve/choice-item", status_code=303)
    response.set_cookie(
        "reserve",
        json.dumps({"start": start.isoformat(), "end": end.isoformat()}),
        max_age=3600, httponly=True, samesite="lax", secure=not settings.DEBUG,
    )
    return response


async def reserve_choice_item(request):
    start, end = _cookie_period(request)
    async with async_session() as session:
        obj_list, not_list = await find_items(session, start, end)
        return templates.TemplateResponse(request, "make_an_appointment/choice_item.html", {
            "time_start": start, "time_end": end,
            "reserve_period": period_reserve(start, end),
            "obj_list": obj_list, "not_list": not_list,
        })


async def reserve_choice_rent(request):
    start, end = _cookie_period(request)
    item_id = request.path_params["id"]
    async with async_session() as session:
        obj_list, not_list = await find_rents(session, start, end, item_id)
        if request.method != "POST":
            return templates.TemplateResponse(request, "make_an_appointment/choice_rent.html", {
                "time_start": start, "time_end": end,
                "reserve_period": period_reserve(start, end),
                "obj_list": obj_list, "not_list": not_list,
            })

        owner = await current_user_id(request, session)
        form = await request.form()
        rent_id = int_value(form.get("rrf_rent_id"))
        sch_id = int_value(form.get("rrf_sch_r_id"))
        # Блокировка строки Rent не даёт двум запросам занять одни даты.
        await session.execute(select(Rent.id).where(Rent.id == rent_id).with_for_update())
        free_before, free_never = await find_rents(session, start, end, item_id)
        schedule = await session.get(ScheduleRent, sch_id)
        if (
            rent_id not in {r.id for r in [*free_before, *free_never]}
            or schedule is None
            or schedule.sch_r_rent_id != rent_id
            or schedule.start is None
            or schedule.end is None
            or schedule.start.date() > start
            or schedule.end.date() < end
        ):
            raise HTTPException(409, "Даты уже заняты или объект недоступен")
        session.add(ReserveRentFor(
            occupied=[start, end], owner=owner, rrf_item_id=item_id,
            rrf_rent_id=rent_id, rrf_sch_r_id=sch_id, created_at=datetime.now(),
        ))
        await session.commit()
    return RedirectResponse(f"/item/rent/details/{rent_id}", status_code=303)


@auth()
async def reserve_list_rent(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        rows = await owner_request(session, ReserveRentFor, owner)
        if not rows:
            return PlainTextResponse("you don't have a reservation.!")
        return templates.TemplateResponse(
            request, "make_an_appointment/list_rent.html",
            {"obj_list": [_with_period(r) for r in rows]},
        )


@auth()
async def reserve_detail_rent(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveRentFor, request.path_params["id"], owner)
        return templates.TemplateResponse(
            request, "make_an_appointment/details_rent.html", {"i": _with_period(row)}
        )


@auth()
async def reserve_update_rent(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveRentFor, request.path_params["id"], owner)
        if request.method != "POST":
            _with_period(row)
            return templates.TemplateResponse(
                request, "make_an_appointment/update_rent.html",
                {"i": row, "rsv_period": getattr(row, "reserve_period", "")},
            )
        form = await request.form()
        start, end = _period(form.get("time_start"), form.get("time_end"))
        await session.execute(select(Rent.id).where(Rent.id == row.rrf_rent_id).with_for_update())
        clash = await session.scalar(
            select(ReserveRentFor.id).where(
                ReserveRentFor.id != row.id,
                ReserveRentFor.rrf_rent_id == row.rrf_rent_id,
                ReserveRentFor.occupied[1] <= end,
                ReserveRentFor.occupied[2] >= start,
            ).limit(1)
        )
        if clash:
            raise HTTPException(409, "Даты уже заняты")
        row.occupied = [start, end]
        row.description = text_field(form, "description", required=False)
        row.modified_at = datetime.now()
        await session.commit()
        return RedirectResponse(f"/reserve/detail-rent/{row.id}", status_code=303)


@auth()
async def rrf_delete(request):
    async with async_session() as session:
        owner = await current_user_id(request, session)
        row = await owned(session, ReserveRentFor, request.path_params["id"], owner)
        if request.method != "POST":
            return templates.TemplateResponse(request, "make_an_appointment/delete.html", {"i": row})
        await session.delete(row)
        await session.commit()
    return RedirectResponse("/reserve/list-rent", status_code=303)
