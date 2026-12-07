"""Door contacts of a door station, read from ISAPI ``/AccessControl/AcsWorkStatus`` (#105).

``magneticStatus`` holds one value per door. Hikvision's SDK calls 0 closed and 1 open; 2 to 4
report the wiring itself (short circuit, broken circuit, fault). Which of 0 and 1 a closed door
gives depends on the contact and how it is wired, so the options can turn the meaning round.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

PATH = "/ISAPI/AccessControl/AcsWorkStatus?format=json"
_CLOSED = 0
_OPEN = 1


def parse(text: str | None) -> tuple[int | None, ...] | None:
    """The contact value of each door (door 1 first); None where the answer holds none."""
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    status = data.get("AcsWorkStatus") if isinstance(data, dict) else None
    values = status.get("magneticStatus") if isinstance(status, dict) else None
    if not isinstance(values, list) or not values:
        return None
    return tuple(
        value if isinstance(value, int) and not isinstance(value, bool) else None
        for value in values
    )


async def read(link: IsapiLink) -> tuple[int | None, ...] | None:
    """The door contacts the device reports; None where it has no such status."""
    return parse(await link.read_text(PATH, optional=True))


def is_open(values: tuple[int | None, ...] | None, door_no: int, inverted: bool) -> bool | None:
    """Whether the door is open; None while the contact reads neither open nor closed."""
    if values is None or not 1 <= door_no <= len(values):
        return None
    value = values[door_no - 1]
    if value not in (_CLOSED, _OPEN):
        return None
    return (value == _OPEN) != inverted
