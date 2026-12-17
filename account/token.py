import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import jwt
from passlib.context import CryptContext
from sqlalchemy import func, select

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse

from db_config.settings import settings
from db_config.storage_config import async_session

from .models import User


key = str(settings.SECRET_KEY)
algorithm = settings.JWT_ALGORITHM
EMAIL_TOKEN_EXPIRY_MINUTES = int(settings.EMAIL_TOKEN_EXPIRY_MINUTES)

SCOPE_ACCESS = "access"
SCOPE_EMAIL_VERIFICATION = "email_verification"
SCOPE_RESET_PASSWORD = "reset_password"

PASSWORD_MIN = 8
PASSWORD_MAX = 128
JWT_LEEWAY_SECONDS = 30

# Новые пароли — pbkdf2_sha256. Старые pbkdf2_sha1 принимаются и
# перехешируются при успешном входе (verify_and_update).
pwd_context = CryptContext(
    schemes=["pbkdf2_sha256", "pbkdf2_sha1"],
    deprecated=["pbkdf2_sha1"],
)
# Выравнивает время ответа, когда пользователя с таким email нет.
DUMMY_HASH = pwd_context.hash("dummy-password-not-a-user")

_EMAIL_CLAIMS = ["exp", "iat", "scope", "email"]
_RESET_CLAIMS = ["exp", "iat", "scope", "email", "pwh"]
_ACCESS_CLAIMS = ["exp", "iat", "scope", "email", "user_id", "name", "pwh"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    """UTC без tzinfo: колонки points/last_login — TIMESTAMP WITHOUT TIME ZONE."""
    return utcnow().replace(tzinfo=None)


def app_base_url() -> str:
    return getattr(settings, "BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def check_password_length(password: str) -> None:
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise HTTPException(
            400,
            f"Пароль: от {PASSWORD_MIN} до {PASSWORD_MAX} символов",
        )


async def hash_password(password: str) -> str:
    return await run_in_threadpool(pwd_context.hash, password)


async def verify_password(password: str, stored_hash: str) -> tuple[bool, str | None]:
    return await run_in_threadpool(pwd_context.verify_and_update, password, stored_hash)


def password_fingerprint(password_hash: str) -> str:
    """Отпечаток хеша пароля. После смены пароля старые токены не совпадут."""
    return hmac.new(
        key.encode(),
        (password_hash or "").encode(),
        hashlib.sha256,
    ).hexdigest()[:32]


def fingerprints_equal(left: str, right: str) -> bool:
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    if len(left) != len(right) or not left:
        return False
    return hmac.compare_digest(left, right)


def _encode(email: str, scope: str, minutes: int, **extra) -> str:
    now = utcnow()
    payload = {
        "email": email,
        "scope": scope,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        **extra,
    }
    return jwt.encode(payload, key, algorithm=algorithm)


def encode_verify(email: str) -> str:
    return _encode(email, SCOPE_EMAIL_VERIFICATION, EMAIL_TOKEN_EXPIRY_MINUTES)


def verify_link(email: str) -> str:
    token = encode_verify(email)
    return f"{app_base_url()}/account/email-verify/?token={token}"


def encode_access(
    *,
    user_id: int,
    name: str,
    email: str,
    password_hash: str,
    days: int,
) -> str:
    now = utcnow()
    payload = {
        "user_id": int(user_id),
        "name": name,
        "email": email,
        "scope": SCOPE_ACCESS,
        "pwh": password_fingerprint(password_hash),
        "iat": now,
        "exp": now + timedelta(days=days),
    }
    return jwt.encode(payload, key, algorithm=algorithm)


async def encode_reset_password(email: str, password_hash: str) -> str:
    return _encode(
        email,
        SCOPE_RESET_PASSWORD,
        EMAIL_TOKEN_EXPIRY_MINUTES,
        pwh=password_fingerprint(password_hash),
    )


def access_matches(request, password_hash: str) -> bool:
    auth_user = getattr(request, "user", None)
    pwh = getattr(auth_user, "pwh", None)
    if not isinstance(pwh, str):
        return False
    return fingerprints_equal(password_fingerprint(password_hash), pwh)


def decode_access(token: str) -> dict | None:
    """Access-токен или None. Не бросает AuthenticationError: протухшая cookie
    не должна отвечать 400 на весь сайт."""
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            leeway=JWT_LEEWAY_SECONDS,
            options={"require": _ACCESS_CLAIMS},
        )
    except jwt.InvalidTokenError:
        return None

    if payload.get("scope") != SCOPE_ACCESS:
        return None
    if not isinstance(payload.get("name"), str) or not isinstance(payload.get("email"), str):
        return None
    if not isinstance(payload.get("pwh"), str):
        return None
    try:
        payload["user_id"] = int(payload["user_id"])
    except (TypeError, ValueError):
        return None
    return payload


async def _token_from_request(request) -> str:
    token = request.query_params.get("token")
    if isinstance(token, str) and token:
        return token
    # Форма POST кэшируется Starlette, повторный request.form() безопасен.
    if request.method == "POST":
        form = await request.form()
        raw = form.get("token")
        if isinstance(raw, str) and raw:
            return raw
    raise HTTPException(400, "Token is missing")


def _decode(token: str, scope: str, claims: list[str]) -> dict:
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            leeway=JWT_LEEWAY_SECONDS,
            options={"require": claims},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(401, "Срок действия ссылки истёк") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Ссылка недействительна") from exc

    if payload.get("scope") != scope:
        raise HTTPException(401, "Неверное назначение токена")
    return payload


async def verify_decode(request) -> str:
    token = await _token_from_request(request)
    payload = _decode(token, SCOPE_EMAIL_VERIFICATION, _EMAIL_CLAIMS)
    email = payload.get("email")
    if not isinstance(email, str) or not email:
        raise HTTPException(401, "Ссылка недействительна")
    return email


async def mail_verify(request):
    email = await verify_decode(request)

    async with async_session() as session:
        user = (
            await session.execute(
                select(User).where(func.lower(User.email) == email.lower())
            )
        ).scalars().first()

        if not user:
            raise HTTPException(401, "Ссылка недействительна")

        if user.email_verified:
            msg = quote("Электронная почта уже подтверждена")
            return RedirectResponse(f"/messages?msg={msg}", status_code=303)

        # is_active здесь — флаг активации почтой, не «бан».
        # Повторное письмо не реанимирует уже подтверждённый и затем
        # отключённый аккаунт: эта ветка только для email_verified=False.
        user.email_verified = True
        user.is_active = True
        await session.commit()

    msg = quote("Электронная почта успешно подтверждена")
    return RedirectResponse(f"/messages?msg={msg}", status_code=303)


async def decode_reset_token(request) -> dict:
    token = await _token_from_request(request)
    payload = _decode(token, SCOPE_RESET_PASSWORD, _RESET_CLAIMS)
    if not isinstance(payload.get("email"), str) or not isinstance(payload.get("pwh"), str):
        raise HTTPException(401, "Ссылка недействительна")
    return payload
