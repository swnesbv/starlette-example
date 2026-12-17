"""Совместимый интерфейс загрузки изображений с безопасной реализацией."""
from account.img import (
    UPLOAD_ROOT,
    _ext_of,
    _read_limited,
    _safe_id,
    _safe_segment,
    _store,
)


async def img_creat(request, file, mdl, id_fle, basewidth):
    """Сохраняет только проверенное PNG/JPEG внутри static/upload."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        from starlette.exceptions import HTTPException
        raise HTTPException(401, "Требуется авторизация")

    email = _safe_segment(getattr(user, "email", ""), "email")
    model = _safe_segment(mdl, "mdl")
    if model not in {"user", "item", "rent", "service"}:
        from starlette.exceptions import HTTPException
        raise HTTPException(400, "Некорректный раздел")

    data = await _read_limited(file)
    return await _store(
        data,
        UPLOAD_ROOT / model / email / _safe_id(id_fle),
        _ext_of(file),
        int(basewidth),
    )
