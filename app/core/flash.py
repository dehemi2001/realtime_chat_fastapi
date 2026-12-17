from fastapi import Request

FLASH_KEY = "_flash_messages"


def add_flash(request: Request, message: str, category: str = "info") -> None:
    """Queue a flash message in the user's session (categories: info, success, warning, danger)."""
    messages = list(request.session.get(FLASH_KEY, []))
    messages.append({"message": message, "tags": category})
    request.session[FLASH_KEY] = messages


def pop_flashes(request: Request) -> list[dict[str, str]]:
    """Pop and return all queued flash messages from the session."""
    return request.session.pop(FLASH_KEY, [])
