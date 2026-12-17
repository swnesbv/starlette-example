from pathlib import Path
from urllib.parse import quote

from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse
from starlette.templating import Jinja2Templates

from account.models import User
from db_config.settings import settings
from db_config.storage_config import async_session
from mail.verify import verify_mail

from .img import del_user, remove_web_path, user_img_creat
from .models import Privileged
from .opt_slc import get_privileged_user, get_random_string, privileged
from .token import (
    DUMMY_HASH,
    PRIVILEGED_HOURS,
    encode_privileged,
    mail_verify,
    utcnow_naive,
    verify_link,
    verify_password,
)


BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

NAME_MAX = 30
EMAIL_MAX = 120
LIST_PAGE_SIZE = 50
# В Starlette 1.10 у request.form() лимит части по умолчанию 1 МБ.
MAX_PART_SIZE = 6 * 1024 * 1024

_COOKIE = {
    "key": "privileged",
    "path": "/",
    "httponly": True,
    "secure": not settings.DEBUG,
    "samesite": "lax",
    "max_age": PRIVILEGED_HOURS * 3600,
}


def _set_cookie(response, token: str) -> None:
    response.set_cookie(value=token, **_COOKIE)


def _clear_cookie(response) -> None:
    # delete_cookie не принимает max_age. secure/samesite/path должны совпасть
    # с set_cookie, иначе браузер может не снять Secure-cookie.
    response.delete_cookie(
        key=_COOKIE["key"],
        path=_COOKIE["path"],
        httponly=True,
        secure=_COOKIE["secure"],
        samesite=_COOKIE["samesite"],
    )


async def _user_by_email(session, email: str):
    stmt = select(User).where(func.lower(User.email) == email.lower())
    return (await session.execute(stmt)).scalars().first()


def _owns(prv, user_id: int) -> bool:
    return prv is not None and prv.id == user_id


async def prv_login(request):
    if request.method != "POST":
        return templates.TemplateResponse(request, "/auth/login.html")

    async with request.form() as form:
        email = str(form.get("email") or "").strip().lower()
        password = str(form.get("password") or "")

    if not email or len(email) > EMAIL_MAX or not 1 <= len(password) <= 128:
        raise HTTPException(400, "Неверный email или пароль")

    async with async_session() as session:
        user = await _user_by_email(session, email)
        stored = user.password if user is not None else DUMMY_HASH
        valid, new_hash = await verify_password(password, stored)
        if user is None or not valid:
            raise HTTPException(400, "Неверный email или пароль")
        if not user.email_verified:
            raise HTTPException(401, "Электронная почта не подтверждена")
        if not user.is_active:
            raise HTTPException(403, "Аккаунт отключён")
        if not user.privileged:
            return RedirectResponse("/account/login", status_code=303)

        if new_hash:
            user.password = new_hash
        user.last_login_date = utcnow_naive()

        await session.execute(delete(Privileged).where(Privileged.prv_in == user.id))
        prv_key = await get_random_string()
        session.add(Privileged(prv_key=prv_key, prv_in=user.id))
        await session.commit()
        token = encode_privileged(prv_key)

    response = RedirectResponse("/", status_code=303)
    _set_cookie(response, token)
    return response


@privileged()
async def prv_logout(request):
    template = "/auth/logout.html"
    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with async_session() as session:
        prv_user = await get_privileged_user(request, session)
        if prv_user is not None:
            await session.execute(
                delete(Privileged).where(Privileged.prv_in == prv_user.id)
            )
            await session.commit()

    response = RedirectResponse("/", status_code=303)
    _clear_cookie(response)
    return response


@privileged()
async def prv_update(request):
    basewidth = 256
    id_ = request.path_params["id"]
    template = "/auth/update.html"

    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        user = await session.get(User, id_)
        if user is None:
            raise HTTPException(404, "Пользователь не найден")
        if not _owns(prv, user.id):
            raise HTTPException(403, "Это не ваш аккаунт")

        if request.method != "POST":
            return templates.TemplateResponse(request, template, {"i": user, "prv": prv})

        email = user.email

    async with request.form(
        max_files=1,
        max_fields=10,
        max_part_size=MAX_PART_SIZE,
    ) as form:
        name = str(form.get("name") or "").strip()
        upload = form.get("file")
        del_obj = form.get("del_bool")
        if not name or len(name) > NAME_MAX or any(ord(ch) < 32 for ch in name):
            raise HTTPException(400, f"Имя: от 1 до {NAME_MAX} символов")
        new_file = None
        if upload is not None and getattr(upload, "filename", ""):
            new_file = await user_img_creat(upload, email, basewidth)

    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        user = await session.get(User, id_)
        if user is None:
            remove_web_path(new_file)
            raise HTTPException(404, "Пользователь не найден")
        if not _owns(prv, user.id):
            remove_web_path(new_file)
            raise HTTPException(403, "Это не ваш аккаунт")

        if name != user.name:
            taken = await session.scalar(
                select(User.id).where(User.name == name, User.id != user.id)
            )
            if taken:
                remove_web_path(new_file)
                raise HTTPException(400, "Это имя уже занято")

        old_file = user.file
        user.name = name
        user.modified_at = utcnow_naive()
        if new_file:
            user.file = new_file
        elif del_obj:
            user.file = None
        await session.commit()

    if old_file and (new_file or del_obj):
        remove_web_path(old_file)
    return RedirectResponse(f"/account/details/{id_}", status_code=303)


@privileged()
async def prv_delete(request):
    id_ = request.path_params["id"]
    template = "/auth/delete.html"

    async with async_session() as session:
        prv = await get_privileged_user(request, session)
        user = await session.get(User, id_)
        if user is None:
            raise HTTPException(404, "Пользователь не найден")
        if not _owns(prv, user.id):
            raise HTTPException(403, "Это не ваш аккаунт")

        if request.method != "POST":
            return templates.TemplateResponse(request, template)

        email = user.email
        # AsyncSession.delete — корутина, без await удаление не выполняется.
        await session.delete(user)
        await session.commit()

    await del_user(email)
    response = RedirectResponse("/", status_code=303)
    _clear_cookie(response)
    return response


async def verify_email(request):
    if request.method != "GET":
        raise HTTPException(405, "Method not allowed")
    return await mail_verify(request)


async def resend_email(request):
    template = "/auth/resend.html"
    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    async with request.form() as form:
        email = str(form.get("email") or "").strip().lower()

    send_to = None
    if email and len(email) <= EMAIL_MAX:
        async with async_session() as session:
            user = await _user_by_email(session, email)
            if user is not None and not user.email_verified:
                send_to = user.email

    if send_to:
        try:
            await verify_mail(
                f"Follow the link, confirm your email - {verify_link(send_to)}",
                send_to,
            )
        except Exception:
            pass

    return RedirectResponse(
        "/messages?msg="
        + quote("Если адрес зарегистрирован и не подтверждён, письмо отправлено."),
        status_code=303,
    )


@privileged()
async def prv_list(request):
    template = "/auth/list.html"
    try:
        page = max(int(request.query_params.get("page", 1)), 1)
    except (TypeError, ValueError):
        page = 1

    async with async_session() as session:
        # list.html читает связи User. Без selectinload async-сессия
        # падает с MissingGreenlet в момент рендера шаблона.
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
        prv = await get_privileged_user(request, session)
        return templates.TemplateResponse(
            request, template, {"result": result, "prv": prv, "page": page}
        )


@privileged()
async def prv_detail(request):
    id_ = request.path_params["id"]
    template = "/auth/details.html"
    async with async_session() as session:
        user = await session.get(User, id_)
        if user is None:
            return RedirectResponse("/privileged/list", status_code=303)
        prv = await get_privileged_user(request, session)
        return templates.TemplateResponse(
            request, template, {"i": user, "prv": prv}
        )
