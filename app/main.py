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
from app.models import JamaahSlot, RSVP
from app.seed import reset_demo_data, seed_today_if_empty

GUEST_ID_COOKIE = "saff27_guest_id"
DISPLAY_NAME_COOKIE = "saff27_display_name"
DEFAULT_DISPLAY_NAME = "Guest Student"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year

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
    return list(session.exec(statement).all())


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
    is_joined = any(r.guest_id == guest_id for r in rsvps)
    return {
        "slot": slot,
        "spot": slot.spot,
        "rsvps": rsvps,
        "attendee_count": attendee_count,
        "is_joined": is_joined,
        "guest_id": guest_id,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index(request: Request, session: Session = Depends(get_session)) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slots = _today_slots(session)
    slot_cards = [_slot_card_context(slot, guest_id) for slot in slots]
    unlocked_count = sum(1 for card in slot_cards if card["attendee_count"] >= 2)

    response = templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "guest_id": guest_id,
            "display_name": display_name,
            "today_label": date.today().strftime("%A, %b %-d"),
            "slot_cards": slot_cards,
            "unlocked_count": unlocked_count,
            "total_slots": len(slot_cards),
        },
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

    # Keep existing RSVPs in sync with the guest's updated display name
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
