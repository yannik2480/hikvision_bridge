"""Door contacts and door modes of a door station, from ISAPI ``/AccessControl/AcsWorkStatus``.

``magneticStatus`` holds one value per door (#105). Hikvision's SDK calls 0 closed and 1 open;
2 to 4 report the wiring itself (short circuit, broken circuit, fault). Which of 0 and 1 a closed
door gives depends on the contact and how it is wired, so the options can turn the meaning round.
``doorStatus`` says whether a door follows its lock or is held open.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from aiohikvision.services.intercom.access_log import DoorMode
from aiohikvision.services.intercom.door_mode import parse_door_modes

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

PATH = "/ISAPI/AccessControl/AcsWorkStatus?format=json"
_CLOSED = 0
_OPEN = 1


def _status(text: str | None) -> dict[str, Any]:
    """The body of the working status; empty where the answer is none."""
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    status = data.get("AcsWorkStatus") if isinstance(data, dict) else None
    return status if isinstance(status, dict) else {}


def parse(text: str | None) -> tuple[int | None, ...] | None:
    """The contact value of each door (door 1 first); None where the answer holds none."""
    values = _status(text).get("magneticStatus")
    if not isinstance(values, list) or not values:
        return None
    return tuple(
        value if isinstance(value, int) and not isinstance(value, bool) else None
        for value in values
    )


def parse_modes(text: str | None) -> dict[int, DoorMode | None]:
    """The mode of each door the answer lists; None for a door whose mode it does not say."""
    status = _status(text)
    listed = status.get("doorStatus")
    if not isinstance(listed, list):
        return {}
    modes = parse_door_modes({"AcsWorkStatus": status})
    return {door: modes.get(door) for door in range(1, len(listed) + 1)}


async def read(link: IsapiLink) -> str | None:
    """The working status as the device writes it; None where it has none."""
    return await link.read_text(PATH, optional=True)


def is_open(values: tuple[int | None, ...] | None, door_no: int, inverted: bool) -> bool | None:
    """Whether the door is open; None while the contact reads neither open nor closed."""
    if values is None or not 1 <= door_no <= len(values):
        return None
    value = values[door_no - 1]
    if value not in (_CLOSED, _OPEN):
        return None
    return (value == _OPEN) != inverted
