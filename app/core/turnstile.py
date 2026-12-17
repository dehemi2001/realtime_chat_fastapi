import httpx
from fastapi import Request

from app.config import get_settings

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def get_client_ip(request: Request) -> str | None:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    if request.client:
        return request.client.host
    return None


async def verify_turnstile(request: Request, token: str | None) -> tuple[bool, str | None]:
    """Validate Cloudflare Turnstile token. Returns (is_valid, error_message)."""
    settings = get_settings()
    secret_key = settings.TURNSTILE_SECRET_KEY.strip()

    if not secret_key:
        if not settings.DEBUG:
            return False, "Signup verification is not configured. Please try again later."
        return True, None

    cleaned_token = (token or "").strip()
    if not cleaned_token:
        return False, "Please complete the verification challenge."

    payload: dict[str, str] = {
        "secret": secret_key,
        "response": cleaned_token,
    }
    remote_ip = get_client_ip(request)
    if remote_ip:
        payload["remoteip"] = remote_ip

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(TURNSTILE_VERIFY_URL, data=payload)
            result = resp.json()
    except (httpx.HTTPError, ValueError):
        return False, "Verification service is temporarily unavailable. Please try again."

    if not result.get("success"):
        return False, "Verification failed. Please try again."

    return True, None
