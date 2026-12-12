from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
import uuid

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.database import create_db_and_tables, engine, get_session
from app.models import JamaahSlot, RSVP, Spot
from app.seed import reset_demo_data, seed_today_if_empty
from app.services.aladhan import default_campus_location, get_today_prayer_times
from app.services.share import build_share_payload, generate_qr_svg

GUEST_ID_COOKIE = "saff27_guest_id"
DISPLAY_NAME_COOKIE = "saff27_display_name"
CITY_COOKIE = "saff27_city"
COUNTRY_COOKIE = "saff27_country"
DEFAULT_DISPLAY_NAME = "Guest Student"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year
VALID_PRAYERS = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha", "Taraweeh")
RAMADAN_NIGHT_PRAYERS = {"Maghrib", "Taraweeh"}

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _format_time(dt: datetime) -> str:
    return dt.strftime("%H:%M")


templates.env.filters["prayer_time"] = _format_time


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_db_and_tables()
    with Session(engine) as session:
        seed_today_if_empty(session)
    yield


app = FastAPI(title="Saff27", lifespan=lifespan)


MAX_DISPLAY_NAME_LEN = 24


def _read_guest_identity(request: Request) -> tuple[str, str, bool]:
    """Return (guest_id, display_name, needs_cookie_init)."""
    guest_id = request.cookies.get(GUEST_ID_COOKIE, "").strip()
    raw_name = request.cookies.get(DISPLAY_NAME_COOKIE, "").strip()
    decoded_name = unquote(raw_name) if raw_name else ""
    display_name = " ".join(decoded_name.split())[:MAX_DISPLAY_NAME_LEN].strip()

    needs_init = False
    if not guest_id:
        guest_id = str(uuid.uuid4())
        needs_init = True
    if not display_name:
        display_name = DEFAULT_DISPLAY_NAME
        needs_init = True

    return guest_id, display_name, needs_init


def _request_origin(request: Request) -> str:
    """Resolve the public origin URL behind Replit's proxy or locally."""
    forwarded_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    if forwarded_host:
        proto = forwarded_proto or request.url.scheme or "https"
        return f"{proto}://{forwarded_host}".rstrip("/")
    return str(request.base_url).rstrip("/")


def _read_location_cookies(request: Request) -> tuple[str, str]:
    default_city, default_country = default_campus_location()
    raw_city = request.cookies.get(CITY_COOKIE, "").strip()
    raw_country = request.cookies.get(COUNTRY_COOKIE, "").strip()
    city = unquote(raw_city).strip() if raw_city else default_city
    country = unquote(raw_country).strip() if raw_country else default_country
    return city or default_city, country or default_country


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


def _set_location_cookies(response: Response, city: str, country: str) -> None:
    response.set_cookie(
        key=CITY_COOKIE,
        value=quote(city, safe=""),
        max_age=COOKIE_MAX_AGE,
        httponly=False,
        samesite="lax",
    )
    response.set_cookie(
        key=COUNTRY_COOKIE,
        value=quote(country, safe=""),
        max_age=COOKIE_MAX_AGE,
        httponly=False,
        samesite="lax",
    )


def _normalize_filter(raw_filter: str | None) -> str:
    return "ramadan" if (raw_filter or "").strip().lower() == "ramadan" else "all"


def _today_slots(
    session: Session,
    active_filter: str = "all",
    spot_id: int | None = None,
) -> list[JamaahSlot]:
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
    if spot_id is not None:
        statement = statement.where(JamaahSlot.spot_id == spot_id)
    slots = list(session.exec(statement).all())
    if active_filter == "ramadan":
        slots = [s for s in slots if s.prayer_name in RAMADAN_NIGHT_PRAYERS]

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


def _slot_card_context(
    slot: JamaahSlot,
    guest_id: str,
    base_url: str = "",
) -> dict[str, Any]:
    rsvps = sorted(slot.rsvps, key=lambda r: (not r.is_imam, r.id or 0))
    attendee_count = len(rsvps)
    my_rsvp = next((r for r in rsvps if r.guest_id == guest_id), None)
    is_joined = my_rsvp is not None
    imam_names = [r.display_name for r in rsvps if r.is_imam]
    running_late_names = [r.display_name for r in rsvps if r.running_late]
    share = build_share_payload(slot, rsvps, base_url=base_url)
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
        "share_message": share["message"],
        "whatsapp_url": share["whatsapp_url"],
        "guest_id": guest_id,
    }


def _all_spots(session: Session) -> list[Spot]:
    return list(session.exec(select(Spot).order_by(Spot.id)).all())


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(
    request: Request,
    filter: str = Query(default="all"),
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    city, country = _read_location_cookies(request)
    active_filter = _normalize_filter(filter)

    slots = _today_slots(session, active_filter=active_filter)
    spots = _all_spots(session)
    base_url = _request_origin(request)
    slot_cards = [_slot_card_context(slot, guest_id, base_url=base_url) for slot in slots]
    prayer_schedule = await get_today_prayer_times(city=city, country=country)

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
            "active_filter": active_filter,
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


@app.get("/prayer-bar", response_class=HTMLResponse)
async def prayer_bar(request: Request) -> Response:
    city, country = _read_location_cookies(request)
    prayer_schedule = await get_today_prayer_times(city=city, country=country)
    return templates.TemplateResponse(
        request=request,
        name="partials/prayer_bar.html",
        context={"prayer_schedule": prayer_schedule},
    )


@app.get("/prayer-bar/edit", response_class=HTMLResponse)
async def prayer_bar_edit(request: Request) -> Response:
    city, country = _read_location_cookies(request)
    return templates.TemplateResponse(
        request=request,
        name="partials/prayer_bar_edit.html",
        context={"city": city, "country": country},
    )


@app.post("/prayer-bar/city", response_class=HTMLResponse)
async def prayer_bar_update_city(
    request: Request,
    city: str = Form(...),
    country: str = Form(""),
) -> Response:
    default_city, default_country = default_campus_location()
    clean_city = " ".join(city.strip().split())[:48] or default_city
    clean_country = " ".join(country.strip().split())[:48] or default_country

    prayer_schedule = await get_today_prayer_times(city=clean_city, country=clean_country)
    response = templates.TemplateResponse(
        request=request,
        name="partials/prayer_bar.html",
        context={"prayer_schedule": prayer_schedule},
    )
    _set_location_cookies(response, clean_city, clean_country)
    return response


@app.get("/partials/slots-section", response_class=HTMLResponse)
def partials_slots_section(
    request: Request,
    filter: str = Query(default="all"),
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    active_filter = _normalize_filter(filter)
    slots = _today_slots(session, active_filter=active_filter)
    base_url = _request_origin(request)
    slot_cards = [_slot_card_context(slot, guest_id, base_url=base_url) for slot in slots]

    response = templates.TemplateResponse(
        request=request,
        name="partials/slots_section.html",
        context={"slot_cards": slot_cards, "active_filter": active_filter},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/partials/slots", response_class=HTMLResponse)
def partials_slots(
    request: Request,
    filter: str = Query(default="all"),
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    active_filter = _normalize_filter(filter)
    slots = _today_slots(session, active_filter=active_filter)
    base_url = _request_origin(request)
    slot_cards = [_slot_card_context(slot, guest_id, base_url=base_url) for slot in slots]

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_list.html",
        context={"slot_cards": slot_cards, "active_filter": active_filter},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/spots/{spot_id}", response_class=HTMLResponse)
def spot_detail(
    spot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    seed_today_if_empty(session)
    spot = session.get(Spot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="Spot not found")

    base_url = _request_origin(request)
    spot_url = f"{base_url}/spots/{spot_id}"
    qr_svg = generate_qr_svg(spot_url)

    slots = _today_slots(session, active_filter="all", spot_id=spot_id)
    slot_cards = [_slot_card_context(slot, guest_id, base_url=base_url) for slot in slots]

    response = templates.TemplateResponse(
        request=request,
        name="spot_detail.html",
        context={
            "guest_id": guest_id,
            "display_name": display_name,
            "today_label": date.today().strftime("%A, %b %-d"),
            "spot": spot,
            "spot_url": spot_url,
            "qr_svg": qr_svg,
            "slot_cards": slot_cards,
            "active_filter": "all",
        },
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.get("/partials/spots/{spot_id}/slots", response_class=HTMLResponse)
def partials_spot_slots(
    spot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    spot = session.get(Spot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="Spot not found")

    base_url = _request_origin(request)
    slots = _today_slots(session, active_filter="all", spot_id=spot_id)
    slot_cards = [_slot_card_context(slot, guest_id, base_url=base_url) for slot in slots]

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_list.html",
        context={"slot_cards": slot_cards, "active_filter": "all"},
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/spots/{spot_id}/toggle-status", response_class=HTMLResponse)
def toggle_spot_header_status(
    spot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    spot = session.get(Spot, spot_id)
    if spot is None:
        raise HTTPException(status_code=404, detail="Spot not found")

    spot.status = "busy" if spot.status == "clear" else "clear"
    session.add(spot)
    session.commit()
    session.refresh(spot)

    response = templates.TemplateResponse(
        request=request,
        name="partials/spot_header.html",
        context={"spot": spot},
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
    bringing_iftar: bool = Form(False),
    iftar_notes: str = Form(""),
    taraweeh_notes: str = Form(""),
    has_extra_mat: bool = Form(False),
    audience: str = Form("all"),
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

    # Interfaith rooms support walk-over meetup; makeshift spots support extra prayer mat
    if spot.spot_type == "interfaith_room":
        meetup_pt = walk_meetup_point.strip()[:80] or None
        meetup_tm = walk_meetup_time.strip()[:40] or None
        extra_mat = False
    else:
        meetup_pt = None
        meetup_tm = None
        extra_mat = bool(has_extra_mat)

    # Ramadan-aware notes for Maghrib (Iftar) and Taraweeh
    notes: str | None = None
    if clean_prayer == "Maghrib":
        cleaned_iftar = iftar_notes.strip()[:120]
        if cleaned_iftar:
            notes = cleaned_iftar
        elif bringing_iftar:
            notes = "Bringing dates & water to share for Iftar"
    elif clean_prayer == "Taraweeh":
        notes = taraweeh_notes.strip()[:120] or None
    else:
        notes = iftar_notes.strip()[:120] or None

    clean_audience = "sisters_only" if audience.strip() == "sisters_only" else "all"

    new_slot = JamaahSlot(
        spot_id=spot_id,
        prayer_name=clean_prayer,
        scheduled_time=scheduled_dt,
        walk_meetup_point=meetup_pt,
        walk_meetup_time=meetup_tm,
        has_extra_mat=extra_mat,
        iftar_notes=notes,
        audience=clean_audience,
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
        context=_slot_card_context(created_slot, guest_id, base_url=_request_origin(request)),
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
        context=_slot_card_context(updated_slot, guest_id, base_url=_request_origin(request)),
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
        context=_slot_card_context(updated_slot, guest_id, base_url=_request_origin(request)),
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
        context=_slot_card_context(updated_slot, guest_id, base_url=_request_origin(request)),
    )
    if needs_init:
        _set_guest_cookies(response, guest_id, display_name)
    return response


@app.post("/slots/{slot_id}/toggle-spot-status", response_class=HTMLResponse)
def toggle_spot_status(
    slot_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    guest_id, display_name, needs_init = _read_guest_identity(request)
    slot = _get_slot_with_relations(session, slot_id)
    if slot is None:
        raise HTTPException(status_code=404, detail="Jama'ah slot not found")

    spot = session.get(Spot, slot.spot_id)
    if spot is not None:
        spot.status = "busy" if spot.status == "clear" else "clear"
        session.add(spot)
        session.commit()
        session.expire_all()

    updated_slot = _get_slot_with_relations(session, slot_id)
    assert updated_slot is not None

    response = templates.TemplateResponse(
        request=request,
        name="partials/slot_card.html",
        context=_slot_card_context(updated_slot, guest_id, base_url=_request_origin(request)),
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
    cleaned = " ".join(display_name.split())[:MAX_DISPLAY_NAME_LEN].strip() or DEFAULT_DISPLAY_NAME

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
