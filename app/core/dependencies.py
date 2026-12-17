from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import check_csrf_token
from app.database import get_db
from app.models.chat import ChatGroup
from app.models.user import User


class LoginRequiredRedirect(Exception):
    def __init__(self, next_url: str = "/") -> None:
        self.next_url = next_url


def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request", "").lower() == "true"


async def load_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    stmt = (
        select(User)
        .options(selectinload(User.chat_groups).selectinload(ChatGroup.members))
        .where(User.id == user_id, User.is_active.is_(True))
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        request.state.user = None
        return None
    user = await load_user_by_id(db, int(user_id))
    if user is None:
        request.session.pop("user_id", None)
    request.state.user = user
    return user


async def require_user(
    request: Request,
    user: User | None = Depends(get_current_user),
) -> User:
    if user is None:
        next_url = request.url.path
        if request.url.query:
            next_url = f"{next_url}?{request.url.query}"
        raise LoginRequiredRedirect(next_url=next_url)
    return user


def require_csrf(request: Request, submitted_token: str | None = None) -> None:
    if not check_csrf_token(request, submitted_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token missing or invalid.",
        )
