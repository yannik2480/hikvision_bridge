"""Detections read from the recorder's own event log (ISAPI ``/ContentMgmt/logSearch``).

A recorder that records around the clock files nothing about events in its video files, so the
kind of a recording says nothing. Its log still has every detection with a start and a stop and
the channel, for as long as the log is kept. Those entries look like
``log.hikvision.com/Alarm/motionStart/2`` with the device's own clock in ``StartDateTime`` and a
free text (in the device language) that may say what was seen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import re
import time
from typing import TYPE_CHECKING
import uuid

from aiohikvision.isapi.wire.scrub import scrubbed_logger
from defusedxml import ElementTree

from .faults import BridgeFault
from .recordings import parse_time, wall_offset

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

_LOGGER = scrubbed_logger(__name__)

PATH = "/ISAPI/ContentMgmt/logSearch"
NAMESPACE = "http://www.isapi.org/ver20/XMLSchema"
# Detections only: the rest of the log is mostly file bookkeeping.
FILTER = "log.std-cgi.com/Alarm"
PAGE = 100
MAX_PAGES = 10
# A detection with no stop in the log yet lasts until now, but at most this long.
OPEN_LIMIT = timedelta(minutes=10)
# The panel asks again every minute; the log is read at most this often per span.
CACHE_SECONDS = 20.0
# A device that does not answer the search is left alone for this long.
RETRY_SECONDS = 600.0

# The detection named in the log -> the kind the panel knows.
_NAMES = {
    "motion": "motion",
    "vmd": "motion",
    "pir": "pir",
    "linedetection": "line_crossing",
    "crossline": "line_crossing",
    "fielddetection": "intrusion",
    "intrusion": "intrusion",
    "regionentrance": "region_entrance",
    "regionexiting": "region_exiting",
    "regionexit": "region_exiting",
    "tamper": "tamper",
    "videotampering": "tamper",
    "scenechange": "scene_change",
}
# Words of the free text (any language the device speaks) for what was seen.
_PERSON = ("osob", "człowiek", "human", "person", "people")
_VEHICLE = ("pojazd", "samoch", "vehicle", "car")
_STEP = re.compile(r"(.+?)(start|stop|begin|end)", re.IGNORECASE)
_STARTS = ("start", "begin")

_failed: dict[IsapiLink, float] = {}
_cache: dict[tuple[IsapiLink, str, str], tuple[float, list[Detection]]] = {}
_CACHE_KEPT = 16


@dataclass(frozen=True, slots=True)
class Detection:
    """One detection with its start and end, on a channel (None if the log names none)."""

    channel: int | None
    kind: str
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class _Entry:
    channel: int | None
    name: str
    begins: bool | None
    moment: datetime
    text: str


def _stamp(moment: datetime, wall: timedelta) -> str:
    return f"{moment.astimezone(UTC) + wall:%Y-%m-%dT%H:%M:%SZ}"


def _body(start: datetime, end: datetime, position: int, wall: timedelta) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<CMSearchDescription version="2.0" xmlns="{NAMESPACE}">'
        f"<searchID>{{{str(uuid.uuid4()).upper()}}}</searchID>"
        "<timeSpanList><timeSpan>"
        f"<startTime>{_stamp(start, wall)}</startTime><endTime>{_stamp(end, wall)}</endTime>"
        "</timeSpan></timeSpanList>"
        f"<maxResults>{PAGE}</maxResults>"
        f"<searchResultPostion>{position}</searchResultPostion>"
        f"<metaId>{FILTER}</metaId>"
        "</CMSearchDescription>"
    )


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _kind(name: str, text: str) -> str:
    kind = _NAMES.get(name.lower(), "event")
    if kind == "motion":
        seen = text.lower()
        if any(word in seen for word in _PERSON):
            return "target_human"
        if any(word in seen for word in _VEHICLE):
            return "target_vehicle"
    return kind


def parse_page(text: str, wall: timedelta) -> tuple[list[_Entry], int, bool]:
    """Entries of one answer, how many items it held, and whether the device has more."""
    root = ElementTree.fromstring(text)
    entries: list[_Entry] = []
    items = 0
    more = False
    for node in root.iter():
        tag = _local(node.tag)
        if tag == "responseStatusStrg":
            more = (node.text or "").strip().upper() == "MORE"
        elif tag == "logDescriptor":
            items += 1
            fields = {_local(child.tag): (child.text or "").strip() for child in node}
            parts = fields.get("metaId", "").strip("/").split("/")
            if len(parts) < 3 or parts[1].lower() != "alarm":
                continue
            moment = parse_time(fields.get("StartDateTime"), wall)
            if moment is None:
                continue
            step = _STEP.fullmatch(parts[2])
            name = step.group(1) if step else parts[2]
            begins = step.group(2).lower() in _STARTS if step else None
            channel = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else None
            entries.append(
                _Entry(channel, name, begins, moment, fields.get("additionInformation", ""))
            )
    return entries, items, more


def pair(entries: list[_Entry], start: datetime, end: datetime, now: datetime) -> list[Detection]:
    """Join the starts and stops of each detection into spans inside ``start``..``end``."""
    found: list[Detection] = []
    opened: dict[tuple[int | None, str], _Entry] = {}
    for entry in sorted(entries, key=lambda e: e.moment):
        key = (entry.channel, entry.name.lower())
        if entry.begins is None:
            # A detection the log files as one moment.
            found.append(
                Detection(entry.channel, _kind(entry.name, entry.text), entry.moment, entry.moment)
            )
        elif entry.begins:
            # A second start without a stop: the first one is closed where the next begins.
            if previous := opened.pop(key, None):
                found.append(_span(previous, entry.moment))
            opened[key] = entry
        elif previous := opened.pop(key, None):
            found.append(_span(previous, entry.moment))
        else:
            # The start was before the span asked for.
            found.append(
                Detection(
                    entry.channel, _kind(entry.name, entry.text), start, max(entry.moment, start)
                )
            )
    limit = min(end, now)
    for entry in opened.values():
        found.append(_span(entry, limit, still_open=True))
    return sorted(found, key=lambda d: d.start)


def _span(entry: _Entry, until: datetime, still_open: bool = False) -> Detection:
    kind = _kind(entry.name, entry.text)
    if still_open:
        until = min(until, entry.moment + OPEN_LIMIT)
    return Detection(entry.channel, kind, entry.moment, max(until, entry.moment))


async def detections(
    link: IsapiLink, start: datetime, end: datetime, now: datetime | None = None
) -> list[Detection]:
    """Detections of a recorder (all channels) between two moments; empty if it can't tell."""
    clock = time.monotonic()
    if _failed.get(link, 0.0) > clock:
        return []
    key = (link, start.isoformat(), end.isoformat())
    if (cached := _cache.get(key)) and clock - cached[0] < CACHE_SECONDS:
        return cached[1]
    entries: list[_Entry] = []
    try:
        wall = await wall_offset(link)
        for page in range(MAX_PAGES):
            reply = await link.call("POST", PATH, body=_body(start, end, page * PAGE, wall))
            got, items, more = parse_page(reply.text, wall)
            entries += got
            if not more or not items:
                break
    except (BridgeFault, ElementTree.ParseError, ValueError) as err:
        _LOGGER.debug("No event log from the recorder: %s", err)
        _failed[link] = clock + RETRY_SECONDS
        return []
    found = pair(entries, start, end, now or datetime.now(UTC))
    if len(_cache) >= _CACHE_KEPT:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (clock, found)
    return found


def forget(link: IsapiLink) -> None:
    """Drop what is kept of a link that is closed."""
    _failed.pop(link, None)
    for key in [k for k in _cache if k[0] is link]:
        del _cache[key]
