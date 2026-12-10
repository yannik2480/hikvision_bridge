"""Access entries of door stations: from the access log and as access controller events.

A door station writes what is done to it into its access log too, as major type 3: a remote
login, its status read. The integration's own polling writes those every few seconds, and the
event stream posts them as access controller events, so they are dropped (#109); only the
door commands among them (remote open, close, held open or closed) are kept.

The log gives its times without a zone, in the device's wall clock; aiohikvision reads them
as UTC. :func:`zoned` puts the device's offset on them (#105). An access controller event
takes the name its log entry has (``door_unlocked``, ``exit_button``, ``acs_5_1`` for a code
without a name), and entries that come both ways are let through once (#105). The stream also
names the card of a card access; the log entries come without it.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import time
from typing import Any, Final

from aiohikvision.isapi.wire.feed import FeedFrame
from aiohikvision.services.intercom.access_log import (
    OPERATION,
    DoorEvent,
    access_event_of,
    frame_from_entry,
)

from .raw_events import CARD_KEY

STREAM_TYPE: Final = "accesscontrollerevent"
# How long an entry from one source holds back the same entry from the other.
SAME_ENTRY_SECONDS: Final = 120.0
MAX_REMEMBERED: Final = 256


def _whole(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def codes(frame: FeedFrame) -> tuple[int, int] | None:
    """The (major, minor) type of an access entry; None for other events."""
    major, minor = _whole(frame.extra.get("major")), _whole(frame.extra.get("minor"))
    return (major, minor) if major is not None and minor is not None else None


def is_own_operation(frame: FeedFrame) -> bool:
    """True for what is done to the device (a login, a status read), not at one of its doors."""
    found = codes(frame)
    return found is not None and found[0] == OPERATION and DoorEvent.of(*found) is None


def details(frame: FeedFrame) -> dict[str, Any]:
    """The door, codes and kind of access an entry names, for the bus and the event entity."""
    found = codes(frame)
    if found is None:
        return {}
    access = access_event_of(frame)
    return {
        "door": _whole(frame.extra.get("door")),
        "major": found[0],
        "minor": found[1],
        "access": access.kind.value if access is not None else None,
        "card": frame.extra.get(CARD_KEY),
    }


def named(frame: FeedFrame) -> FeedFrame:
    """An access controller event of the stream under the name and state of its log entry."""
    found = codes(frame)
    if found is None or frame.raw_type.lower() != STREAM_TYPE:
        return frame
    entry = frame_from_entry({"major": found[0], "minor": found[1]})
    if entry is None:
        return frame
    return replace(frame, raw_type=entry.raw_type, state=entry.state)


def zoned(frame: FeedFrame, offset: timedelta | None) -> FeedFrame:
    """The frame with its log time in the device's zone, when that is the time it means.

    A time read as UTC that lies about the device's offset away from when the entry came in
    was the device's wall clock; one that lies near it was UTC already and stays.
    """
    stamp = frame.device_time
    if stamp is None or not offset or stamp.utcoffset() != timedelta(0):
        return frame
    local = stamp.replace(tzinfo=timezone(offset))
    if abs(local - frame.received) < abs(stamp - frame.received):
        return replace(frame, device_time=local)
    return frame


def _wall(stamp: datetime) -> str:
    """The device's wall clock: the same for an entry from the stream and from the log."""
    return stamp.replace(tzinfo=None).isoformat(timespec="seconds")


class SameEntries:
    """Lets an access entry through once when the stream and the log both bring it.

    Entries of two doors in the same second are two entries; one that names no door may be
    either door's, so it counts as the same entry as one that names a door.
    """

    def __init__(self) -> None:
        self._seen: OrderedDict[tuple[int, int, str, int | None], tuple[str, float]] = OrderedDict()

    def first(self, source: str, frame: FeedFrame) -> bool:
        """False if another source brought this entry a moment ago."""
        found = codes(frame)
        if found is None or frame.device_time is None:
            return True
        door = _whole(frame.extra.get("door")) or None
        key = (*found, _wall(frame.device_time), door)
        now = time.monotonic()
        while self._seen and (
            len(self._seen) > MAX_REMEMBERED
            or next(iter(self._seen.values()))[1] + SAME_ENTRY_SECONDS < now
        ):
            self._seen.popitem(last=False)
        for other, (earlier, _) in self._seen.items():
            if (
                earlier != source
                and other[:3] == key[:3]
                and (door is None or other[3] is None or door == other[3])
            ):
                return False
        self._seen[key] = (source, now)
        self._seen.move_to_end(key)
        return True
