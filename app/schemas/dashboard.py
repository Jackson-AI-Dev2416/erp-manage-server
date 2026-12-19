from typing import Literal

from pydantic import BaseModel

BirthdayReminderKind = Literal["day_before", "today"]


class BirthdayReminderItem(BaseModel):
    display_name: str
    kind: BirthdayReminderKind


class BirthdayReminderResponse(BaseModel):
    items: list[BirthdayReminderItem]
