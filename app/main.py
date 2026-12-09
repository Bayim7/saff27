from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
import uuid

from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.database import create_db_and_tables, engine, get_session
from app.models import JamaahSlot, RSVP, Spot
from app.seed import reset_demo_data, seed_today_if_empty
from app.services.aladhan import get_today_prayer_times

GUEST_ID_COOKIE = "saff27_guest_id"
DISPLAY_NAME_COOKIE = "saff27_display_name"
DEFAULT_DISPLAY_NAME = "Guest Student"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year
VALID_PRAYERS = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha", "Taraweeh")

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _format_time(dt: datetime) -> str:
    return dt.strftime("%-I:%M %p")


templates.env.filters["prayer_time"] = _format_time


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_db_and_tables()
    with Session(engine) as session:
        seed_today_if_empty(session)
    yield


app = FastAPI(title="Saff27", lifespan=lifespan)


def _read_guest_identity(request: Request) -> tuple[str, str, bool]:
    """Return (guest_id, display_name, needs_cookie_init)."""
    guest_id = request.cookies.get(GUEST_ID_COOKIE, "").strip()
    raw_name = request.cookies.get(DISPLAY_NAME_COOKIE, "").strip()
    display_name = unquote(raw_name).strip() if raw_name else ""

    needs_init = False
    if not guest_id:
        guest_id = str(uuid.uuid4())
        needs_init = True
    if not display_name:
        display_name = DEFAULT_DISPLAY_NAME
        needs_init = True
    return guest_id, display_name, needs_init


def _set_guest_cookies(response: Response, guest_id: str, display_name: str) -> None:
    response.set_cookie(
        key=GUEST_ID_COOKIE,
        value=guest_id,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        key=DISPLAY_NAME_COOKIE,
        value=quote(display_name, safe=""),
        max_age=COOKIE_MAX_AGE,
        httponly=False,
        samesite="lax",
    )


def _today_slots(session: Session) -> list[JamaahSlot]:
    seed_today_if_empty(session)
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    statement = (
        select(JamaahSlot)
        .options(selectinload(JamaahSlot.spot), selectinload(JamaahSlot.rsvps))
        .where(JamaahSlot.scheduled_time >= start)
        .where(JamaahSlot.scheduled_time < end)
        .order_by(JamaahSlot.scheduled_time)
    )
    slots = list(session.exec(statement).all())
    # Keep newly created user slots at the top (newest first) so 5s polling
    # matches afterbegin prepends, while seeded slots stay in prayer-time order.
    user_slots = sorted(
        [s for s in slots if not s.created_by_guest_id.startswith("seed-")],
        key=lambda s: s.id or 0,
        reverse=True,
    )
    seed_slots = [s for s in slots if s.created_by_guest_id.startswith("seed-")]
    return user_slots + seed_slots


def _get_slot_with_relations(session: Session, slot_id: int) -> JamaahSlot | None:
    statement = (
        select(JamaahSlot)
        .options(selectinload(JamaahSlot.spot), selectinload(JamaahSlot.rsvps))
        .where(JamaahSlot.id == slot_id)
    )
    return session.exec(statement).first()


def _slot_card_context(slot: JamaahSlot, guest_id: str) -> dict[str, Any]:
    rsvps = sorted(slot.rsvps, key=lambda r: (not r.is_imam, r.id or 0))
    attendee_count = len(rsvps)
    my_rsvp = next((r for r in rsvps if r.guest_id == guest_id), None)
    is_joined = my_rsvp is not None
    imam_names = [r.display_name for r in rsvps if r.is_imam]
    running_late_names = [r.display_name for r in rsvps if r.running_late]
    return {
        "slot": slot,
        "spot": slot.spot,
        "rsvps": rsvps,
        "attendee_count": attendee_count,
        "is_joined": is_joined,
        "my_rsvp": my_rsvp,
        "has_imam": len(imam_names) > 0,
        "imam_names": imam_names,
        "running_late_names": running_late_names,
        "guest_id": guest_id,
    }


def _all_spots(session: Session) -> list[Spot]:
    return list(session.exec(select(Spot).order_by(Spot.id)).all())


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, session: Session = Depends(get_session)) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slots = _today_slots(session)
    spots = _all_spots(session)
    slot_cards = [_slot_card_context(slot, guest_id) for slot in slots]
    prayer_schedule = await get_today_prayer_times()

    next_item = next(
        (item for item in prayer_schedule.items if item.is_next),
        prayer_schedule.items[0],
    )

    response = templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "guest_id": guest_id,
            "display_name": display_name,
            "today_label": date.today().strftime("%A, %b %-d"),
            "slot_cards": slot_cards,
            "spots": spots,
            "prayer_schedule": prayer_schedule,
            "valid_prayers": VALID_PRAYERS,
            "default_prayer": next_item.name,
            "default_time": next_item.time_24h,
        },
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/partials/slots", response_class=HTMLResponse)
def partials_slots(request: Request, session: Session = Depends(get_session)) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slots = _today_slots(session)
    slot_cards = [_slot_card_context(slot, guest_id) for slot in slots]

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_list.html",
        context={"slot_cards": slot_cards},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/slots", response_class=HTMLResponse)
def create_slot(
    request: Request,
    prayer_name: str = Form(...),
    scheduled_time: str = Form(...),
    spot_id: int = Form(...),
    walk_meetup_point: str = Form(""),
    walk_meetup_time: str = Form(""),
    iftar_notes: str = Form(""),
    has_extra_mat: bool = Form(False),
    volunteer_imam: bool = Form(False),
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)

    clean_prayer = prayer_name.strip()
    if clean_prayer not in VALID_PRAYERS:
        raise HTTPException(status_code=400, detail="Invalid prayer name")

    spot = session.get(Spot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="Spot not found")

    try:
        hour_str, minute_str = scheduled_time.strip().split(":")[:2]
        slot_time = time(int(hour_str), int(minute_str))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid time format") from exc

    today = datetime.now(timezone.utc).date()
    scheduled_dt = datetime.combine(today, slot_time, tzinfo=timezone.utc)

    meetup_pt = walk_meetup_point.strip()[:80] or None
    meetup_tm = walk_meetup_time.strip()[:40] or None
    notes = iftar_notes.strip()[:120] or None

    new_slot = JamaahSlot(
        spot_id=spot_id,
        prayer_name=clean_prayer,
        scheduled_time=scheduled_dt,
        walk_meetup_point=meetup_pt,
        walk_meetup_time=meetup_tm,
        has_extra_mat=bool(has_extra_mat),
        iftar_notes=notes,
        created_by_guest_id=guest_id,
    )
    session.add(new_slot)
    session.flush()
    assert new_slot.id is not None

    session.add(
        RSVP(
            slot_id=new_slot.id,
            guest_id=guest_id,
            display_name=display_name,
            is_imam=bool(volunteer_imam),
            running_late=False,
        )
    )
    session.commit()
    session.expire_all()

    created_slot = _get_slot_with_relations(session, new_slot.id)
    assert created_slot is not None

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_card.html",
        context=_slot_card_context(created_slot, guest_id),
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/slots/{slot_id}/toggle-rsvp", response_class=HTMLResponse)
def toggle_rsvp(
    slot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slot = _get_slot_with_relations(session, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Jama'ah slot not found")

    existing_rsvp = session.exec(
        select(RSVP)
        .where(RSVP.slot_id == slot_id)
        .where(RSVP.guest_id == guest_id)
    ).first()

    if existing_rsvp is not None:
        session.delete(existing_rsvp)
    else:
        session.add(
            RSVP(
                slot_id=slot_id,
                guest_id=guest_id,
                display_name=display_name,
                is_imam=False,
                running_late=False,
            )
        )
    session.commit()
    session.expire_all()

    updated_slot = _get_slot_with_relations(session, slot_id)
    assert updated_slot is not None

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_card.html",
        context=_slot_card_context(updated_slot, guest_id),
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/slots/{slot_id}/toggle-imam", response_class=HTMLResponse)
def toggle_imam(
    slot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slot = _get_slot_with_relations(session, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Jama'ah slot not found")

    my_rsvp = session.exec(
        select(RSVP)
        .where(RSVP.slot_id == slot_id)
        .where(RSVP.guest_id == guest_id)
    ).first()

    if my_rsvp is not None:
        my_rsvp.is_imam = not my_rsvp.is_imam
        session.add(my_rsvp)
        session.commit()
        session.expire_all()

    updated_slot = _get_slot_with_relations(session, slot_id)
    assert updated_slot is not None

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_card.html",
        context=_slot_card_context(updated_slot, guest_id),
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/slots/{slot_id}/toggle-late", response_class=HTMLResponse)
def toggle_late(
    slot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slot = _get_slot_with_relations(session, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Jama'ah slot not found")

    my_rsvp = session.exec(
        select(RSVP)
        .where(RSVP.slot_id == slot_id)
        .where(RSVP.guest_id == guest_id)
    ).first()

    if my_rsvp is not None:
        my_rsvp.running_late = not my_rsvp.running_late
        session.add(my_rsvp)
        session.commit()
        session.expire_all()

    updated_slot = _get_slot_with_relations(session, slot_id)
    assert updated_slot is not None

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_card.html",
        context=_slot_card_context(updated_slot, guest_id),
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/guest/name-pill", response_class=HTMLResponse)
def guest_name_pill(request: Request) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    response = templates.TemplateResponse(
        request=request,
        name="partials/name_pill.html",
        context={"display_name": display_name},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/guest/name-edit", response_class=HTMLResponse)
def guest_name_edit(request: Request) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    response = templates.TemplateResponse(
        request=request,
        name="partials/name_edit.html",
        context={"display_name": display_name},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/guest/name", response_class=HTMLResponse)
def update_guest_name(
    request: Request,
    display_name: str = Form(...),
    session: Session = Depends(get_session),
) -> Response:
    guest_id, _old_name, _needs_init = _read_guest_identity(request)
    cleaned = " ".join(display_name.strip().split())[:32]
    if not cleaned:
        cleaned = DEFAULT_DISPLAY_NAME

    existing_rsvps = session.exec(
        select(RSVP).where(RSVP.guest_id == guest_id)
    ).all()
    for rsvp in existing_rsvps:
        rsvp.display_name = cleaned
        session.add(rsvp)
    if existing_rsvps:
        session.commit()

    response = templates.TemplateResponse(
        request=request,
        name="partials/name_pill.html",
        context={"display_name": cleaned},
    )
    _set_guest_cookies(response, guest_id, cleaned)
    if existing_rsvps:
        response.headers["HX-Refresh"] = "true"
    return response


@app.post("/demo/reset")
def demo_reset(request: Request, session: Session = Depends(get_session)) -> Response:
    reset_demo_data(session)
    if request.headers.get("HX-Request") == "true":
        response = Response(status_code=204)
        response.headers["HX-Redirect"] = "/"
        return response
    return RedirectResponse(url="/", status_code=303)
