from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request

from app.core.security import verify_password
from app.database import AsyncSessionLocal
from app.models.user import User


class AdminAuth(AuthenticationBackend):
    def __init__(
        self,
        secret_key: str,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        super().__init__(secret_key=secret_key)
        self._session_factory = session_factory or AsyncSessionLocal

    async def login(self, request: Request) -> bool:
        form = await request.form()
        identifier = str(form.get("username", "")).strip().lower()
        password = str(form.get("password", ""))
        if not identifier or not password:
            return False

        async with self._session_factory() as db:
            res = await db.execute(
                select(User).where(
                    or_(User.username == identifier, User.email == identifier),
                    User.is_active.is_(True),
                    User.is_superuser.is_(True),
                )
            )
            user = res.scalar_one_or_none()
            if user is None or not verify_password(password, user.hashed_password):
                return False

            request.session["admin_user_id"] = user.id
            request.session["user_id"] = user.id
            return True

    async def logout(self, request: Request) -> bool:
        request.session.pop("admin_user_id", None)
        request.session.pop("user_id", None)
        return True

    async def authenticate(self, request: Request) -> bool:
        user_id = request.session.get("admin_user_id") or request.session.get("user_id")
        if not user_id:
            return False

        async with self._session_factory() as db:
            res = await db.execute(
                select(User.id).where(
                    User.id == int(user_id),
                    User.is_active.is_(True),
                    User.is_superuser.is_(True),
                )
            )
            return res.scalar_one_or_none() is not None
