from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from account.middleware import JwtBackend
from account.models import User
from account.token import access_matches
from auth_privileged.auth import PrivilegedMiddleware
from auth_privileged.middleware import PrivilegedBackend
from auth_privileged.opt_slc import get_privileged_user
from db_config.settings import settings
from db_config.storage_config import async_session, engine
from item.models import Slider
from routes.urls import routes as base_routes


BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
debug = settings.DEBUG

# Starlette 1.10: None означает «тело запроса не ограничено».
MAX_BODY = 8 * 1024 * 1024


@asynccontextmanager
async def lifespan(app: Starlette):
    yield
    await engine.dispose()


async def homepage(request):
    async with async_session() as session:
        obj_sl = (
            await session.execute(select(Slider).order_by(Slider.id))
        ).scalars().all()
        prv = await get_privileged_user(request, session)
        # В 1.10 шаблон рендерится сразу, внутри TemplateResponse().
        # Сессию нельзя закрывать до этого вызова: иначе ленивые атрибуты
        # сорвутся. Сигнатура (request, name, context) — единственная
        # допустимая с Starlette 1.0; старая (name, {"request": request}) удалена.
        return templates.TemplateResponse(
            request,
            "index.html",
            {"prv": prv, "obj_sl": obj_sl},
        )


async def details(request):
    auth_user = getattr(request, "user", None)
    if (
        auth_user is None
        or not auth_user.is_authenticated
        or not hasattr(auth_user, "user_id")
    ):
        raise HTTPException(status_code=401, detail="Authentication required")

    user_id = request.path_params["id"]
    if int(auth_user.user_id) != int(user_id):
        raise HTTPException(status_code=403, detail="Forbidden")

    async with async_session() as session:
        detail = await session.get(User, user_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="User not found")
        if not detail.is_active or not detail.email_verified:
            raise HTTPException(status_code=403, detail="Account disabled")
        if not access_matches(request, detail.password):
            raise HTTPException(status_code=401, detail="Session expired")
        return templates.TemplateResponse(
            request,
            "auth/details.html",
            {"i": detail, "prv": None},
        )


async def messages(request):
    msg = request.query_params.get("msg", "")
    return templates.TemplateResponse(request, "messages.html", {"msg": msg})


async def not_found(request, exc):
    return templates.TemplateResponse(request, "404.html", status_code=404)


async def server_error(request, exc):
    return templates.TemplateResponse(request, "500.html", status_code=500)


async def conflict(request, exc):
    return PlainTextResponse("Такая запись уже существует или нарушена связь.", status_code=409)


def _allowed_hosts() -> list[str]:
    raw = str(getattr(settings, "ALLOWED_HOSTS", "") or "")
    hosts = [item.strip() for item in raw.split(",") if item.strip()]
    if not hosts:
        return ["*"]
    if "*" in hosts:
        return ["*"]
    # TestClient Starlette шлёт Host: testserver. Иначе DEBUG-тесты получат 400.
    if debug and "testserver" not in hosts:
        hosts.append("testserver")
    return hosts


routes = [
    Route("/", homepage),
    Route("/details/{id:int}", details),
    Route("/messages", messages),
    Mount(
        "/static",
        app=StaticFiles(directory=str(BASE_DIR / "static")),
        name="static",
    ),
    *base_routes,
]

# Список middleware задаётся от внешнего к внутреннему:
# TrustedHostMiddleware проверяет Host до выполнения остальной логики.
# AuthenticationMiddleware формирует request.user/request.auth из JWT-cookie.
# PrivilegedMiddleware независимо добавляет объект в scope["prv"]; он не
# перезаписывает scope["user"], поэтому middleware не конкурируют за identity.

middleware = [
    Middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts()),
    Middleware(
        AuthenticationMiddleware,
        backend=JwtBackend(
            key=settings.SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        ),
    ),
    Middleware(
        PrivilegedMiddleware,
        backend=PrivilegedBackend(
            key=settings.SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        ),
    ),
]

app = Starlette(
    debug=debug,
    routes=routes,
    middleware=middleware,
    lifespan=lifespan,
    exception_handlers={404: not_found, 500: server_error, IntegrityError: conflict},
    max_body_size=MAX_BODY,
)


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=debug)
