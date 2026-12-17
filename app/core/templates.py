from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from app.config import get_settings
from app.core.flash import pop_flashes
from app.core.security import get_or_create_csrf_token

settings = get_settings()
templates = Jinja2Templates(directory=str(settings.TEMPLATES_DIR))


def linebreaksbr(value: str | None) -> Markup:
    if not value:
        return Markup("")
    escaped = escape(value)
    return Markup(str(escaped).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>"))


templates.env.filters["linebreaksbr"] = linebreaksbr


def render(
    request: Request,
    template_name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
    user: Any = None,
    pop_messages: bool = True,
) -> HTMLResponse:
    ctx: dict[str, Any] = dict(context or {})
    resolved_user = user if user is not None else getattr(request.state, "user", None)

    ctx.setdefault("user", resolved_user)
    ctx.setdefault("PROJECT_TITLE", settings.PROJECT_TITLE)
    ctx.setdefault("TURNSTILE_SITE_KEY", settings.TURNSTILE_SITE_KEY)
    ctx.setdefault("current_year", datetime.now(timezone.utc).year)
    ctx.setdefault("csrf_token", get_or_create_csrf_token(request))
    ctx.setdefault("messages", pop_flashes(request) if pop_messages else [])

    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=ctx,
        status_code=status_code,
    )


def render_partial(template_name: str, context: dict[str, Any]) -> str:
    """Render a Jinja2 template fragment to a string (used for WebSocket broadcasts)."""
    template = templates.env.get_template(template_name)
    return template.render(**context)
