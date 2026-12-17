import csv
import io
from datetime import datetime

from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

import nh3

MAX_CSV_BYTES = 1024 * 1024


async def read_csv(request, field: str) -> list[dict]:
    """CSV из формы в память: без временных файлов, с лимитом размера."""
    async with request.form(max_files=1) as form:
        upload = form.get(field)
        if not isinstance(upload, UploadFile) or not upload.filename:
            raise HTTPException(400, "Файл не выбран")
        data = await upload.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(413, "Файл слишком большой")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
        required = {"title", "description"}
        headers = set(reader.fieldnames or ())
        if not required.issubset(headers):
            raise HTTPException(400, "CSV должен содержать колонки title и description")
        rows = list(reader)
        if len(rows) > 5000:
            raise HTTPException(413, "В CSV слишком много строк")
        if any(None in row for row in rows):
            raise HTTPException(400, "В CSV обнаружено неверное количество столбцов")
        return rows
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(400, "Нужен корректный CSV в UTF-8") from None


async def import_csv(request, session, model, prv):
    rows = await read_csv(request, "url_f")
    try:
        session.add_all([
            model(
                title=r["title"][:30],
                description=nh3.clean(r["description"] or ""),
                owner=prv.id,
                created_at=datetime.now(),
            )
            for r in rows
        ])
    except (KeyError, TypeError):
        raise HTTPException(400, "Нужны колонки title, description") from None
