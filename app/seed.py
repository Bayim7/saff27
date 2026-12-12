from datetime import date, datetime, time, timedelta, timezone
from sqlmodel import Session, delete, select

from app.models import JamaahSlot, RSVP, Spot


def _today_bounds() -> tuple[datetime, datetime]:
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return start, end


def _get_or_create_spot(
    session: Session,
    *,
    name: str,
    spot_type: str,
    location_notes: str,
    has_wudu: bool,
    has_partition: bool,
    status: str = "clear",
) -> Spot:
    existing = session.exec(select(Spot).where(Spot.name == name)).first()
    if existing is not None:
        return existing
    spot = Spot(
        name=name,
        spot_type=spot_type,
        location_notes=location_notes,
        has_wudu=has_wudu,
        has_partition=has_partition,
        status=status,
    )
    session.add(spot)
    session.flush()
    return spot


def seed_today_if_empty(session: Session) -> bool:
    """Ensure today has 3 realistic upcoming Jama'ah slots. Returns True if seeded."""
    start, end = _today_bounds()
    existing_today = session.exec(
        select(JamaahSlot)
        .where(JamaahSlot.scheduled_time >= start)
        .where(JamaahSlot.scheduled_time < end)
        .limit(1)
    ).first()
    if existing_today is not None:
        return False

    today = datetime.now(timezone.utc).date()

    interfaith_room = _get_or_create_spot(
        session,
        name="KHG Prayer Room",
        spot_type="interfaith_room",
        location_notes="KHG Dorm Mengerstrasse · Open 07:00–17:00 (resident needed after hours)· Wudu in                             hallway restroom · Prayer garments available",
        has_wudu=True,
        has_partition=True,
        status="clear",
    )
    library_corner = _get_or_create_spot(
        session,
        name="Learning Centre Ground Floor — Quiet Corner",
        spot_type="makeshift",
        location_notes="Ground floor behind shelves on the right · Open 08:00–20:00 · Nearest wudu: Ground                             floor restrooms by stairs",
        has_wudu=False,
        has_partition=False,
        status="clear",
    )

    assert interfaith_room.id is not None
    assert library_corner.id is not None

    # 1. Dhuhr — 1 attendee so judges can immediately unlock 27x by clicking Join
    dhuhr = JamaahSlot(
        spot_id=interfaith_room.id,
        prayer_name="Dhuhr",
        scheduled_time=datetime.combine(today, time(13, 15), tzinfo=timezone.utc),
        walk_meetup_point="Library Main Entrance",
        walk_meetup_time="5 mins before",
        has_extra_mat=False,
        iftar_notes=None,
        created_by_guest_id="seed-ibnbattuta",
    )
    # 2. Asr — makeshift spot with extra mat, 2 attendees (27x unlocked)
    asr = JamaahSlot(
        spot_id=library_corner.id,
        prayer_name="Asr",
        scheduled_time=datetime.combine(today, time(14, 30), tzinfo=timezone.utc),
        walk_meetup_point=None,
        walk_meetup_time=None,
        has_extra_mat=True,
        iftar_notes=None,
        created_by_guest_id="seed-salahuddin",
    )
    # 3. Maghrib — interfaith room with iftar notes, 3 attendees (27x unlocked)
    maghrib = JamaahSlot(
        spot_id=interfaith_room.id,
        prayer_name="Maghrib",
        scheduled_time=datetime.combine(today, time(16, 15), tzinfo=timezone.utc),
        walk_meetup_point=None,
        walk_meetup_time=None,
        has_extra_mat=False,
        iftar_notes="Bringing dates & water to share",
        created_by_guest_id="seed-ibnsina",
    )

    session.add_all([dhuhr, asr, maghrib])
    session.flush()

    assert dhuhr.id is not None
    assert asr.id is not None
    assert maghrib.id is not None

    rsvps = [
        # Dhuhr (1 attendee -> "Needs 1 more for 27×")
        RSVP(
            slot_id=dhuhr.id,
            guest_id="seed-ibnbattuta",
            display_name="Ibn Battuta",
            is_imam=True,
            running_late=False,
        ),
        # Asr (2 attendees -> "27× Unlocked · 2 going")
        RSVP(
            slot_id=asr.id,
            guest_id="seed-salahuddin",
            display_name="Salahuddin A.",
            is_imam=False,               #criteria for Imam
            running_late=False,
        ),
        RSVP(
            slot_id=asr.id,
            guest_id="seed-ibnsina",
            display_name="Ibn Sina",
            is_imam=False,
            running_late=False,
        ),
        # Maghrib (3 attendees -> "27× Unlocked · 3 going")
        RSVP(
            slot_id=maghrib.id,
            guest_id="seed-ghazali",
            display_name="Al-Ghazali",
            is_imam=True,
            running_late=False,
        ),
        RSVP(
            slot_id=maghrib.id,
            guest_id="seed-alfihri",
            display_name="F. AlFihri",
            is_imam=False,
            running_late=False,
        ),
        RSVP(
            slot_id=maghrib.id,
            guest_id="seed-aladawiyya",
            display_name="R. Al-Adawiyya",
            is_imam=False,
            running_late=False,
        ),
    ]
    session.add_all(rsvps)
    session.commit()
    return True


def reset_demo_data(session: Session) -> None:
    """Clear all rows and re-seed fresh demo slots for today."""
    session.exec(delete(RSVP))
    session.exec(delete(JamaahSlot))
    session.exec(delete(Spot))
    session.commit()
    seed_today_if_empty(session)


