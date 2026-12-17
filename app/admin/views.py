from typing import Any

from sqladmin import ModelView
from starlette.requests import Request

from app.core.security import hash_password
from app.models.chat import ChatGroup, GroupMessage
from app.models.user import User


class UserAdmin(ModelView, model=User):
    name = "User"
    name_plural = "Users"
    icon = "fa-solid fa-user"

    column_list = [
        User.id,
        User.username,
        User.email,
        User.displayname,
        User.email_verified,
        User.is_active,
        User.is_superuser,
        User.date_joined,
    ]
    column_details_exclude_list = [User.hashed_password]
    column_searchable_list = [User.username, User.email, User.displayname]
    column_sortable_list = [User.id, User.username, User.email, User.date_joined]
    form_excluded_columns = [User.messages, User.admin_groups, User.chat_groups]

    async def on_model_change(
        self,
        data: dict[str, Any],
        model: Any,
        is_created: bool,
        request: Request,
    ) -> None:
        raw_password = data.get("hashed_password")
        if isinstance(raw_password, str) and raw_password and not raw_password.startswith("$argon2"):
            data["hashed_password"] = hash_password(raw_password)


class ChatGroupAdmin(ModelView, model=ChatGroup):
    name = "Chat Group"
    name_plural = "Chat Groups"
    icon = "fa-solid fa-comments"

    column_list = [
        ChatGroup.id,
        ChatGroup.group_name,
        ChatGroup.groupchat_name,
        ChatGroup.is_private,
        ChatGroup.admin,
    ]
    column_searchable_list = [ChatGroup.group_name, ChatGroup.groupchat_name]
    column_sortable_list = [ChatGroup.id, ChatGroup.group_name, ChatGroup.is_private]
    form_excluded_columns = [ChatGroup.chat_messages]


class GroupMessageAdmin(ModelView, model=GroupMessage):
    name = "Group Message"
    name_plural = "Group Messages"
    icon = "fa-solid fa-message"

    column_list = [
        GroupMessage.id,
        GroupMessage.group,
        GroupMessage.author,
        GroupMessage.body,
        GroupMessage.file,
        GroupMessage.created,
    ]
    column_searchable_list = [GroupMessage.body]
    column_sortable_list = [GroupMessage.id, GroupMessage.created]
    column_default_sort = (GroupMessage.created, True)
