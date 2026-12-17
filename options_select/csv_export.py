import csv
import datetime
import io

from starlette.responses import Response

from auth_privileged.opt_slc import get_privileged_user, owner_prv
from item.models import Item

COLUMNS = ("id", "title", "description", "file", "created_at", "modified_at", "owner")


def safe_cell(value):
    """Защита от CSV/Excel formula injection."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


async def export_csv(request, session):
    prv = await get_privileged_user(request, session)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    for row in await owner_prv(session, Item, prv):
        writer.writerow([safe_cell(getattr(row, c)) for c in COLUMNS])
    name = f"or_{datetime.datetime.now():%Y-%m-%d-%H-%M-%S}.csv"
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
