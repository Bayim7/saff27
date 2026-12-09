# Saff27

Mobile-first web app helping university students coordinate congregational prayers (Jama'ah) on campus — "Together towards 27×".

## Run & Operate

- Workflow `Start application`: `.pythonlibs/bin/uvicorn app.main:app --host 0.0.0.0 --port 5000 --reload` (port 5000)
- Health check: `GET /health` -> `{"status": "ok"}`
- Required env: `DATABASE_URL` — Replit PostgreSQL connection string (falls back to local `sqlite:///./saff27.db` when unset)

## Stack

- Backend: Python 3.13, FastAPI, SQLModel, PostgreSQL (`psycopg2-binary`) with SQLite fallback
- Frontend: Jinja2 templates, HTMX (CDN), Tailwind CSS (CDN) — no React, Node.js, or JS build step

## Where things live

- `app/main.py` — FastAPI routes, cookie-based guest identity, HTMX endpoints, `/health`, and `/demo/reset`
- `app/database.py` — Database URL resolution (`DATABASE_URL` -> PostgreSQL, fallback to SQLite) and engine/session setup
- `app/models.py` — SQLModel tables (`Spot`, `JamaahSlot`, `RSVP`)
- `app/seed.py` — Dynamic today-relative startup seeding and `reset_demo_data()`
- `app/templates/` — `base.html`, `index.html`, and HTMX partials (`partials/slot_card.html`, `partials/name_pill.html`, `partials/name_edit.html`)
- `pyproject.toml` / `uv.lock` — Python dependencies managed by `uv`

## Gotchas

- Do not add a root `requirements.txt` alongside `pyproject.toml`/`uv.lock` on `python-base-3.13`: Replit's publish packager will invoke `pip install -r requirements.txt` and fail with `externally-managed-environment`. Manage Python packages with `uv` (`pyproject.toml` + `uv.lock`).
- SQLAlchemy 2.1 defaults plain `postgresql://` URLs to `psycopg` v3; `app/database.py` normalizes `postgres://` and `postgresql://` to `postgresql+psycopg2://` to match `psycopg2-binary`.
- SQLModel 0.0.50 enforces timezone-aware datetimes by default; all `scheduled_time` values and day-window queries use `timezone.utc`.
