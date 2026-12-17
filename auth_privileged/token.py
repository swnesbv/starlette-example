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

from account.models import User
from db_config.settings import settings
from db_config.storage_config import async_session


key = str(settings.SECRET_KEY)
algorithm = settings.JWT_ALGORITHM
EMAIL_TOKEN_EXPIRY_MINUTES = int(settings.EMAIL_TOKEN_EXPIRY_MINUTES)
PRIVILEGED_HOURS = 12
JWT_LEEWAY_SECONDS = 30
PASSWORD_MIN = 8
PASSWORD_MAX = 128

SCOPE_PRIVILEGED = "privileged"
SCOPE_EMAIL = "email_verification"
SCOPE_RESET = "reset_password"

# Тот же набор, что у обычного входа: старый pbkdf2_sha1 ещё проверяется,
# новый пароль пишется как pbkdf2_sha256. Иначе вход привилегированного
# ломается после смены схемы в account.
pwd_context = CryptContext(
    schemes=["pbkdf2_sha256", "pbkdf2_sha1"],
    deprecated=["pbkdf2_sha1"],
)
DUMMY_HASH = pwd_context.hash("dummy-password-not-a-user")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_naive() -> datetime:
    return utcnow().replace(tzinfo=None)


def app_base_url() -> str:
    return getattr(settings, "BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def check_password_length(password: str) -> None:
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise HTTPException(
            400, f"Пароль: от {PASSWORD_MIN} до {PASSWORD_MAX} символов"
        )


async def hash_password(password: str) -> str:
    return await run_in_threadpool(pwd_context.hash, password)


async def verify_password(password: str, stored_hash: str) -> tuple[bool, str | None]:
    return await run_in_threadpool(pwd_context.verify_and_update, password, stored_hash)


def password_fingerprint(password_hash: str) -> str:
    return hmac.new(
        key.encode(), (password_hash or "").encode(), hashlib.sha256
    ).hexdigest()[:32]


def fingerprints_equal(left: str, right: str) -> bool:
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    if not left or len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def _encode(payload: dict) -> str:
    return jwt.encode(payload, key, algorithm=algorithm)


def encode_privileged(prv_key: str) -> str:
    now = utcnow()
    return _encode(
        {
            "prv_key": prv_key,
            "scope": SCOPE_PRIVILEGED,
            "iat": now,
            "exp": now + timedelta(hours=PRIVILEGED_HOURS),
        }
    )


def encode_verify(email: str) -> str:
    now = utcnow()
    return _encode(
        {
            "email": email,
            "scope": SCOPE_EMAIL,
            "iat": now,
            "exp": now + timedelta(minutes=EMAIL_TOKEN_EXPIRY_MINUTES),
        }
    )


def verify_link(email: str) -> str:
    # Роуты этого пакета смонтированы на /privileged, не на heroku и не на /account.
    return (
        f"{app_base_url()}/privileged/email-verify/?token={encode_verify(email)}"
    )


async def encode_reset_password(email: str, password_hash: str) -> str:
    now = utcnow()
    return _encode(
        {
            "email": email,
            "scope": SCOPE_RESET,
            "pwh": password_fingerprint(password_hash),
            "iat": now,
            "exp": now + timedelta(minutes=EMAIL_TOKEN_EXPIRY_MINUTES),
        }
    )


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


def decode_privileged(token: str) -> dict | None:
    """None вместо исключения: битая cookie не должна давать 400 на весь сайт."""
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            leeway=JWT_LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "scope", "prv_key"]},
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get("scope") != SCOPE_PRIVILEGED:
        return None
    prv_key = payload.get("prv_key")
    if not isinstance(prv_key, str) or not prv_key:
        return None
    return payload


async def verify_decode(request) -> str:
    raw = request.query_params.get("token")
    if not isinstance(raw, str) or not raw:
        raise HTTPException(401, "Missing token")
    payload = _decode(raw, SCOPE_EMAIL, ["exp", "iat", "scope", "email"])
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
        if user is None:
            raise HTTPException(401, "Ссылка недействительна")
        if user.email_verified:
            # 304 нельзя: у него не бывает тела, и это не «не изменено».
            msg = quote("Электронная почта уже подтверждена")
            return RedirectResponse(f"/messages?msg={msg}", status_code=303)
        user.email_verified = True
        user.is_active = True
        await session.commit()
    msg = quote("Электронная почта успешно подтверждена")
    return RedirectResponse(f"/messages?msg={msg}", status_code=303)


async def decode_reset_password(request) -> tuple[str, str]:
    raw = request.query_params.get("token")
    if (not isinstance(raw, str) or not raw) and request.method == "POST":
        form = await request.form()
        candidate = form.get("token")
        if isinstance(candidate, str):
            raw = candidate
    if not isinstance(raw, str) or not raw:
        raise HTTPException(401, "Missing token")
    payload = _decode(raw, SCOPE_RESET, ["exp", "iat", "scope", "email", "pwh"])
    email = payload.get("email")
    pwh = payload.get("pwh")
    if not isinstance(email, str) or not isinstance(pwh, str):
        raise HTTPException(401, "Ссылка недействительна")
    return email, pwh
