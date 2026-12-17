from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqladmin import Admin

from app.admin.auth import AdminAuth
from app.admin.views import ChatGroupAdmin, GroupMessageAdmin, UserAdmin
from app.config import get_settings


def setup_admin(
    app: FastAPI,
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> Admin:
    settings = get_settings()
    auth_backend = AdminAuth(
        secret_key=settings.SECRET_KEY,
        session_factory=session_factory,
    )
    admin = Admin(
        app=app,
        engine=engine,
        authentication_backend=auth_backend,
        title=f"{settings.PROJECT_TITLE} Admin",
    )
    admin.add_view(UserAdmin)
    admin.add_view(ChatGroupAdmin)
    admin.add_view(GroupMessageAdmin)
    return admin
