from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.database import Base

if TYPE_CHECKING:
    from app.models.chat import ChatGroup, GroupMessage


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(150), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    image: Mapped[str | None] = mapped_column(String(255), nullable=True)
    displayname: Mapped[str | None] = mapped_column(String(20), nullable=True)
    info: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    date_joined: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    chat_groups: Mapped[list[ChatGroup]] = relationship(
        "ChatGroup",
        secondary="chat_group_members",
        back_populates="members",
    )
    admin_groups: Mapped[list[ChatGroup]] = relationship(
        "ChatGroup",
        back_populates="admin",
        foreign_keys="ChatGroup.admin_id",
    )
    messages: Mapped[list[GroupMessage]] = relationship(
        "GroupMessage",
        back_populates="author",
        cascade="all, delete-orphan",
    )

    @validates("username")
    def _normalize_username(self, _key: str, value: str) -> str:
        return value.strip().lower()

    @validates("email")
    def _normalize_email(self, _key: str, value: str) -> str:
        return value.strip().lower()

    @property
    def name(self) -> str:
        return self.displayname or self.username

    @property
    def avatar(self) -> str:
        if self.image:
            return f"/media/{self.image}"
        return "/static/images/avatar.svg"

    def __str__(self) -> str:
        return self.username

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r}>"
