from sqlalchemy import select
from sqlalchemy.orm import selectinload

from item.models import Item, Rent, ScheduleRent

from .models import ReserveRentFor


def _busy(column, start, end):
    """Подзапрос id, занятых в [start, end]. occupied = [начало, конец] (PG: с 1)."""
    return select(column).where(
        column.is_not(None),
        ReserveRentFor.occupied[1] <= end,
        ReserveRentFor.occupied[2] >= start,
    )


async def _find(session, model, relation, column, start, end, *extra):
    ever = select(column).where(column.is_not(None))
    base = (
        select(model)
        .options(selectinload(relation))
        .where(relation.any((ScheduleRent.start <= start) & (ScheduleRent.end >= end)))
        .where(model.id.not_in(_busy(column, start, end)), *extra)
    )
    reserved_before = (await session.execute(base.where(model.id.in_(ever)))).scalars().all()
    never = (await session.execute(base.where(model.id.not_in(ever)))).scalars().all()
    return reserved_before, never


async def find_items(session, start, end):
    return await _find(session, Item, Item.item_sch_r, ReserveRentFor.rrf_item_id, start, end)


async def find_rents(session, start, end, item_id):
    return await _find(
        session, Rent, Rent.rent_sch_r, ReserveRentFor.rrf_rent_id, start, end,
        Rent.rent_belongs == item_id,
    )
