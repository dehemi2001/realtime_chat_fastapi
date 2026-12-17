from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Form, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_csrf
from app.core.email import send_verification_email
from app.core.flash import add_flash
from app.core.security import (
    hash_password,
    is_safe_next_url,
    validate_password,
    validate_username,
    verify_email_token,
    verify_password,
)
from app.core.templates import render
from app.core.turnstile import verify_turnstile
from app.database import get_db
from app.models.user import User

router = APIRouter(prefix="/accounts", tags=["auth"])


@router.get("/login/")
async def login_page(
    request: Request,
    next: str | None = Query(default=None),
    user: User | None = Depends(get_current_user),
):
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return render(
        request,
        "account/login.html",
        {
            "next_url": next if is_safe_next_url(next) else "",
            "login_value": "",
            "errors": [],
        },
        user=None,
    )


@router.post("/login/")
async def login_submit(
    request: Request,
    login: str = Form(""),
    password: str = Form(""),
    next: str = Form(""),
    csrf_token: str = Form(""),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    identifier = login.strip().lower()
    errors: list[str] = []

    if not identifier or not password:
        errors.append("Please enter both your username/email and password.")
    else:
        stmt = select(User).where(
            or_(User.username == identifier, User.email == identifier)
        )
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None or not user.is_active or not verify_password(password, user.hashed_password):
            errors.append("The username/email and/or password you specified are not correct.")
        else:
            request.session["user_id"] = user.id
            add_flash(request, f"Successfully signed in as {user.username}.", "success")
            redirect_to = next if is_safe_next_url(next) else "/"
            return RedirectResponse(url=redirect_to, status_code=status.HTTP_303_SEE_OTHER)

    return render(
        request,
        "account/login.html",
        {
            "next_url": next if is_safe_next_url(next) else "",
            "login_value": login,
            "errors": errors,
        },
        status_code=status.HTTP_400_BAD_REQUEST,
        user=None,
    )


@router.get("/signup/")
async def signup_page(
    request: Request,
    next: str | None = Query(default=None),
    user: User | None = Depends(get_current_user),
):
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return render(
        request,
        "account/signup.html",
        {
            "next_url": next if is_safe_next_url(next) else "",
            "email_value": "",
            "username_value": "",
            "errors": [],
        },
        user=None,
    )


@router.post("/signup/")
async def signup_submit(
    request: Request,
    email: str = Form(""),
    username: str = Form(""),
    password1: str = Form(""),
    password2: str = Form(""),
    next: str = Form(""),
    csrf_token: str = Form(""),
    cf_turnstile_response: str = Form("", alias="cf-turnstile-response"),
    db: AsyncSession = Depends(get_db),
):
    require_csrf(request, csrf_token)
    errors: list[str] = []

    # Email validation
    cleaned_email = email.strip().lower()
    try:
        validated = validate_email(cleaned_email, check_deliverability=False)
        cleaned_email = validated.normalized.lower()
    except EmailNotValidError:
        errors.append("Please enter a valid email address.")

    # Username validation
    cleaned_username = username.strip().lower()
    username_err = validate_username(cleaned_username)
    if username_err:
        errors.append(username_err)

    # Password validation
    if password1 != password2:
        errors.append("The two password fields did not match.")
    else:
        errors.extend(validate_password(password1, username=cleaned_username, email=cleaned_email))

    # Turnstile validation
    if not errors:
        ts_ok, ts_err = await verify_turnstile(request, cf_turnstile_response)
        if not ts_ok and ts_err:
            errors.append(ts_err)

    # Uniqueness check
    if not errors:
        existing_user = await db.execute(
            select(User).where(User.username == cleaned_username)
        )
        if existing_user.scalar_one_or_none() is not None:
            errors.append("A user with that username already exists.")

        existing_email = await db.execute(
            select(User).where(User.email == cleaned_email)
        )
        if existing_email.scalar_one_or_none() is not None:
            errors.append("A user is already registered with this email address.")

    if errors:
        return render(
            request,
            "account/signup.html",
            {
                "next_url": next if is_safe_next_url(next) else "",
                "email_value": email,
                "username_value": username,
                "errors": errors,
            },
            status_code=status.HTTP_400_BAD_REQUEST,
            user=None,
        )

    new_user = User(
        username=cleaned_username,
        email=cleaned_email,
        hashed_password=hash_password(password1),
        email_verified=False,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    request.session["user_id"] = new_user.id
    await send_verification_email(request, new_user)
    add_flash(
        request,
        f"Welcome, {new_user.username}! Confirmation email sent to {new_user.email}.",
        "success",
    )

    redirect_to = next if is_safe_next_url(next) else "/profile/onboarding/"
    return RedirectResponse(url=redirect_to, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/logout/")
async def logout_page(
    request: Request,
    user: User | None = Depends(get_current_user),
):
    if not user:
        return RedirectResponse(url="/accounts/login/", status_code=status.HTTP_303_SEE_OTHER)
    return render(request, "account/logout.html", user=user)


@router.post("/logout/")
async def logout_submit(
    request: Request,
    csrf_token: str = Form(""),
):
    require_csrf(request, csrf_token)
    request.session.pop("user_id", None)
    add_flash(request, "You have signed out.", "info")
    return RedirectResponse(url="/accounts/login/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/confirm-email/{token}")
async def confirm_email(
    token: str,
    request: Request,
    user: User | None = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    data = verify_email_token(token)
    if data is None:
        add_flash(request, "The email confirmation link is invalid or has expired.", "danger")
        redirect_to = "/profile/settings/" if user else "/accounts/login/"
        return RedirectResponse(url=redirect_to, status_code=status.HTTP_303_SEE_OTHER)

    result = await db.execute(select(User).where(User.id == int(data["uid"])))
    target_user = result.scalar_one_or_none()

    if target_user is None or target_user.email.lower() != str(data["email"]).lower():
        add_flash(request, "The email confirmation link is no longer valid.", "warning")
        redirect_to = "/profile/settings/" if user else "/accounts/login/"
        return RedirectResponse(url=redirect_to, status_code=status.HTTP_303_SEE_OTHER)

    target_user.email_verified = True
    await db.commit()
    add_flash(request, f"Email {target_user.email} has been verified!", "success")
    redirect_to = "/profile/settings/" if user else "/accounts/login/"
    return RedirectResponse(url=redirect_to, status_code=status.HTTP_303_SEE_OTHER)
