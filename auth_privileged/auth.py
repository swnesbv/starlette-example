import typing

from starlette.authentication import AuthenticationError, BaseUser
from starlette.requests import HTTPConnection
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send


class AuthenticationBackend:
    async def auth_privileged(
        self, conn: HTTPConnection
    ) -> typing.Optional[typing.Tuple[typing.Any, BaseUser]]:
        raise NotImplementedError()


class PrivilegedMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        backend: AuthenticationBackend,
        on_error: typing.Optional[
            typing.Callable[[HTTPConnection, AuthenticationError], Response]
        ] = None,
    ) -> None:
        self.app = app
        self.backend = backend
        self.on_error: typing.Callable[
            [HTTPConnection, AuthenticationError], Response
        ] = on_error if on_error is not None else self.default_on_error

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        conn = HTTPConnection(scope)
        try:
            auth_result = await self.backend.auth_privileged(conn)
        except AuthenticationError as exc:
            response = self.on_error(conn, exc)
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await response(scope, receive, send)
            return

        # Только scope["prv"]. scope["user"] и scope["auth"] принадлежат
        # AuthenticationMiddleware (JWT аккаунта). Запись сюда затирала
        # request.user анонимом или PrivilegedUser без email — и падал
        # request.user.email в prv_update.
        if auth_result is not None:
            scope["prv"] = auth_result[1]
        else:
            scope["prv"] = None

        await self.app(scope, receive, send)

    @staticmethod
    def default_on_error(conn: HTTPConnection, exc: Exception) -> Response:
        return PlainTextResponse(str(exc), status_code=400)
