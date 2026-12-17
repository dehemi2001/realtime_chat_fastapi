"""Create or promote a superuser for the SQLAdmin panel and app."""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import select

from app.core.security import hash_password
from app.database import AsyncSessionLocal, init_db
from app.models.user import User


async def create_superuser(username: str, email: str, password: str) -> None:
    await init_db()
    cleaned_username = username.strip().lower()
    cleaned_email = email.strip().lower()

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(User).where(User.username == cleaned_username))
        existing = res.scalar_one_or_none()
        if existing is not None:
            existing.email = cleaned_email
            existing.hashed_password = hash_password(password)
            existing.is_superuser = True
            existing.is_active = True
            existing.email_verified = True
            await db.commit()
            print(f"Updated existing user '{cleaned_username}' as superuser.")
            return

        user = User(
            username=cleaned_username,
            email=cleaned_email,
            hashed_password=hash_password(password),
            is_superuser=True,
            is_active=True,
            email_verified=True,
        )
        db.add(user)
        await db.commit()
        print(f"Created superuser '{cleaned_username}' ({cleaned_email}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a superuser account.")
    parser.add_argument("--username", help="Superuser username")
    parser.add_argument("--email", help="Superuser email")
    parser.add_argument("--password", help="Superuser password")
    args = parser.parse_args()

    username = args.username or input("Username: ").strip()
    email = args.email or input("Email: ").strip()
    password = args.password
    if not password:
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Password (again): ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            sys.exit(1)

    if not username or not email or not password:
        print("Username, email, and password are required.", file=sys.stderr)
        sys.exit(1)

    asyncio.run(create_superuser(username, email, password))


if __name__ == "__main__":
    main()
