from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import WebSocket
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.templates import render_partial
from app.models.chat import ChatGroup, GroupMessage
from app.models.user import User


class ChatConnectionManager:
    """In-memory async WebSocket manager for chatrooms and global online presence."""

    def __init__(self) -> None:
        # room_name -> {websocket: user_id}
        self._rooms: dict[str, dict[WebSocket, int]] = defaultdict(dict)
        # websocket -> user_id
        self._online: dict[WebSocket, int] = {}

    def connect_room(self, room_name: str, websocket: WebSocket, user_id: int) -> None:
        self._rooms[room_name][websocket] = user_id

    def disconnect_room(self, room_name: str, websocket: WebSocket) -> None:
        room = self._rooms.get(room_name)
        if not room:
            return
        room.pop(websocket, None)
        if not room:
            self._rooms.pop(room_name, None)

    def get_room_online_user_ids(self, room_name: str) -> set[int]:
        room = self._rooms.get(room_name)
        return set(room.values()) if room else set()

    def connect_online(self, websocket: WebSocket, user_id: int) -> None:
        self._online[websocket] = user_id

    def disconnect_online(self, websocket: WebSocket) -> None:
        self._online.pop(websocket, None)

    def get_global_online_user_ids(self) -> set[int]:
        return set(self._online.values())

    async def _send_text_safe(self, websocket: WebSocket, payload: str) -> bool:
        try:
            await websocket.send_text(payload)
            return True
        except Exception:
            return False

    async def broadcast_message(
        self,
        room_name: str,
        message: GroupMessage,
        chat_group: ChatGroup,
    ) -> None:
        connections = list(self._rooms.get(room_name, {}).items())
        if not connections:
            return

        online_user_ids = self.get_room_online_user_ids(room_name)
        dead: list[WebSocket] = []

        for ws, recipient_user_id in connections:
            html = render_partial(
                "chat/partials/chat_message_p.html",
                {
                    "message": message,
                    "current_user_id": recipient_user_id,
                    "chat_group": chat_group,
                    "online_user_ids": online_user_ids,
                },
            )
            ok = await self._send_text_safe(ws, html)
            if not ok:
                dead.append(ws)

        for ws in dead:
            self.disconnect_room(room_name, ws)

    async def broadcast_room_presence(
        self,
        room_name: str,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        connections = list(self._rooms.get(room_name, {}).items())
        if not connections:
            return

        async with session_factory() as db:
            group_res = await db.execute(
                select(ChatGroup)
                .options(selectinload(ChatGroup.members))
                .where(ChatGroup.group_name == room_name)
            )
            chat_group = group_res.scalar_one_or_none()
            if chat_group is None:
                return

            msgs_res = await db.execute(
                select(GroupMessage)
                .options(selectinload(GroupMessage.author))
                .where(GroupMessage.group_id == chat_group.id)
                .order_by(desc(GroupMessage.created))
                .limit(30)
            )
            recent_messages = list(msgs_res.scalars().all())
            authors_by_id: dict[int, User] = {}
            for msg in recent_messages:
                if msg.author is not None:
                    authors_by_id[msg.author.id] = msg.author
            recent_authors = list(authors_by_id.values())

        online_user_ids = self.get_room_online_user_ids(room_name)
        dead: list[WebSocket] = []

        for ws, recipient_user_id in connections:
            other_online_count = len(online_user_ids - {recipient_user_id})
            html = render_partial(
                "chat/partials/online_count.html",
                {
                    "online_count": other_online_count,
                    "chat_group": chat_group,
                    "users": recent_authors,
                    "online_user_ids": online_user_ids,
                },
            )
            ok = await self._send_text_safe(ws, html)
            if not ok:
                dead.append(ws)

        for ws in dead:
            self.disconnect_room(room_name, ws)

    async def broadcast_global_online_status(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        connections = list(self._online.items())
        if not connections:
            return

        global_online_ids = self.get_global_online_user_ids()
        public_online_ids = self.get_room_online_user_ids("public-chat")

        unique_user_ids = {uid for _, uid in connections}
        users_by_id: dict[int, User] = {}
        async with session_factory() as db:
            res = await db.execute(
                select(User)
                .options(selectinload(User.chat_groups))
                .where(User.id.in_(unique_user_ids))
            )
            for u in res.scalars().all():
                users_by_id[u.id] = u

        dead: list[WebSocket] = []
        for ws, uid in connections:
            user = users_by_id.get(uid)
            if user is None:
                continue

            other_global_count = len(global_online_ids - {uid})
            public_chat_online = bool(public_online_ids - {uid})

            online_chat_names: set[str] = set()
            for chat in user.chat_groups:
                room_online = self.get_room_online_user_ids(chat.group_name)
                if room_online - {uid}:
                    online_chat_names.add(chat.group_name)

            online_in_chats = public_chat_online or bool(online_chat_names)

            html = render_partial(
                "chat/partials/online_status.html",
                {
                    "online_users_count": other_global_count,
                    "online_in_chats": online_in_chats,
                    "public_chat_online": public_chat_online,
                    "online_chat_names": online_chat_names,
                    "user": user,
                },
            )
            ok = await self._send_text_safe(ws, html)
            if not ok:
                dead.append(ws)

        for ws in dead:
            self.disconnect_online(ws)

    def reset(self) -> None:
        """Clear all tracked connections (useful in tests)."""
        self._rooms.clear()
        self._online.clear()


ws_manager = ChatConnectionManager()
