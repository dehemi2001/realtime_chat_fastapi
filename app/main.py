from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.admin import setup_admin
from app.config import get_settings
from app.core.dependencies import LoginRequiredRedirect, is_htmx
from app.core.templates import render
from app.database import AsyncSessionLocal, engine, init_db
from app.routers import auth, chat, users

settings = get_settings()


def create_app(
    *,
    db_engine: AsyncEngine | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> FastAPI:
    active_engine = db_engine or engine
    active_session_factory = session_factory or AsyncSessionLocal

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        (settings.MEDIA_DIR / "avatars").mkdir(parents=True, exist_ok=True)
        (settings.MEDIA_DIR / "files").mkdir(parents=True, exist_ok=True)
        await init_db(active_engine)
        yield

    app = FastAPI(
        title=settings.PROJECT_TITLE,
        debug=settings.DEBUG,
        lifespan=lifespan,
    )
    app.state.session_factory = active_session_factory

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.SECRET_KEY,
        session_cookie=settings.SESSION_COOKIE_NAME,
        max_age=settings.SESSION_MAX_AGE,
        same_site="lax",
        https_only=not settings.DEBUG,
    )

    @app.exception_handler(LoginRequiredRedirect)
    async def login_required_handler(request: Request, exc: LoginRequiredRedirect):
        target = f"/accounts/login/?next={quote(exc.next_url, safe='/?=&')}"
        if is_htmx(request):
            return Response(status_code=status.HTTP_200_OK, headers={"HX-Redirect": target})
        return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == status.HTTP_404_NOT_FOUND and "text/html" in request.headers.get(
            "accept", ""
        ):
            return render(request, "404.html", status_code=status.HTTP_404_NOT_FOUND, pop_messages=False)
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    settings.STATIC_DIR.mkdir(parents=True, exist_ok=True)
    settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(settings.STATIC_DIR)), name="static")
    app.mount("/media", StaticFiles(directory=str(settings.MEDIA_DIR)), name="media")

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(chat.router)

    setup_admin(app, active_engine, active_session_factory)

    @app.get("/health", tags=["health"])
    async def health_check():
        return {"status": "ok"}

    return app


app = create_app()
