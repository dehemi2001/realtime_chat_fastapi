import json

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import RedirectResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import is_htmx, load_user_by_id, require_csrf, require_user
from app.core.flash import add_flash
from app.core.storage import UploadValidationError, delete_media_file, save_upload_file
from app.core.templates import render
from app.database import AsyncSessionLocal, get_db
from app.models.chat import ChatGroup, GroupMessage
from app.models.user import User
from app.services.ws_manager import ws_manager

router = APIRouter(tags=["chat"])


async def _get_chat_group_or_404(db: AsyncSession, chatroom_name: str) -> ChatGroup:
    result = await db.execute(
        select(ChatGroup)
        .options(selectinload(ChatGroup.members), selectinload(ChatGroup.admin))
        .where(ChatGroup.group_name == chatroom_name)
    )
    chat_group = result.scalar_one_or_none()
    if chat_group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatroom not found")
    return chat_group


async def _get_recent_messages(db: AsyncSession, group_id: int, limit: int = 30) -> list[GroupMessage]:
    result = await db.execute(
        select(GroupMessage)
        .options(selectinload(GroupMessage.author))
        .where(GroupMessage.group_id == group_id)
        .order_by(desc(GroupMessage.created))
        .limit(limit)
    )
    messages = list(result.scalars().all())
    messages.reverse()
    return messages


def _get_session_factory(websocket: WebSocket):
    return getattr(websocket.app.state, "session_factory", AsyncSessionLocal)


@router.get("/")
@router.get("/chat/room/{chatroom_name}")
async def chat_view(
    request: Request,
    chatroom_name: str = "public-chat",
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    member_ids = {m.id for m in chat_group.members}

    other_user: User | None = None
    if chat_group.is_private:
        if user.id not in member_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatroom not found")
        for member in chat_group.members:
            if member.id != user.id:
                other_user = member
                break

    if chat_group.groupchat_name:
        if user.id not in member_ids:
            if user.email_verified:
                chat_group.members.append(user)
                await db.commit()
                await db.refresh(chat_group, attribute_names=["members"])
            else:
                add_flash(request, "You need to verify your email to join the chat!", "warning")
                return RedirectResponse(url="/profile/settings/", status_code=status.HTTP_303_SEE_OTHER)

    chat_messages = await _get_recent_messages(db, chat_group.id, limit=30)
    online_user_ids = ws_manager.get_room_online_user_ids(chatroom_name)

    return render(
        request,
        "chat/chat.html",
        {
            "chat_messages": chat_messages,
            "other_user": other_user,
            "chatroom_name": chatroom_name,
            "chat_group": chat_group,
            "online_user_ids": online_user_ids,
            "current_user_id": user.id,
        },
        user=user,
    )


@router.post("/")
@router.post("/chat/room/{chatroom_name}")
async def chat_send_htmx(
    request: Request,
    chatroom_name: str = "public-chat",
    body: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    member_ids = {m.id for m in chat_group.members}

    if chat_group.is_private and user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatroom not found")

    cleaned = body.strip()
    if cleaned:
        message = GroupMessage(
            body=cleaned[:300],
            author_id=user.id,
            group_id=chat_group.id,
        )
        db.add(message)
        await db.commit()
        await db.refresh(message, attribute_names=["author"])

        if is_htmx(request):
            return render(
                request,
                "chat/partials/chat_message_p.html",
                {
                    "message": message,
                    "current_user_id": user.id,
                    "chat_group": chat_group,
                    "online_user_ids": ws_manager.get_room_online_user_ids(chatroom_name),
                },
                user=user,
                pop_messages=False,
            )

    target = "/" if chatroom_name == "public-chat" else f"/chat/room/{chatroom_name}"
    return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/chat/new_groupchat/")
async def create_groupchat_page(
    request: Request,
    user: User = Depends(require_user),
):
    return render(
        request,
        "chat/create_groupchat.html",
        {"groupchat_name": "", "errors": []},
        user=user,
    )


@router.post("/chat/new_groupchat/")
async def create_groupchat_submit(
    request: Request,
    groupchat_name: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    cleaned = groupchat_name.strip()
    if not cleaned:
        return render(
            request,
            "chat/create_groupchat.html",
            {"groupchat_name": groupchat_name, "errors": ["Please enter a group chat name."]},
            status_code=status.HTTP_400_BAD_REQUEST,
            user=user,
        )

    new_group = ChatGroup(
        groupchat_name=cleaned[:128],
        admin_id=user.id,
        is_private=False,
    )
    new_group.members.append(user)
    db.add(new_group)
    await db.commit()
    await db.refresh(new_group)

    return RedirectResponse(
        url=f"/chat/room/{new_group.group_name}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/chat/{username}/")
@router.get("/chat/{username}")
async def get_or_create_private_chatroom(
    username: str,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    target_username = username.strip().lower()
    if user.username == target_username:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)

    res = await db.execute(select(User).where(User.username == target_username))
    other_user = res.scalar_one_or_none()
    if other_user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Search existing private chats shared between both users
    existing_res = await db.execute(
        select(ChatGroup)
        .options(selectinload(ChatGroup.members))
        .where(ChatGroup.is_private.is_(True), ChatGroup.members.any(User.id == user.id))
    )
    for chatroom in existing_res.scalars().all():
        if any(m.id == other_user.id for m in chatroom.members):
            return RedirectResponse(
                url=f"/chat/room/{chatroom.group_name}",
                status_code=status.HTTP_303_SEE_OTHER,
            )

    chatroom = ChatGroup(is_private=True)
    chatroom.members.extend([user, other_user])
    db.add(chatroom)
    await db.commit()
    await db.refresh(chatroom)

    return RedirectResponse(
        url=f"/chat/room/{chatroom.group_name}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/chat/edit/{chatroom_name}")
async def chatroom_edit_page(
    chatroom_name: str,
    request: Request,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if chat_group.admin_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    return render(
        request,
        "chat/chatroom_edit.html",
        {"chat_group": chat_group, "errors": []},
        user=user,
    )


@router.post("/chat/edit/{chatroom_name}")
async def chatroom_edit_submit(
    chatroom_name: str,
    request: Request,
    groupchat_name: str = Form(""),
    remove_members: list[int] = Form(default=[]),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if chat_group.admin_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    cleaned = groupchat_name.strip()
    if not cleaned:
        return render(
            request,
            "chat/chatroom_edit.html",
            {"chat_group": chat_group, "errors": ["Group chat name cannot be empty."]},
            status_code=status.HTTP_400_BAD_REQUEST,
            user=user,
        )

    chat_group.groupchat_name = cleaned[:128]
    remove_ids = {int(mid) for mid in remove_members if int(mid) != chat_group.admin_id}
    if remove_ids:
        chat_group.members = [m for m in chat_group.members if m.id not in remove_ids]

    await db.commit()
    return RedirectResponse(
        url=f"/chat/room/{chatroom_name}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/chat/delete/{chatroom_name}")
async def chatroom_delete_page(
    chatroom_name: str,
    request: Request,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if chat_group.admin_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    return render(
        request,
        "chat/chatroom_delete.html",
        {
            "chat_group": chat_group,
            "cancel_url": request.headers.get("referer") or f"/chat/edit/{chatroom_name}",
        },
        user=user,
    )


@router.post("/chat/delete/{chatroom_name}")
async def chatroom_delete_submit(
    chatroom_name: str,
    request: Request,
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if chat_group.admin_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    files_res = await db.execute(
        select(GroupMessage.file).where(
            GroupMessage.group_id == chat_group.id,
            GroupMessage.file.is_not(None),
        )
    )
    files_to_delete = [row[0] for row in files_res.all() if row[0]]

    await db.delete(chat_group)
    await db.commit()

    for rel_path in files_to_delete:
        delete_media_file(rel_path)

    add_flash(request, "Chatroom deleted", "success")
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/chat/leave/{chatroom_name}")
async def chatroom_leave_page(
    chatroom_name: str,
    request: Request,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if not any(m.id == user.id for m in chat_group.members):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    return render(
        request,
        "chat/chatroom_leave.html",
        {"chat_group": chat_group},
        user=user,
    )


@router.post("/chat/leave/{chatroom_name}")
async def chatroom_leave_submit(
    chatroom_name: str,
    request: Request,
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    if not any(m.id == user.id for m in chat_group.members):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    chat_group.members = [m for m in chat_group.members if m.id != user.id]
    await db.commit()

    add_flash(request, "You left the Chat", "success")
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/chat/fileupload/{chatroom_name}")
async def chat_file_upload(
    chatroom_name: str,
    request: Request,
    file: UploadFile = File(...),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    chat_group = await _get_chat_group_or_404(db, chatroom_name)
    member_ids = {m.id for m in chat_group.members}

    if (chat_group.is_private or chat_group.groupchat_name) and user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chatroom not found")

    if not file.filename:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    try:
        rel_path = await save_upload_file(file, "files", images_only=False)
    except UploadValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    message = GroupMessage(
        file=rel_path,
        author_id=user.id,
        group_id=chat_group.id,
    )
    db.add(message)
    await db.commit()
    await db.refresh(message, attribute_names=["author"])

    await ws_manager.broadcast_message(chatroom_name, message, chat_group)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.websocket("/ws/chatroom/{chatroom_name}")
async def chatroom_websocket(websocket: WebSocket, chatroom_name: str):
    user_id = websocket.session.get("user_id")
    if not user_id:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    session_factory = _get_session_factory(websocket)
    async with session_factory() as db:
        user = await load_user_by_id(db, int(user_id))
        if user is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        group_res = await db.execute(
            select(ChatGroup)
            .options(selectinload(ChatGroup.members))
            .where(ChatGroup.group_name == chatroom_name)
        )
        chat_group = group_res.scalar_one_or_none()
        if chat_group is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        member_ids = {m.id for m in chat_group.members}
        if (chat_group.is_private or chat_group.groupchat_name) and user.id not in member_ids:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        chat_group_id = chat_group.id

    await websocket.accept()
    ws_manager.connect_room(chatroom_name, websocket, int(user_id))
    await ws_manager.broadcast_room_presence(chatroom_name, session_factory)
    await ws_manager.broadcast_global_online_status(session_factory)

    try:
        while True:
            raw_data = await websocket.receive_text()
            try:
                payload = json.loads(raw_data)
            except json.JSONDecodeError:
                continue

            body = str(payload.get("body", "")).strip()
            if not body:
                continue

            async with session_factory() as db:
                msg = GroupMessage(
                    body=body[:300],
                    author_id=int(user_id),
                    group_id=chat_group_id,
                )
                db.add(msg)
                await db.commit()

                msg_res = await db.execute(
                    select(GroupMessage)
                    .options(selectinload(GroupMessage.author))
                    .where(GroupMessage.id == msg.id)
                )
                loaded_msg = msg_res.scalar_one()

                grp_res = await db.execute(
                    select(ChatGroup)
                    .options(selectinload(ChatGroup.members))
                    .where(ChatGroup.id == chat_group_id)
                )
                loaded_group = grp_res.scalar_one()

            await ws_manager.broadcast_message(chatroom_name, loaded_msg, loaded_group)
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect_room(chatroom_name, websocket)
        await ws_manager.broadcast_room_presence(chatroom_name, session_factory)
        await ws_manager.broadcast_global_online_status(session_factory)


@router.websocket("/ws/online-status/")
async def online_status_websocket(websocket: WebSocket):
    user_id = websocket.session.get("user_id")
    if not user_id:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    session_factory = _get_session_factory(websocket)
    async with session_factory() as db:
        user = await load_user_by_id(db, int(user_id))
        if user is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

    await websocket.accept()
    ws_manager.connect_online(websocket, int(user_id))
    await ws_manager.broadcast_global_online_status(session_factory)

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect_online(websocket)
        await ws_manager.broadcast_global_online_status(session_factory)
