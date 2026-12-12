# Saff27 — Together towards 27×

A mobile-first campus Jama'ah coordination web app built for university students praying together in shared interfaith/dorm prayer rooms and makeshift campus spots.

- **Live Link:** https://saff27.replit.app
- **Demo Video:** [YouTube Demo Link]

---

## Who It's For & Why

Many university campuses do not have a dedicated mosque. Instead, Muslim students rely on a shared interfaith or dorm prayer room (often a short walk from lecture halls, where wall posters aren't permitted) alongside quiet makeshift corners in libraries or study buildings.

Students often end up praying alone minutes apart simply because they don't know another student is heading to the room right now. **Saff27** solves that coordination gap in seconds—no accounts, no group-chat spam, just one tap to unlock the **27× reward of congregational prayer (Jama'ah)**.

---

## Key Features

- **27× Mechanic & Instant HTMX Cards:** Every Jama'ah slot shows an amber **"Needs 1 more for 27×"** pill at 1 attendee and flips live to an emerald **"27× Unlocked · X going"** pill as soon as a second student taps Join—swapping only that card without reloading the page.
- **Live Aladhan Prayer Bar, City Switcher & Ramadan Countdown:** Loads default campus prayer times immediately with zero first-open popup, highlights the next upcoming Salah, displays a live countdown to **Iftar (Maghrib)** or **Suhoor (Fajr)**, and lets any student switch cities inline with cookie persistence.
- **Dorm Walk-Over Meetup:** Interfaith room slots support optional campus walk-over meetups (e.g., *"Library Main Entrance, 5 mins before"*) plus Wudu Nearby, Partition Available, and shared-space etiquette reminders.
- **Makeshift Spot Status & Travel Mats:** Makeshift spots highlight *"Bring Travel Mat"*, show *"Extra Mat Available"* when someone brings a spare, and include a one-tap HTMX **"Spot Status: Clear / Busy"** toggle.
- **Ramadan Night Mode & Filter-Safe Polling:** Filter between **All Prayers** and **Ramadan Night (Maghrib & Taraweeh)** while 5-second HTMX auto-polling keeps open browsers in sync without resetting the active filter. Creating a Maghrib slot reveals an Iftar sharing toggle; creating a Taraweeh slot reveals a session-note field.
- **Joined-User Coordination Toggles:** Joined students can tap **"Volunteer as Imam"** (displaying an **"Imam Confirmed"** badge) or **"2 mins away"** (showing a *"Hold briefly"* waiting banner).
- **One-Tap Campus Share & Phone-to-Phone QR:** Every card includes one-tap **Copy Invite** and **WhatsApp** sharing, and each spot page (`/spots/{spot_id}`) includes a server-rendered high-contrast **Show QR** modal for scanning straight off a friend's screen.

---

## Judge Access

- **No login required:** Visiting the app automatically creates a lightweight guest session stored in HTTP cookies (`Guest Student`), with one-tap inline renaming in the header.
- **Dynamic time-proof seeding:** On startup, if no slots exist for today, Saff27 automatically seeds realistic upcoming slots (including a 1-person Dhuhr slot so you can immediately unlock 27× with one tap).
- **Reset Demo Data:** Use the subtle **Reset Demo Data** button in the footer at any time to restore a fresh set of today's campus slots.
- **Health Endpoint:** `GET /health` returns `{"status": "ok"}`.

---

## Student Feedback & Roadmap

Based on campus usability testing with students at JKU Linz, Saff27 is designed around real student coordination needs and a clear path to multi-campus rollout:

- **Campus-Scoped Workspaces & Chronological Sorting:** Slots are scoped per campus (e.g., *Campus: JKU Linz*) and ordered chronologically by prayer time so growth across universities never clutters a single dashboard.
- **Anti-Misuse Guardrails for Live Rollout:** While the hackathon demo keeps sign-in friction at zero for instant judging, production campus deployments will layer in university email verification (`.edu` / campus domains) or MSA invite links, per-session rate limiting on slot creation, and one-tap reporting for spam or inaccurate spot statuses.
- **Self-Declared Imam Coordination:** Any joined student comfortable reciting Al-Fatihah and leading a short Jama'ah can volunteer as Imam (or step up when a card displays **"Needs Imam"**), avoiding awkward last-minute hesitation in shared rooms.
- **Phase 5 — "Nearby Masjids & Live Hours" Drawer:** For after-hours Fajr and Isha (when dorm prayer rooms close) and Friday Jumu'ah, a dedicated drawer will surface nearby local masjids with live opening hours, khutbah times, and transit directions.

---

## Tech Stack & Local Setup

- **Backend:** Python 3, FastAPI, SQLModel, PostgreSQL (via `DATABASE_URL`, with automatic local SQLite fallback when unset), `httpx` (Aladhan API), `qrcode` (inline SVG QR codes)
- **Frontend:** Jinja2 templates, HTMX (CDN), Tailwind CSS (CDN) — zero React, Node.js, or JS build step

### Run Locally

```bash
# Install dependencies (with uv)
uv sync

# Optional: configure default campus city/country
export CAMPUS_CITY="Linz"
export CAMPUS_COUNTRY="Austria"

# Start the server (falls back to local SQLite if DATABASE_URL is unset)
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000` in your browser (or two browser tabs side by side to watch the 5-second live sync).
