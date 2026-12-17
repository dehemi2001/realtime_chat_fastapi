import asyncio

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.user import User
from tests.conftest import extract_csrf, make_test_png, signup_user


def test_profile_edit_avatar_upload_and_cleanup(client: TestClient, test_env):
    signup_user(client, "charlie", "charlie@example.com")

    edit_page = client.get("/profile/edit/")
    assert edit_page.status_code == 200
    csrf = extract_csrf(edit_page.text)

    # Upload first avatar
    r1 = client.post(
        "/profile/edit/",
        data={"csrf_token": csrf, "displayname": "Charlie B", "info": "Hello\nWorld"},
        files={"image": ("pic1.png", make_test_png(), "image/png")},
        follow_redirects=False,
    )
    assert r1.status_code == 303

    async def get_charlie() -> User:
        async with test_env["session_factory"]() as db:
            res = await db.execute(select(User).where(User.username == "charlie"))
            return res.scalar_one()

    u1 = asyncio.run(get_charlie())
    assert u1.displayname == "Charlie B"
    assert u1.image is not None
    first_avatar_path = test_env["media_dir"] / u1.image
    assert first_avatar_path.is_file()

    # Upload second avatar -> first avatar should be cleaned up
    edit_page2 = client.get("/profile/edit/")
    csrf2 = extract_csrf(edit_page2.text)
    r2 = client.post(
        "/profile/edit/",
        data={"csrf_token": csrf2, "displayname": "Charlie B", "info": "Updated"},
        files={"image": ("pic2.png", make_test_png(), "image/png")},
        follow_redirects=False,
    )
    assert r2.status_code == 303

    u2 = asyncio.run(get_charlie())
    assert u2.image is not None and u2.image != u1.image
    assert not first_avatar_path.exists()
    assert (test_env["media_dir"] / u2.image).is_file()

    # Invalid image rejected
    edit_page3 = client.get("/profile/edit/")
    csrf3 = extract_csrf(edit_page3.text)
    bad = client.post(
        "/profile/edit/",
        data={"csrf_token": csrf3, "displayname": "Charlie B", "info": "Bad img"},
        files={"image": ("fake.png", b"not-an-image", "image/png")},
    )
    assert bad.status_code == 400
    assert "valid image" in bad.text


def test_email_change_htmx_and_account_delete(client: TestClient, test_env):
    signup_user(client, "diana", "diana@example.com")

    # HTMX inline email form
    htmx_form = client.get("/profile/emailchange/", headers={"HX-Request": "true"})
    assert htmx_form.status_code == 200
    assert 'action="/profile/emailchange/"' in htmx_form.text

    csrf = extract_csrf(htmx_form.text)
    r = client.post(
        "/profile/emailchange/",
        data={"csrf_token": csrf, "email": "diana.new@example.com"},
        follow_redirects=False,
    )
    assert r.status_code == 303

    settings_page = client.get("/profile/settings/")
    assert "diana.new@example.com" in settings_page.text
    assert "Not verified" in settings_page.text

    # Own profile does not show "Chat with me"
    own = client.get("/profile/")
    assert "Chat with me" not in own.text

    # Delete account
    del_page = client.get("/profile/delete/")
    del_csrf = extract_csrf(del_page.text)
    del_resp = client.post("/profile/delete/", data={"csrf_token": del_csrf}, follow_redirects=False)
    assert del_resp.status_code == 303

    # User should no longer exist
    async def exists() -> bool:
        async with test_env["session_factory"]() as db:
            res = await db.execute(select(User).where(User.username == "diana"))
            return res.scalar_one_or_none() is not None

    assert asyncio.run(exists()) is False
