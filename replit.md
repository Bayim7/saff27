# Saff27

Mobile-first web app helping university students coordinate congregational prayers (Jama'ah) on campus — "Together towards 27×".

## Run & Operate

- Managed workflow `artifacts/saff27: web`: runs `uv run --project ../.. --frozen --no-sync uvicorn app.main:app --app-dir ../.. --host 0.0.0.0 --port $PORT --reload` (registered at `previewPath = "/"`, port `21489`)
- Production config: `artifacts/saff27/.replit-artifact/artifact.toml` builds with `uv sync --frozen --no-progress`, runs `uv run --frozen --no-sync uvicorn app.main:app --host 0.0.0.0 --port 21489`, routes `paths = ["/"]`, and checks `/health` for startup readiness
- Health check: `GET /health` -> `{"status": "ok"}`
- Required env: `DATABASE_URL` — Replit PostgreSQL connection string (falls back to local `sqlite:///./saff27.db` when unset)
- Optional env: `CAMPUS_CITY` (default `Linz`), `CAMPUS_COUNTRY` (default `Austria`) — configures the Aladhan API prayer-times strip

## Stack

- Backend: Python 3.13, FastAPI, SQLModel, `httpx`, `qrcode`, PostgreSQL (`psycopg2-binary`) with SQLite fallback
- Frontend: Jinja2 templates, HTMX (CDN), Tailwind CSS (CDN) — no React, Node.js, or JS build step

## Where things live

- `app/main.py` — FastAPI routes, cookie-based guest identity (24-char max) and city preferences, HTMX endpoints (`/prayer-bar`, `/prayer-bar/edit`, `/prayer-bar/city`, `/partials/slots-section`, `/partials/slots`, `/spots/{spot_id}`, `/partials/spots/{spot_id}/slots`, `/spots/{spot_id}/toggle-status`, `/slots`, `/slots/{id}/toggle-rsvp`, `/slots/{id}/toggle-imam`, `/slots/{id}/toggle-late`, `/slots/{id}/toggle-spot-status`), `/health`, and `/demo/reset`
- `app/services/aladhan.py` — Async `httpx` Aladhan API client with per-city daily cache, fallback timings, next Salah highlight, and Ramadan Iftar/Suhoor countdown
- `app/services/share.py` — One-tap campus invite message builder, WhatsApp share link generator, and server-side inline SVG QR generator (`qrcode`)
- `app/database.py` — Database URL resolution (`DATABASE_URL` -> PostgreSQL, fallback to SQLite) and engine/session setup
- `app/models.py` — SQLModel tables (`Spot`, `JamaahSlot`, `RSVP`)
- `app/seed.py` — Dynamic today-relative startup seeding and `reset_demo_data()`
- `app/templates/` — `base.html`, `index.html`, `spot_detail.html`, and HTMX partials (`partials/prayer_bar.html`, `partials/prayer_bar_edit.html`, `partials/slots_section.html`, `partials/slot_list.html`, `partials/slot_card.html`, `partials/spot_header.html`, `partials/name_pill.html`, `partials/name_edit.html`)
- `README.md` — Hackathon documentation (Who It's For & Why, Key Features, Judge Access, Live Link, Demo Video placeholder, Tech Stack & Local Setup)
- `pyproject.toml` / `uv.lock` — Python dependencies managed by `uv`

## Gotchas

- Do not add a root `requirements.txt` alongside `pyproject.toml`/`uv.lock` on `python-base-3.13`: Replit's publish packager will invoke `pip install -r requirements.txt` and fail with `externally-managed-environment`. Manage Python packages with `uv` (`pyproject.toml` + `uv.lock`).
- SQLAlchemy 2.1 defaults plain `postgresql://` URLs to `psycopg` v3; `app/database.py` normalizes `postgres://` and `postgresql://` to `postgresql+psycopg2://` to match `psycopg2-binary`.
- SQLModel 0.0.50 enforces timezone-aware datetimes by default; all `scheduled_time` values and day-window queries use `timezone.utc`.
