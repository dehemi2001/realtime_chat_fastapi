import asyncio
import json

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.chat import ChatGroup, GroupMessage
from app.models.user import User
from tests.conftest import extract_csrf, make_test_png, signup_user


def test_public_chat_websockets_and_online_status(test_env):
    app = test_env["app"]

    # Sign up Alice and Bob using a single TestClient so all WebSockets share one event loop
    with TestClient(app) as client:
        signup_user(client, "alice", "alice@example.com")
        alice_cookie = client.cookies.get("session")
        assert alice_cookie
        assert client.get("/").status_code == 200

        client.cookies.clear()
        signup_user(client, "bob", "bob@example.com")
        bob_cookie = client.cookies.get("session")
        assert bob_cookie
        assert client.get("/").status_code == 200

        alice_headers = {"cookie": f"session={alice_cookie}"}
        bob_headers = {"cookie": f"session={bob_cookie}"}

        with (
            client.websocket_connect("/ws/online-status/", headers=alice_headers) as os1,
            client.websocket_connect("/ws/chatroom/public-chat", headers=alice_headers) as ws1,
        ):
            # Initial status messages for Alice alone
            _ = os1.receive_text()
            initial_count_html = ws1.receive_text()
            assert "online-count" in initial_count_html
            # Drain global online update triggered by Alice joining room
            _ = os1.receive_text()

            with (
                client.websocket_connect("/ws/online-status/", headers=bob_headers) as os2,
                client.websocket_connect("/ws/chatroom/public-chat", headers=bob_headers) as ws2,
            ):
                # Alice receives updated global online status showing 1 online
                status_for_alice = os1.receive_text()
                assert "1 online" in status_for_alice

                # Drain Bob online status & room presence broadcasts
                status_for_bob = os2.receive_text()
                assert "1 online" in status_for_bob

                presence_alice = ws1.receive_text()
                presence_bob = ws2.receive_text()
                assert "1" in presence_alice
                assert "1" in presence_bob

                # Alice sends a chat message
                ws1.send_text(json.dumps({"body": "Hello Bob!"}))

                msg_for_alice = ws1.receive_text()
                msg_for_bob = ws2.receive_text()

                assert "Hello Bob!" in msg_for_alice
                assert "bg-green-200" in msg_for_alice  # Sender sees green bubble

                assert "Hello Bob!" in msg_for_bob
                assert "bg-white" in msg_for_bob  # Receiver sees white bubble

                # File upload by Alice broadcasts over WebSocket too
                client.cookies.clear()
                client.cookies.set("session", alice_cookie)
                page = client.get("/")
                csrf = extract_csrf(page.text)
                up = client.post(
                    "/chat/fileupload/public-chat",
                    data={"csrf_token": csrf},
                    files={"file": ("photo.png", make_test_png(), "image/png")},
                )
                assert up.status_code == 204

                file_msg_alice = ws1.receive_text()
                file_msg_bob = ws2.receive_text()
                assert "<img" in file_msg_alice and "/media/files/" in file_msg_alice
                assert "<img" in file_msg_bob and "/media/files/" in file_msg_bob

    # Verify messages persisted in DB
    async def count_msgs() -> int:
        async with test_env["session_factory"]() as db:
            res = await db.execute(select(GroupMessage))
            return len(res.scalars().all())

    assert asyncio.run(count_msgs()) == 2


def test_private_dm_and_group_chat_lifecycle(test_env):
    app = test_env["app"]
    with TestClient(app) as c1, TestClient(app) as c2, TestClient(app) as c3:
        signup_user(c1, "alice", "alice@example.com")
        signup_user(c2, "bob", "bob@example.com")
        signup_user(c3, "eve", "eve@example.com")

        # Private DM between alice and bob
        dm_resp = c1.get("/chat/bob/", follow_redirects=False)
        assert dm_resp.status_code == 303
        dm_url = dm_resp.headers["location"]
        assert dm_url.startswith("/chat/room/")

        # Re-opening returns the same DM room
        dm_resp2 = c2.get("/chat/alice/", follow_redirects=False)
        assert dm_resp2.headers["location"] == dm_url

        # Eve cannot access Alice & Bob's private DM
        assert c3.get(dm_url).status_code == 404

        # Alice creates a named group chat
        new_gc_page = c1.get("/chat/new_groupchat/")
        csrf = extract_csrf(new_gc_page.text)
        gc_resp = c1.post(
            "/chat/new_groupchat/",
            data={"csrf_token": csrf, "groupchat_name": "Python Devs"},
            follow_redirects=False,
        )
        assert gc_resp.status_code == 303
        gc_url = gc_resp.headers["location"]
        gc_name = gc_url.rsplit("/", 1)[-1]

        # Unverified Bob cannot join group chat -> redirected to settings
        bob_join = c2.get(gc_url, follow_redirects=False)
        assert bob_join.status_code == 303
        assert bob_join.headers["location"] == "/profile/settings/"

        # Verify Bob's email -> Bob can join group chat
        async def verify_bob() -> None:
            async with test_env["session_factory"]() as db:
                res = await db.execute(select(User).where(User.username == "bob"))
                bob = res.scalar_one()
                bob.email_verified = True
                await db.commit()

        asyncio.run(verify_bob())
        bob_join_ok = c2.get(gc_url)
        assert bob_join_ok.status_code == 200
        assert "Python Devs" in bob_join_ok.text

        # Non-admin Bob cannot edit or delete group chat
        assert c2.get(f"/chat/edit/{gc_name}").status_code == 404
        assert c2.get(f"/chat/delete/{gc_name}").status_code == 404

        # Admin Alice renames group chat and removes Bob
        async def get_bob_id() -> int:
            async with test_env["session_factory"]() as db:
                res = await db.execute(select(User).where(User.username == "bob"))
                return res.scalar_one().id

        bob_id = asyncio.run(get_bob_id())
        edit_page = c1.get(f"/chat/edit/{gc_name}")
        edit_csrf = extract_csrf(edit_page.text)
        edit_resp = c1.post(
            f"/chat/edit/{gc_name}",
            data={
                "csrf_token": edit_csrf,
                "groupchat_name": "FastAPI Devs",
                "remove_members": [str(bob_id)],
            },
            follow_redirects=False,
        )
        assert edit_resp.status_code == 303
        assert "FastAPI Devs" in c1.get(gc_url).text

        # Admin Alice deletes the group chat
        del_page = c1.get(f"/chat/delete/{gc_name}")
        del_csrf = extract_csrf(del_page.text)
        del_resp = c1.post(
            f"/chat/delete/{gc_name}",
            data={"csrf_token": del_csrf},
            follow_redirects=False,
        )
        assert del_resp.status_code == 303

        async def group_exists() -> bool:
            async with test_env["session_factory"]() as db:
                res = await db.execute(select(ChatGroup).where(ChatGroup.group_name == gc_name))
                return res.scalar_one_or_none() is not None

        assert asyncio.run(group_exists()) is False
