import asyncio

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import generate_email_token
from app.models.user import User
from tests.conftest import extract_csrf, signup_user


def test_signup_login_logout_flow(client: TestClient, test_env):
    # Signup
    signup_user(client, "AliceUser", "Alice@Example.com", "SuperSecret99!")

    # Should be logged in and able to open profile
    profile = client.get("/profile/")
    assert profile.status_code == 200
    assert "@aliceuser" in profile.text

    # Logout
    logout_page = client.get("/accounts/logout/")
    assert logout_page.status_code == 200
    csrf = extract_csrf(logout_page.text)
    r = client.post("/accounts/logout/", data={"csrf_token": csrf}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/accounts/login/"

    # Login by email
    login_page = client.get("/accounts/login/")
    csrf = extract_csrf(login_page.text)
    r = client.post(
        "/accounts/login/",
        data={"csrf_token": csrf, "login": "alice@example.com", "password": "SuperSecret99!"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/"

    # Login wrong password on fresh client
    with TestClient(test_env["app"]) as c2:
        lp = c2.get("/accounts/login/")
        csrf2 = extract_csrf(lp.text)
        bad = c2.post(
            "/accounts/login/",
            data={"csrf_token": csrf2, "login": "aliceuser", "password": "WrongPassword!"},
        )
        assert bad.status_code == 400
        assert "not correct" in bad.text


def test_signup_validation_and_csrf_protection(client: TestClient):
    page = client.get("/accounts/signup/")
    csrf = extract_csrf(page.text)

    # Mismatched passwords
    r = client.post(
        "/accounts/signup/",
        data={
            "csrf_token": csrf,
            "email": "bob@example.com",
            "username": "bob",
            "password1": "ValidPass123!",
            "password2": "DifferentPass123!",
        },
    )
    assert r.status_code == 400
    assert "did not match" in r.text

    # Missing CSRF rejected
    r_csrf = client.post(
        "/accounts/signup/",
        data={
            "csrf_token": "bad-token",
            "email": "bob@example.com",
            "username": "bob",
            "password1": "ValidPass123!",
            "password2": "ValidPass123!",
        },
    )
    assert r_csrf.status_code == 403


def test_email_confirmation_token(client: TestClient, test_env):
    signup_user(client, "verifyme", "verifyme@example.com")

    async def get_user() -> User:
        async with test_env["session_factory"]() as db:
            res = await db.execute(select(User).where(User.username == "verifyme"))
            return res.scalar_one()

    user = asyncio.run(get_user())
    assert user.email_verified is False

    # Invalid token does not verify
    bad = client.get("/accounts/confirm-email/not-a-valid-token", follow_redirects=False)
    assert bad.status_code == 303
    assert asyncio.run(get_user()).email_verified is False

    # Valid token verifies email
    token = generate_email_token(user.id, user.email)
    ok = client.get(f"/accounts/confirm-email/{token}", follow_redirects=False)
    assert ok.status_code == 303
    assert asyncio.run(get_user()).email_verified is True
