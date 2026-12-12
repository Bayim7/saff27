from datetime import datetime
from typing import Optional
from sqlmodel import Field, Relationship, SQLModel


class Spot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    spot_type: str = Field(default="interfaith_room")  # "interfaith_room" or "makeshift"
    location_notes: str = Field(default="")
    has_wudu: bool = Field(default=False)
    has_partition: bool = Field(default=False)
    status: str = Field(default="clear")  # "clear" or "busy"

    slots: list["JamaahSlot"] = Relationship(back_populates="spot")


class JamaahSlot(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    spot_id: int = Field(foreign_key="spot.id")
    prayer_name: str  # "Fajr", "Dhuhr", "Asr", "Maghrib", "Isha", "Taraweeh"
    scheduled_time: datetime
    walk_meetup_point: Optional[str] = Field(default=None)
    walk_meetup_time: Optional[str] = Field(default=None)
    has_extra_mat: bool = Field(default=False)
    iftar_notes: Optional[str] = Field(default=None)
    audience: str = Field(default="all")  # "all" or "sisters_only"
    created_by_guest_id: str

    spot: Optional[Spot] = Relationship(back_populates="slots")
    rsvps: list["RSVP"] = Relationship(back_populates="slot")


class RSVP(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    slot_id: int = Field(foreign_key="jamaahslot.id")
    guest_id: str = Field(index=True)
    display_name: str
    is_imam: bool = Field(default=False)
    running_late: bool = Field(default=False)

    slot: Optional[JamaahSlot] = Relationship(back_populates="rsvps")
