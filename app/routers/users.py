from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, is_htmx, require_csrf, require_user
from app.core.email import send_verification_email
from app.core.flash import add_flash
from app.core.storage import UploadValidationError, delete_media_file, save_upload_file
from app.core.templates import render
from app.database import get_db
from app.models.chat import GroupMessage
from app.models.user import User

router = APIRouter(tags=["users"])


@router.get("/profile/")
async def own_profile_view(
    request: Request,
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return RedirectResponse(url="/accounts/login/", status_code=status.HTTP_303_SEE_OTHER)
    return render(request, "users/profile.html", {"profile": user}, user=user)


@router.get("/@{username}/")
@router.get("/@{username}")
async def public_profile_view(
    username: str,
    request: Request,
    user: User | None = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.username == username.lower()))
    profile = result.scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return render(request, "users/profile.html", {"profile": profile}, user=user)


@router.get("/profile/edit/")
@router.get("/profile/onboarding/")
async def profile_edit_page(
    request: Request,
    user: User = Depends(require_user),
):
    onboarding = request.url.path.rstrip("/") == "/profile/onboarding"
    return render(
        request,
        "users/profile_edit.html",
        {
            "onboarding": onboarding,
            "errors": [],
            "cancel_url": request.headers.get("referer") or "/profile/",
        },
        user=user,
    )


@router.post("/profile/edit/")
@router.post("/profile/onboarding/")
async def profile_edit_submit(
    request: Request,
    displayname: str = Form(""),
    info: str = Form(""),
    image: UploadFile | None = File(default=None),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    onboarding = request.url.path.rstrip("/") == "/profile/onboarding"
    errors: list[str] = []

    cleaned_displayname = displayname.strip() or None
    if cleaned_displayname and len(cleaned_displayname) > 20:
        errors.append("Display name must be 20 characters or fewer.")

    new_image_path: str | None = None
    if image and image.filename:
        try:
            new_image_path = await save_upload_file(image, "avatars", images_only=True)
        except UploadValidationError as exc:
            errors.append(str(exc))

    if errors:
        return render(
            request,
            "users/profile_edit.html",
            {
                "onboarding": onboarding,
                "errors": errors,
                "cancel_url": "/profile/",
            },
            status_code=status.HTTP_400_BAD_REQUEST,
            user=user,
        )

    old_image = user.image
    user.displayname = cleaned_displayname
    user.info = info.strip() or None
    if new_image_path:
        user.image = new_image_path

    db.add(user)
    await db.commit()

    if new_image_path and old_image:
        delete_media_file(old_image)

    add_flash(request, "Profile updated.", "success")
    return RedirectResponse(url="/profile/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/profile/settings/")
async def profile_settings_page(
    request: Request,
    user: User = Depends(require_user),
):
    return render(request, "users/profile_settings.html", user=user)


@router.get("/profile/emailchange/")
async def profile_emailchange_form(
    request: Request,
    user: User = Depends(require_user),
):
    if is_htmx(request):
        return render(request, "partials/email_form.html", user=user, pop_messages=False)
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/profile/emailchange/")
async def profile_emailchange_submit(
    request: Request,
    email: str = Form(""),
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    try:
        validated = validate_email(email.strip().lower(), check_deliverability=False)
        cleaned_email = validated.normalized.lower()
    except EmailNotValidError:
        add_flash(request, "Please enter a valid email address.", "warning")
        return RedirectResponse(url="/profile/settings/", status_code=status.HTTP_303_SEE_OTHER)

    existing = await db.execute(
        select(User).where(User.email == cleaned_email, User.id != user.id)
    )
    if existing.scalar_one_or_none() is not None:
        add_flash(request, f"{cleaned_email} is already in use.", "warning")
        return RedirectResponse(url="/profile/settings/", status_code=status.HTTP_303_SEE_OTHER)

    if cleaned_email != user.email:
        user.email = cleaned_email
        user.email_verified = False
        db.add(user)
        await db.commit()

    await send_verification_email(request, user)
    add_flash(request, f"Confirmation email sent to {user.email}", "success")
    return RedirectResponse(url="/profile/settings/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/profile/emailverify/")
@router.post("/profile/emailverify/")
async def profile_emailverify(
    request: Request,
    user: User = Depends(require_user),
):
    if request.method == "POST":
        form_data = await request.form()
        require_csrf(request, str(form_data.get("csrf_token", "")))
    await send_verification_email(request, user)
    add_flash(request, f"Confirmation email sent to {user.email}", "success")
    return RedirectResponse(url="/profile/settings/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/profile/delete/")
async def profile_delete_page(
    request: Request,
    user: User = Depends(require_user),
):
    return render(
        request,
        "users/profile_delete.html",
        {"cancel_url": request.headers.get("referer") or "/profile/settings/"},
        user=user,
    )


@router.post("/profile/delete/")
async def profile_delete_submit(
    request: Request,
    csrf_token: str = Form(""),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)

    # Collect uploaded files belonging to this user for cleanup
    msg_files_result = await db.execute(
        select(GroupMessage.file).where(
            GroupMessage.author_id == user.id,
            GroupMessage.file.is_not(None),
        )
    )
    files_to_delete = [row[0] for row in msg_files_result.all() if row[0]]
    if user.image:
        files_to_delete.append(user.image)

    request.session.pop("user_id", None)
    await db.delete(user)
    await db.commit()

    for rel_path in files_to_delete:
        delete_media_file(rel_path)

    add_flash(request, "Account deleted, what a pity", "success")
    return RedirectResponse(url="/accounts/login/", status_code=status.HTTP_303_SEE_OTHER)
