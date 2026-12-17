import re
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse
from starlette.templating import Jinja2Templates

from db_config.settings import settings
from db_config.storage_config import async_session

from auth_privileged.opt_slc import get_privileged_user

from .img import del_user, user_img_creat
from .models import User
from .opt_slc import on_off_visited, visited
from .token import (
    DUMMY_HASH,
    check_password_length,
    encode_access,
    hash_password,
    mail_verify,
    utcnow_naive,
    verify_link,
    verify_password,
)
from mail.verify import verify_mail


BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = (BASE_DIR / "static" / "upload").resolve()

ACCESS_TOKEN_DAYS = int(getattr(settings, "ACCESS_TOKEN_DAYS", 7))
# Часть файла в multipart. В Starlette 1.10 у request.form() лимит по умолчанию
# 1 МБ (max_part_size) — фото больше этого обрывается, если лимит не поднять.
MAX_PART_SIZE = 6 * 1024 * 1024

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NAME_MAX = 30
EMAIL_MAX = 120
LIST_PAGE_SIZE = 50

_COOKIE = {
    "key": "visited",
    "path": "/",
    "httponly": True,
    "secure": not settings.DEBUG,
    "samesite": "lax",
}


def _msg_redirect(text: str) -> RedirectResponse:
    return RedirectResponse(f"/messages?msg={quote(text)}", status_code=303)


def _set_auth_cookie(response, token: str) -> None:
    response.set_cookie(
        value=token,
        max_age=ACCESS_TOKEN_DAYS * 24 * 3600,
        **_COOKIE,
    )


def _clear_auth_cookie(response) -> None:
    # secure/samesite/path должны совпасть с set_cookie, иначе браузер
    # может не снять Secure-cookie, выставленную при DEBUG=false.
    response.delete_cookie(**_COOKIE)


def _require_owner(request, id_: int) -> None:
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not hasattr(user, "user_id"):
        raise HTTPException(401, "Требуется авторизация")
    if int(user.user_id) != int(id_):
        raise HTTPException(403, "Это не ваш аккаунт")


async def _get_user_by_email(session, email: str):
    # func.lower нужен для старых строк, сохранённых не в нижнем регистре.
    # Новые адреса пишутся уже в lower().
    stmt = select(User).where(func.lower(User.email) == email.lower())
    return (await session.execute(stmt)).scalars().first()


async def _send_verify_mail(email: str) -> None:
    await verify_mail(
        f"Follow the link, confirm your email - {verify_link(email)}",
        email,
    )


def _remove_upload(web_path: str | None) -> None:
    if not web_path or not isinstance(web_path, str):
        return
    relative = web_path.lstrip("/")
    if relative.startswith("/") or ".." in Path(relative).parts:
        return
    target = (BASE_DIR / relative).resolve()
    if target.is_relative_to(UPLOAD_DIR) and target.is_file():
        target.unlink(missing_ok=True)


def _clean_name(raw) -> str:
    name = str(raw or "").strip()
    if not name or len(name) > NAME_MAX or any(ord(ch) < 32 for ch in name):
        raise HTTPException(400, f"Имя: от 1 до {NAME_MAX} символов, без управляющих символов")
    return name


def _clean_email(raw) -> str:
    email = str(raw or "").strip().lower()
    if len(email) > EMAIL_MAX or not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "Некорректный email")
    return email


async def user_register(request):
    template = "auth/register.html"

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with request.form() as form:
        name = _clean_name(form.get("name"))
        email = _clean_email(form.get("email"))
        password = str(form.get("password") or "")

    check_password_length(password)
    password_hash = await hash_password(password)
    now = utcnow_naive()

    async with async_session() as session:
        if await session.scalar(select(User.id).where(User.name == name)):
            raise HTTPException(400, "Это имя уже занято")
        if await _get_user_by_email(session, email):
            raise HTTPException(400, "Этот email уже зарегистрирован")

        session.add(
            User(
                name=name,
                email=email,
                password=password_hash,
                created_at=now,
                modified_at=now,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise HTTPException(400, "Имя или email уже зарегистрированы")

    try:
        await _send_verify_mail(email)
    except Exception:
        return _msg_redirect(
            "Аккаунт создан, но письмо не ушло. Запросите его ещё раз."
        )
    return _msg_redirect("Перейдите по ссылке в письме, чтобы подтвердить email.")


async def user_login(request):
    template = "auth/login.html"

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with request.form() as form:
        email = str(form.get("email") or "").strip().lower()
        password = str(form.get("password") or "")

    # Длинный пароль не хешируем: это дешёвый способ положить CPU.
    if len(password) > 128:
        raise HTTPException(400, "Неверный email или пароль")

    async with async_session() as session:
        user = await _get_user_by_email(session, email) if email else None
        stored_hash = user.password if user else DUMMY_HASH
        valid, new_hash = await verify_password(password, stored_hash)
        if user is None or not valid:
            raise HTTPException(400, "Неверный email или пароль")

        if not user.email_verified:
            raise HTTPException(
                401,
                "Электронная почта не подтверждена. Проверьте почту или отправьте письмо ещё раз.",
            )
        if not user.is_active:
            raise HTTPException(403, "Аккаунт отключён")

        if new_hash:
            user.password = new_hash
        user.last_login_date = utcnow_naive()
        await session.commit()

        user_id = user.id
        user_name = user.name
        user_email = user.email
        password_hash = user.password
        is_privileged = bool(user.privileged)

    if is_privileged:
        # Отдельный вход привилегированного режима, cookie visited не ставим.
        return RedirectResponse("/privileged/login", status_code=303)

    token = encode_access(
        user_id=user_id,
        name=user_name,
        email=user_email,
        password_hash=password_hash,
        days=ACCESS_TOKEN_DAYS,
    )
    response = RedirectResponse("/", status_code=303)
    _set_auth_cookie(response, token)
    return response


@on_off_visited()
async def user_logout(request):
    template = "auth/logout.html"

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    response = RedirectResponse("/", status_code=303)
    _clear_auth_cookie(response)
    return response


@visited()
async def user_update(request):
    basewidth = 256
    id_ = request.path_params["id"]
    template = "auth/update.html"
    _require_owner(request, id_)

    if request.method != "POST":
        async with async_session() as session:
            user = await session.get(User, id_)
            if user is None:
                raise HTTPException(404, "Пользователь не найден")
            return templates.TemplateResponse(request, template, {"i": user})

    async with request.form(
        max_files=1,
        max_fields=10,
        max_part_size=MAX_PART_SIZE,
    ) as form:
        name = _clean_name(form.get("name"))
        upload = form.get("file")
        del_obj = form.get("del_bool")
        new_file = None
        if upload is not None and getattr(upload, "filename", ""):
            new_file = await user_img_creat(upload, request.user.email, basewidth)

    async with async_session() as session:
        user = await session.get(User, id_)
        if user is None:
            _remove_upload(new_file)
            raise HTTPException(404, "Пользователь не найден")

        if name != user.name:
            taken = await session.scalar(
                select(User.id).where(User.name == name, User.id != id_)
            )
            if taken:
                _remove_upload(new_file)
                raise HTTPException(400, "Это имя уже занято")

        old_file = user.file
        if new_file:
            user.file = new_file
        elif del_obj:
            user.file = None

        user.name = name
        user.modified_at = utcnow_naive()
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            _remove_upload(new_file)
            raise HTTPException(400, "Это имя уже занято")

    if old_file and (new_file or del_obj):
        _remove_upload(old_file)

    return RedirectResponse(f"/account/details/{id_}", status_code=303)


@visited()
async def user_delete(request):
    id_ = request.path_params["id"]
    template = "auth/delete.html"
    _require_owner(request, id_)

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with async_session() as session:
        user = await session.get(User, id_)
        if user is None:
            raise HTTPException(404, "Пользователь не найден")
        email = user.email
        await session.delete(user)
        await session.commit()

    await del_user(email)

    response = RedirectResponse("/", status_code=303)
    _clear_auth_cookie(response)
    return response


async def verify_email(request):
    return await mail_verify(request)


async def resend_email(request):
    template = "auth/resend.html"

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with request.form() as form:
        email = str(form.get("email") or "").strip().lower()

    send_to = None
    if email and len(email) <= EMAIL_MAX and EMAIL_RE.fullmatch(email):
        async with async_session() as session:
            user = await _get_user_by_email(session, email)
            if user is not None and not user.email_verified:
                send_to = user.email

    if send_to:
        try:
            await _send_verify_mail(send_to)
        except Exception:
            pass

    return _msg_redirect(
        "Если адрес зарегистрирован и не подтверждён, письмо отправлено."
    )


async def user_list(request):
    template = "auth/list.html"

    # list.html показывает email, is_admin, privileged и все связи.
    # Это экран администратора, не публичный каталог.
    auth_user = getattr(request, "user", None)
    if auth_user is None or not auth_user.is_authenticated:
        return RedirectResponse("/account/login", status_code=303)
    if not getattr(auth_user, "is_admin", False):
        raise HTTPException(403, "Список пользователей доступен только администратору")

    try:
        page = max(int(request.query_params.get("page", 1)), 1)
    except (TypeError, ValueError):
        page = 1

    async with async_session() as session:
        # selectinload обязателен: шаблон читает i.user_item и остальные связи.
        # joinedload на 14 коллекциях даёт декартово произведение.
        # В async lazy="select" срывается с MissingGreenlet, если options убрать.
        stmt = (
            select(User)
            .options(
                selectinload(User.user_item),
                selectinload(User.user_rent),
                selectinload(User.user_service),
                selectinload(User.user_cmt),
                selectinload(User.user_group),
                selectinload(User.user_chat),
                selectinload(User.one_chat),
                selectinload(User.user_one_one),
                selectinload(User.user_participant),
                selectinload(User.user_rrf),
                selectinload(User.user_rsf),
                selectinload(User.user_sch_r),
                selectinload(User.user_sch_s),
                selectinload(User.user_dump_s),
            )
            .order_by(User.id)
            .limit(LIST_PAGE_SIZE)
            .offset((page - 1) * LIST_PAGE_SIZE)
        )
        result = (await session.execute(stmt)).scalars().all()
        return templates.TemplateResponse(
            request, template, {"result": result, "page": page}
        )


async def user_detail(request):
    id_ = request.path_params["id"]
    template = "auth/details.html"

    async with async_session() as session:
        user = await session.get(User, id_)
        if user is None:
            return RedirectResponse("/account/list", status_code=303)

        prv = await get_privileged_user(request, session)
        return templates.TemplateResponse(
            request, template, {"i": user, "prv": prv}
        )
