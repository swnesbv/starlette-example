from sqlalchemy import func, select

from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, RedirectResponse
from starlette.templating import Jinja2Templates
from pathlib import Path

from db_config.storage_config import async_session
from mail.verify import verify_mail

from .models import User
from .token import (
    app_base_url,
    check_password_length,
    decode_reset_token,
    encode_reset_password,
    fingerprints_equal,
    hash_password,
    password_fingerprint,
)


BASE_DIR = Path(__file__).resolve().parent.parent
# Абсолютный каталог. Относительное "templates" ломается, если cwd не корень проекта.
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

_RESET_OK = (
    "Если адрес зарегистрирован, ссылка для восстановления пароля отправлена на почту."
)


async def reset_password(request):
    template = "auth/reset-password.html"

    if request.method != "POST":
        return templates.TemplateResponse(request, template)

    form = await request.form()
    email = str(form.get("email") or "").strip().lower()

    email_to = None
    password_hash = None
    if email and len(email) <= 120 and "\n" not in email and "\r" not in email:
        async with async_session() as session:
            user = (
                await session.execute(
                    select(User).where(func.lower(User.email) == email)
                )
            ).scalars().first()
            # Не сообщаем, есть ли такой ящик: иначе это перечисление пользователей.
            if user is not None:
                email_to = user.email
                password_hash = user.password

    if email_to and password_hash:
        token = await encode_reset_password(email_to, password_hash)
        link = f"{app_base_url()}/account/reset-password-confirm/?token={token}"
        try:
            await verify_mail(
                f"Follow the link to reset your password - {link}",
                email_to,
            )
        except Exception:
            # Ошибка почты не должна отличаться от «такого адреса нет».
            pass

    return PlainTextResponse(_RESET_OK)


async def reset_password_verification(request):
    payload = await decode_reset_token(request)
    email = payload["email"]
    pwh = payload["pwh"]

    async with async_session() as session:
        user = (
            await session.execute(
                select(User).where(func.lower(User.email) == email.lower())
            )
        ).scalars().first()
        if user is None or not fingerprints_equal(password_fingerprint(user.password), pwh):
            raise HTTPException(401, "Ссылка недействительна или уже использована")

        form = await request.form()
        new_password = str(form.get("password") or "")
        check_password_length(new_password)

        user.password = await hash_password(new_password)
        await session.commit()


async def reset_password_confirm(request):
    template = "auth/reset-password-confirm.html"

    if request.method == "GET":
        token = request.query_params.get("token", "")
        # Браузер отправит POST на тот же URL и сохранит ?token=.
        # Надёжнее ещё и скрытое поле — см. пояснение к шаблону.
        return templates.TemplateResponse(request, template, {"token": token})

    if request.method == "POST":
        await reset_password_verification(request)
        return RedirectResponse("/account/login", status_code=303)

    raise HTTPException(405, "Method not allowed")
