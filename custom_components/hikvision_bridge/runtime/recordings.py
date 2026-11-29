"""Bridge adapters for recording searches and the program-stream helpers in aiohikvision 0.2."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from aiohikvision.behaviours import Behaviours
from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.media.program_stream import (
    HEADER_MAGIC,
    PACK_START,
    MediaHead,
    file_header,
    first_pts,
    for_ffmpeg,
    inspect_head,
    strip_header,
)
from aiohikvision.models.media import Recording as LibraryRecording
from aiohikvision.parsers.media import (
    parse_days as _parse_days,
    parse_search,
    read_time,
    starting_at,
)
from aiohikvision.services.media import (
    FULL_SEARCH_SECONDS,
    Recordings as LibraryRecordings,
    basis_from_events,
    basis_of,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

SEARCH_PATH = "/ISAPI/ContentMgmt/search"
DOWNLOAD_PATH = "/ISAPI/ContentMgmt/download"
DAYS_PATH = "/ISAPI/ContentMgmt/record/tracks/{track}/dailyDistribution"
TIME_PATH = "/ISAPI/System/time"
PAGE_SIZE = 50
MAX_RESULTS = 2000
KINDS = ("continuous", "motion", "alarm", "event", "manual", "other")
_services: dict[IsapiLink, LibraryRecordings] = {}

__all__ = [
    "DAYS_PATH",
    "DOWNLOAD_PATH",
    "FULL_SEARCH_SECONDS",
    "HEADER_MAGIC",
    "KINDS",
    "MAX_RESULTS",
    "PACK_START",
    "PAGE_SIZE",
    "SEARCH_PATH",
    "TIME_PATH",
    "MediaHead",
    "Recording",
    "basis_from_events",
    "basis_of",
    "compact",
    "configure",
    "file_header",
    "first_pts",
    "fix_basis",
    "for_ffmpeg",
    "inspect_head",
    "kind_of",
    "learn_basis",
    "note_event",
    "open_download",
    "parse_days",
    "parse_results",
    "parse_time",
    "recent_search",
    "recorded_days",
    "search",
    "starting_at",
    "strip_header",
    "track_of",
    "wall_offset",
    "wall_offset_of",
]


@dataclass(frozen=True, slots=True)
class Recording:
    track: str
    start: datetime
    end: datetime
    kind: str
    playback_uri: str
    name: str | None = None
    size: int | None = None
    locked: bool = False

    @property
    def duration(self) -> timedelta:
        return self.end - self.start


def _service(link: IsapiLink) -> LibraryRecordings:
    if link not in _services:
        _services[link] = LibraryRecordings(link, Behaviours())
    return _services[link]


def configure(link: IsapiLink, behaviours: Behaviours) -> None:
    """Give the library service the device's resolved behaviour rules."""
    _services[link] = LibraryRecordings(link, behaviours)


def parse_time(text: str | None, wall: timedelta = timedelta(0)) -> datetime | None:
    return read_time(text, wall)


def compact(moment: datetime, wall: timedelta = timedelta(0)) -> str:
    return f"{moment.astimezone(UTC) + wall:%Y%m%dT%H%M%SZ}"


def wall_offset_of(local_time: str | None, now: datetime) -> timedelta:
    try:
        wall = datetime.fromisoformat((local_time or "").strip()[:19]).replace(tzinfo=UTC)
    except ValueError:
        return timedelta(0)
    quarter = 15 * 60
    return timedelta(seconds=round((wall - now).total_seconds() / quarter) * quarter)


async def wall_offset(link: IsapiLink) -> timedelta:
    return await _service(link).wall_offset()


def track_of(channel_id: str) -> str:
    return f"{int(channel_id) * 100 + 1}" if channel_id.isdigit() else "101"


def kind_of(descriptor: str | None) -> str:
    last = descriptor.rstrip("/").rsplit("/", 1)[-1].lower() if descriptor else ""
    return {
        "timing": "continuous",
        "time": "continuous",
        "cmr": "continuous",
        "continuous": "continuous",
        "motion": "motion",
        "vmd": "motion",
        "alarm": "alarm",
        "alarminput": "alarm",
        "io": "alarm",
        "manual": "manual",
        "command": "manual",
        "smart": "event",
        "vca": "event",
        "allevent": "event",
        "linedetection": "event",
        "fielddetection": "event",
        "regionentrance": "event",
        "regionexiting": "event",
        "event": "event",
        "other": "other",
    }.get(last, "other")


def parse_results(
    document, fallback_track: str, wall: timedelta = timedelta(0)
) -> tuple[list[Recording], bool]:
    found, more = parse_search(document, wall)
    return [
        Recording(
            item.track or fallback_track,
            item.start,
            item.end,
            kind_of(item.kind),
            item.uri,
            name=item.name,
            size=item.size,
            locked=item.locked,
        )
        for item in found
    ], more


def parse_days(document) -> list[int] | None:
    if document is None or not document.all("dayList/day"):
        return None
    return list(_parse_days(document))


def _from_library(item: LibraryRecording, fallback_track: str = "") -> Recording:
    return Recording(
        item.track or fallback_track,
        item.start,
        item.end,
        kind_of(item.kind),
        item.uri,
        name=item.name,
        size=item.size,
        locked=item.locked,
    )


async def recorded_days(
    link: IsapiLink, track: str, year: int, month: int
) -> tuple[int, ...] | None:
    return await _service(link).days(track, year, month)


async def search(
    link: IsapiLink, track: str, start: datetime, end: datetime
) -> tuple[Recording, ...]:
    found = await _service(link).search(track, start, end)
    return tuple(_from_library(item, track) for item in found)


async def recent_search(
    link: IsapiLink, track: str, start: datetime, end: datetime, fresh: bool = False
) -> list[Recording]:
    async def search_for_cache(
        search_track: str, search_start: datetime, search_end: datetime
    ) -> tuple[LibraryRecording, ...]:
        found = await search(link, search_track, search_start, search_end)
        return tuple(
            LibraryRecording(
                item.track,
                item.start,
                item.end,
                item.playback_uri,
                item.kind,
                item.size,
                item.name,
                item.locked,
            )
            for item in found
        )

    found = await _service(link).recent_search(
        track,
        start,
        end,
        fresh=fresh,
        full_search_seconds=FULL_SEARCH_SECONDS,
        searcher=search_for_cache,
    )
    return [_from_library(item, track) for item in found]


def note_event(link: IsapiLink, received: datetime) -> None:
    """Keep the event timestamp for clock learning."""
    _service(link).note_event(received)


def fix_basis(link: IsapiLink, utc: bool | None) -> None:
    """Apply the integration's explicit recording clock option."""
    _service(link).fix_basis(utc=utc)


async def learn_basis(link: IsapiLink, track: str) -> None:
    """Ask the library service to refresh its learned search clock."""
    await _service(link).learn_basis(track)


@asynccontextmanager
async def open_download(link: IsapiLink, playback_uri: str) -> AsyncIterator:
    async with link.open_stream(
        DOWNLOAD_PATH, method="POST", body=_download_document(playback_uri)
    ) as response:
        yield response


def _download_document(playback_uri: str) -> str:
    return f"<downloadRequest><playbackURI>{escape(playback_uri)}</playbackURI></downloadRequest>"
