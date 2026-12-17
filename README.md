# Real-Time Chat (Async FastAPI)

An async FastAPI rebuild of the real-time chat web application using **FastAPI**, **SQLAlchemy 2.0 (async)**, **Alembic**, **Jinja2**, **HTMX + WebSockets**, **Alpine.js**, **Tailwind CSS**, and **SQLAdmin**.

## Features

- **Real-time messaging over native FastAPI WebSockets** (`/ws/chatroom/{chatroom_name}`) with HTMX out-of-band (`hx-swap-oob`) HTML partial streaming
- **Live presence tracking** (`/ws/online-status/`) showing global online counts, active room indicators, and per-member status dots
- **Chat types**:
  - Public chatroom (`public-chat`, seeded automatically on startup)
  - Private 1-on-1 direct messages (`/chat/{username}/`)
  - Named group chats with verified-email join gate, admin rename, member removal, leave, and delete
- **File & image sharing** via HTMX uploads with inline image rendering, download links, and automatic disk cleanup on delete
- **Authentication & account management**:
  - Cookie sessions, Argon2 password hashing (`pwdlib`), CSRF protection, flash messages
  - Login with username or email, signup with optional Cloudflare Turnstile verification
  - Signed email verification tokens sent asynchronously via SMTP (`aiosmtplib`)
  - Profiles (`/@username`), avatar uploads with automatic old-file cleanup, HTMX inline email change, and account deletion
- **Admin panel** at `/admin` powered by **SQLAdmin** (superuser-only access)
- **Database portability**: async SQLite (`aiosqlite`) by default for development, and async PostgreSQL (`asyncpg`) via `.env`

---

## Quick Start

### 1. Create a virtual environment and install dependencies

```bash
python -m venv .venv
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements-dev.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and adjust settings as needed:

```bash
cp .env.example .env
```

- Leave `EMAIL_ADDRESS` empty when `DEBUG=True` to print email verification URLs directly to the console logs.
- Leave `TURNSTILE_SECRET_KEY` empty when `DEBUG=True` to skip Cloudflare Turnstile locally.
- Switch to PostgreSQL by setting `DB_ENGINE=postgresql` along with `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` (or set `DATABASE_URL`).

### 3. Run migrations & create a superuser

```bash
alembic upgrade head
python -m scripts.createsuperuser
```

### 4. Start the development server

```bash
uvicorn app.main:app --reload
```

- App: http://127.0.0.1:8000
- Admin panel: http://127.0.0.1:8000/admin
- Health check: http://127.0.0.1:8000/health

---

## Running Tests

```bash
pytest
```

## Project Structure

```text
app/
├── main.py              # FastAPI factory, lifespan, middleware, exception handlers, SQLAdmin mount
├── config.py            # pydantic-settings configuration
├── database.py          # Async SQLAlchemy 2.0 engine, sessions, public-chat seeding
├── models/              # User, ChatGroup, GroupMessage ORM models
├── core/                # Security (Argon2, CSRF, tokens), sessions/deps, flash, email, Turnstile, storage, templates
├── routers/             # auth, users, chat (HTTP + WebSockets)
├── services/            # Async WebSocket ConnectionManager
└── admin/               # SQLAdmin authentication backend & model views
alembic/                 # Async Alembic migrations
scripts/                 # createsuperuser CLI helper
static/                  # Static assets (logo, default avatar, favicon, css)
templates/               # Jinja2 templates & HTMX partials
tests/                   # Pytest test suite (auth, users, chat/WS, admin)
```
