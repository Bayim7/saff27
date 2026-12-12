from io import BytesIO
from urllib.parse import quote

import qrcode
import qrcode.image.svg

from app.models import JamaahSlot, RSVP


def format_slot_time(slot: JamaahSlot) -> str:
    return slot.scheduled_time.strftime("%H:%M")


def build_share_payload(
    slot: JamaahSlot,
    rsvps: list[RSVP],
    base_url: str,
) -> dict[str, str]:
    """Build a concise student-friendly invite message and WhatsApp share URL."""
    attendee_count = len(rsvps)
    has_imam = any(r.is_imam for r in rsvps)

    if attendee_count >= 2:
        status_line = f"27× Unlocked · {attendee_count} going"
    elif attendee_count == 1:
        status_line = "Needs 1 more for 27×"
    else:
        status_line = "0 going — be the first for 27×"

    imam_line = "Imam confirmed" if has_imam else "Imam needed"
    spot_name = slot.spot.name if slot.spot else "Campus Prayer Spot"
    time_str = format_slot_time(slot)

    origin = base_url.rstrip("/")
    target_url = f"{origin}/spots/{slot.spot_id}" if slot.spot_id else f"{origin}/"

    audience_suffix = " (Sisters Only)" if getattr(slot, "audience", "all") == "sisters_only" else ""
    lines = [
        f"Saff27 · {slot.prayer_name} Jama'ah at {time_str}{audience_suffix}",
        f"Spot: {spot_name}",
    ]

    if slot.walk_meetup_point:
        meetup = slot.walk_meetup_point
        if slot.walk_meetup_time:
            meetup = f"{meetup}, {slot.walk_meetup_time}"
        lines.append(f"Walk meetup: {meetup}")

    if slot.has_extra_mat:
        lines.append("Extra prayer mat available")

    if slot.iftar_notes:
        if slot.prayer_name == "Maghrib":
            lines.append(f"Iftar: {slot.iftar_notes}")
        elif slot.prayer_name == "Taraweeh":
            lines.append(f"Taraweeh: {slot.iftar_notes}")
        else:
            lines.append(f"Note: {slot.iftar_notes}")

    lines.append(f"Status: {status_line} ({imam_line})")
    lines.append(f"Join in 1 tap: {target_url}")

    message = "\n".join(lines)
    whatsapp_url = f"https://wa.me/?text={quote(message, safe='')}"
    return {
        "message": message,
        "whatsapp_url": whatsapp_url,
    }


def generate_qr_svg(url: str) -> str:
    """Generate a high-contrast, responsive inline SVG QR code for phone-to-phone scanning."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)

    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = BytesIO()
    img.save(buffer)
    svg_text = buffer.getvalue().decode("utf-8")

    # Ensure responsive sizing inside mobile QR modal
    svg_text = svg_text.replace(
        "<svg ",
        '<svg class="h-56 w-56 max-w-full" role="img" aria-label="QR code for this campus prayer spot" ',
        1,
    )
    return svg_text
