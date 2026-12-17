import asyncio

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.models.user import User
from tests.conftest import signup_user


def test_admin_panel_access_control(test_env):
    app = test_env["app"]

    async def create_admin() -> None:
        async with test_env["session_factory"]() as db:
            db.add(
                User(
                    username="superadmin",
                    email="admin@example.com",
                    hashed_password=hash_password("AdminPass123!"),
                    is_superuser=True,
                    is_active=True,
                    email_verified=True,
                )
            )
            await db.commit()

    with TestClient(app) as c:
        asyncio.run(create_admin())

        # Unauthenticated redirects to /admin/login
        r_unauth = c.get("/admin/", follow_redirects=False)
        assert r_unauth.status_code in (302, 303)
        assert "/admin/login" in r_unauth.headers["location"]

        # Regular user cannot log in to admin
        signup_user(c, "normaluser", "normal@example.com", "StrongPass123!")
        r_normal = c.post(
            "/admin/login",
            data={"username": "normaluser", "password": "StrongPass123!"},
            follow_redirects=False,
        )
        assert r_normal.status_code == 400 or "/admin/login" in r_normal.headers.get("location", "")

    # Superuser can log in and browse admin views
    with TestClient(app) as admin_client:
        login_resp = admin_client.post(
            "/admin/login",
            data={"username": "superadmin", "password": "AdminPass123!"},
            follow_redirects=False,
        )
        assert login_resp.status_code in (302, 303)

        assert admin_client.get("/admin/").status_code == 200
        assert admin_client.get("/admin/user/list").status_code == 200
        assert admin_client.get("/admin/chat-group/list").status_code == 200
        assert admin_client.get("/admin/group-message/list").status_code == 200
