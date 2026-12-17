from sqlalchemy import select

from starlette.authentication import AuthCredentials, AuthenticationBackend, BaseUser

from db_config.storage_config import async_session

from .models import Privileged
from .token import decode_privileged


class PrivilegedUser(BaseUser):
    def __init__(self, prv_key: str, user_id: int, email: str) -> None:
        self.prv_key = prv_key
        self.user_id = user_id
        self.email = email

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return self.email or str(self.prv_key)

    def __str__(self) -> str:
        return f"prv: user_id={self.user_id}, email={self.email}"


class PrivilegedBackend(AuthenticationBackend):
    def __init__(self, key: str, algorithm: str) -> None:
        # key/algorithm читает token.py из settings. Аргументы сохранены,
        # чтобы вызов из main.py не менялся.
        self.key = str(key)
        self.algorithm = algorithm

    async def auth_privileged(self, conn):
        path = conn.url.path
        if path.startswith("/static"):
            return None

        token = conn.cookies.get("privileged")
        if not token:
            return None

        payload = decode_privileged(token)
        if payload is None:
            # Протухшая cookie — аноним, а не HTTP 400 на весь сайт.
            return None

        async with async_session() as session:
            prv = (
                await session.execute(
                    select(Privileged).where(Privileged.prv_key == payload["prv_key"])
                )
            ).scalars().first()
            if prv is None or prv.prv_in is None:
                return None
            from account.models import User

            user = await session.get(User, prv.prv_in)
            if (
                user is None
                or not user.privileged
                or not user.is_active
                or not user.email_verified
            ):
                return None
            user_id = user.id
            email = user.email

        # Строка "auth_prv" — это последовательность символов.
        # list("auth_prv") попадает в request.auth.scopes по буквам.
        return (
            AuthCredentials(["auth_prv"]),
            PrivilegedUser(prv_key=payload["prv_key"], user_id=user_id, email=email),
        )
