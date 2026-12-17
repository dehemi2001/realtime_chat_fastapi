import re
import secrets
from typing import Any

from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pwdlib import PasswordHash

from app.config import get_settings

password_hash = PasswordHash.recommended()

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.+-]{3,150}$")
EMAIL_TOKEN_SALT = "email-confirm-v1"
EMAIL_TOKEN_MAX_AGE = 60 * 60 * 24 * 3  # 3 days


def hash_password(plain_password: str) -> str:
    return password_hash.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def validate_username(username: str) -> str | None:
    cleaned = username.strip()
    if not cleaned:
        return "Username is required."
    if not USERNAME_RE.match(cleaned):
        return "Username must be 3-150 characters and contain only letters, numbers, and _.+-"
    return None


def validate_password(password: str, username: str = "", email: str = "") -> list[str]:
    errors: list[str] = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if password.isdigit():
        errors.append("Password cannot be entirely numeric.")
    lower_pw = password.lower()
    if username and len(username) >= 3 and username.lower() in lower_pw:
        errors.append("Password is too similar to the username.")
    if email:
        local_part = email.split("@", 1)[0].lower()
        if len(local_part) >= 3 and local_part in lower_pw:
            errors.append("Password is too similar to the email address.")
    return errors


def get_or_create_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def check_csrf_token(request: Request, submitted_token: str | None = None) -> bool:
    expected = request.session.get("csrf_token")
    provided = submitted_token or request.headers.get("x-csrftoken")
    if not expected or not provided:
        return False
    return secrets.compare_digest(expected, provided)


def _get_serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.SECRET_KEY)


def generate_email_token(user_id: int, email: str) -> str:
    serializer = _get_serializer()
    return serializer.dumps(
        {"uid": user_id, "email": email.strip().lower()},
        salt=EMAIL_TOKEN_SALT,
    )


def verify_email_token(token: str, max_age: int = EMAIL_TOKEN_MAX_AGE) -> dict[str, Any] | None:
    serializer = _get_serializer()
    try:
        data = serializer.loads(token, salt=EMAIL_TOKEN_SALT, max_age=max_age)
        if isinstance(data, dict) and "uid" in data and "email" in data:
            return data
        return None
    except (BadSignature, SignatureExpired):
        return None


def is_safe_next_url(url: str | None) -> bool:
    if not url:
        return False
    return url.startswith("/") and not url.startswith("//") and "\\" not in url
