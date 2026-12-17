import logging
from email.message import EmailMessage

import aiosmtplib
from fastapi import Request

from app.config import get_settings
from app.core.security import generate_email_token
from app.models.user import User

logger = logging.getLogger(__name__)


async def send_verification_email(request: Request, user: User) -> str:
    """Send an email verification link asynchronously. Returns the confirmation URL."""
    settings = get_settings()
    token = generate_email_token(user.id, user.email)
    confirm_path = f"/accounts/confirm-email/{token}"
    base = str(request.base_url).rstrip("/") if request else settings.BASE_URL.rstrip("/")
    confirm_url = f"{base}{confirm_path}"

    subject = f"Please Confirm Your Email Address - {settings.EMAIL_FROM_NAME}"
    body = (
        f"Hello {user.name},\n\n"
        f"Please confirm your email address for {settings.EMAIL_FROM_NAME} by clicking the link below:\n\n"
        f"{confirm_url}\n\n"
        f"If you did not request this, you can safely ignore this email.\n"
    )

    if not settings.EMAIL_ADDRESS or not settings.EMAIL_HOST_PASSWORD:
        logger.info("SMTP not configured. Email confirmation link for %s: %s", user.email, confirm_url)
        return confirm_url

    msg = EmailMessage()
    msg["From"] = f"{settings.EMAIL_FROM_NAME} <{settings.EMAIL_ADDRESS}>"
    msg["To"] = user.email
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        await aiosmtplib.send(
            msg,
            hostname=settings.EMAIL_HOST,
            port=settings.EMAIL_PORT,
            start_tls=settings.EMAIL_USE_TLS,
            username=settings.EMAIL_ADDRESS,
            password=settings.EMAIL_HOST_PASSWORD,
            timeout=10,
        )
    except Exception:
        logger.exception("Failed to send verification email to %s", user.email)

    return confirm_url
