from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    BaseUser,
)

from db_config.storage_config import async_session

from .models import User
from .token import decode_access, fingerprints_equal, password_fingerprint


class JwtUser(BaseUser):
    def __init__(
        self,
        username: str,
        user_id: int,
        email: str,
        pwh: str,
        is_admin: bool,
    ) -> None:
        self.username = username
        self.user_id = user_id
        self.email = email
        # Отпечаток хеша пароля на момент входа. Нужен, чтобы смена пароля
        # сразу гасила эту cookie.
        self.pwh = pwh
        self.is_admin = is_admin

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return self.username

    def __str__(self) -> str:
        return f"user: username={self.username}, id={self.user_id}, email={self.email}"


class JwtBackend(AuthenticationBackend):
    def __init__(self, key: str, algorithm: str):
        # key/algorithm читаются в account.token из settings.
        # Аргументы оставлены, чтобы вызов из main.py не менялся.
        self.key = str(key)
        self.algorithm = algorithm

    async def authenticate(self, conn):
        # Статика не смотрит на пользователя. Не трогаем БД и не декодируем JWT
        # на каждый css/js/картинку.
        path = conn.url.path
        if path.startswith("/static"):
            return None

        token = conn.cookies.get("visited")
        if not token:
            return None

        payload = decode_access(token)
        if payload is None:
            # Протухшая или чужая cookie: аноним, а не HTTP 400 на весь сайт.
            return None

        async with async_session() as session:
            db_user = await session.get(User, payload["user_id"])
            if (
                db_user is None
                or not db_user.is_active
                or not db_user.email_verified
                or not fingerprints_equal(
                    password_fingerprint(db_user.password),
                    payload["pwh"],
                )
            ):
                return None
            username = db_user.name
            email = db_user.email
            user_id = db_user.id
            is_admin = bool(db_user.is_admin)

        # Строка "authenticated" — это последовательность символов, не один scope.
        # Нужен список, иначе request.auth.scopes == list("authenticated").
        return (
            AuthCredentials(["authenticated"]),
            JwtUser(
                username=username,
                user_id=user_id,
                email=email,
                pwh=payload["pwh"],
                is_admin=is_admin,
            ),
        )
