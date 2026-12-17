"""Общие помощники: текущий пользователь, формы, даты, безопасный HTML/JSON."""
import json
from datetime import datetime
from pathlib import Path

import nh3
from starlette.exceptions import HTTPException
from starlette.templating import Jinja2Templates

from auth_privileged.opt_slc import get_privileged_user

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


async def current_user_id(request, session) -> int:
    """id из JWT-аккаунта или из privileged-сессии; иначе 401."""
    user = request.scope.get("user")
    if getattr(user, "is_authenticated", False):
        return int(user.user_id)
    prv = await get_privileged_user(request, session)
    if prv is None:
        raise HTTPException(401, "Требуется авторизация")
    return prv.id


async def owned(session, model, id_, owner_id):
    """Объект по id, только если он принадлежит owner_id; иначе 404."""
    obj = await session.get(model, int(id_))
    if obj is None or obj.owner != owner_id:
        raise HTTPException(404, "Объект не найден или нет прав")
    return obj


def text_field(form, name: str, max_len: int = 2000, required: bool = True) -> str:
    value = form.get(name)
    value = value.strip() if isinstance(value, str) else ""
    if (required and not value) or len(value) > max_len:
        raise HTTPException(400, f"Некорректное поле: {name}")
    return value


def int_value(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(400, "Ожидалось целое число") from None


def parse_dt(value, fmt: str | None = None) -> datetime:
    try:
        if fmt:
            return datetime.strptime(value, fmt)
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except (TypeError, ValueError):
        raise HTTPException(400, "Некорректная дата") from None


def clean_html(value: str) -> str:
    """Оставляет безопасное форматирование редактора, удаляет script/on*."""
    return nh3.clean(value)


def script_json(data) -> str:
    """JSON, безопасный внутри <script>."""
    raw = json.dumps(data, default=str, ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
