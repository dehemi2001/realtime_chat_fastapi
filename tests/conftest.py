import io
import re
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.database import build_engine, get_db
from app.main import create_app
from app.services.ws_manager import ws_manager

CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')
CSRF_HEADER_RE = re.compile(r'"x-csrftoken":\s*"([^"]+)"')


def extract_csrf(html: str) -> str:
    match = CSRF_RE.search(html) or CSRF_HEADER_RE.search(html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


def make_test_png() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (16, 16), color=(73, 109, 137))
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "MEDIA_DIR", media_dir)
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", "")
    monkeypatch.setattr(settings, "TURNSTILE_SITE_KEY", "")
    monkeypatch.setattr(settings, "EMAIL_ADDRESS", "")
    monkeypatch.setattr(settings, "EMAIL_HOST_PASSWORD", "")

    db_file = tmp_path / "test.sqlite3"
    test_engine = build_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    test_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    ws_manager.reset()
    app = create_app(db_engine=test_engine, session_factory=test_session_factory)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    yield {
        "app": app,
        "engine": test_engine,
        "session_factory": test_session_factory,
        "media_dir": media_dir,
    }

    ws_manager.reset()


@pytest.fixture()
def client(test_env):
    with TestClient(test_env["app"]) as c:
        yield c


def signup_user(
    client: TestClient,
    username: str,
    email: str,
    password: str = "StrongPass123!",
) -> None:
    page = client.get("/accounts/signup/")
    assert page.status_code == 200
    csrf = extract_csrf(page.text)
    resp = client.post(
        "/accounts/signup/",
        data={
            "csrf_token": csrf,
            "email": email,
            "username": username,
            "password1": password,
            "password2": password,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303, f"Signup failed: {resp.text}"
