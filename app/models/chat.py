from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import shortuuid
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.user import User

chat_group_members = Table(
    "chat_group_members",
    Base.metadata,
    Column("group_id", Integer, ForeignKey("chat_groups.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)


class ChatGroup(Base):
    __tablename__ = "chat_groups"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    group_name: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        index=True,
        nullable=False,
        default=shortuuid.uuid,
    )
    groupchat_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    admin_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    admin: Mapped[User | None] = relationship(
        "User",
        back_populates="admin_groups",
        foreign_keys=[admin_id],
    )
    members: Mapped[list[User]] = relationship(
        "User",
        secondary=chat_group_members,
        back_populates="chat_groups",
    )
    chat_messages: Mapped[list[GroupMessage]] = relationship(
        "GroupMessage",
        back_populates="group",
        cascade="all, delete-orphan",
        order_by="desc(GroupMessage.created)",
    )

    def __str__(self) -> str:
        return self.groupchat_name or self.group_name

    def __repr__(self) -> str:
        return f"<ChatGroup id={self.id} group_name={self.group_name!r}>"


class GroupMessage(Base):
    __tablename__ = "group_messages"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("chat_groups.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    author_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    body: Mapped[str | None] = mapped_column(String(300), nullable=True)
    file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
        nullable=False,
    )

    group: Mapped[ChatGroup] = relationship("ChatGroup", back_populates="chat_messages")
    author: Mapped[User] = relationship("User", back_populates="messages")

    @property
    def filename(self) -> str | None:
        if self.file:
            return os.path.basename(self.file)
        return None

    @property
    def file_url(self) -> str | None:
        if self.file:
            return f"/media/{self.file}"
        return None

    @property
    def is_image(self) -> bool:
        name = self.filename
        if not name:
            return False
        return name.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp"))

    def __str__(self) -> str:
        author_name = self.author.username if self.author else f"user#{self.author_id}"
        if self.body:
            return f"{author_name}: {self.body}"
        if self.file:
            return f"{author_name}: {self.filename}"
        return f"{author_name}: (empty)"

    def __repr__(self) -> str:
        return f"<GroupMessage id={self.id} group_id={self.group_id} author_id={self.author_id}>"
