import functools

from starlette.responses import RedirectResponse

from db_config.storage_config import async_session

from auth_privileged.opt_slc import get_privileged_user

from .models import User
from .token import access_matches


def _login_redirect() -> RedirectResponse:
    # Starlette 1.10: RedirectResponse по умолчанию 307 и повторяет метод.
    # POST на закрытую страницу иначе уходит POST-ом на /account/login.
    return RedirectResponse("/account/login", status_code=303)


def _is_account_user(request) -> bool:
    user = getattr(request, "user", None)
    return bool(
        user is not None
        and user.is_authenticated
        and getattr(user, "user_id", None) is not None
        and isinstance(getattr(user, "pwh", None), str)
    )


async def get_token_visited(request) -> str | None:
    """Email текущего access-пользователя. None, если cookie нет или она отвергнута."""
    if not _is_account_user(request):
        return None
    email = getattr(request.user, "email", None)
    return email if isinstance(email, str) else None


async def get_visited_user(request, session):
    """ORM-пользователь, если cookie всё ещё соответствует паролю в БД."""
    if not _is_account_user(request):
        return None
    user = await session.get(User, int(request.user.user_id))
    if user is None or not user.is_active or not user.email_verified:
        return None
    if user.email != request.user.email:
        return None
    if not access_matches(request, user.password):
        return None
    return user


def on_off_visited():
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(request, *a, **ka):
            # JwtBackend уже сверил токен с БД. Повторный SELECT здесь не нужен:
            # эта проверка только про наличие аутентификации.
            if _is_account_user(request):
                return await func(request, *a, **ka)
            return _login_redirect()

        return wrapper

    return decorator


def visited():
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(request, *a, **ka):
            # Повторная сверка с БД на операциях с аккаунтом (update/delete):
            # пароль могли сменить между middleware и телом view.
            async with async_session() as session:
                user = await get_visited_user(request, session)
            if user is not None:
                return await func(request, *a, **ka)
            return _login_redirect()

        return wrapper

    return decorator


def auth():
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(request, *a, **ka):
            if _is_account_user(request):
                return await func(request, *a, **ka)
            async with async_session() as session:
                prv = await get_privileged_user(request, session)
            if prv is not None:
                return await func(request, *a, **ka)
            return RedirectResponse("/", status_code=303)

        return wrapper

    return decorator
