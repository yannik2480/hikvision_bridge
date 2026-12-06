"""Bridge adapters for recording searches and the program-stream helpers in aiohikvision 0.2."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from aiohikvision.behaviours import Behaviours
from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.media.program_stream import (
    PACK_START,
    file_header,
    first_pts,
    for_ffmpeg,
    inspect_head,
    strip_header,
)
from aiohikvision.models.media import Recording as LibraryRecording
from aiohikvision.parsers.media import DOWNLOAD, download_document, read_time, starting_at
from aiohikvision.services.media import FULL_SEARCH_SECONDS, Recordings as LibraryRecordings

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

KINDS = ("continuous", "motion", "alarm", "event", "manual", "other")
_services: dict[IsapiLink, LibraryRecordings] = {}

__all__ = [
    "KINDS",
    "PACK_START",
    "Recording",
    "compact",
    "configure",
    "file_header",
    "first_pts",
    "fix_basis",
    "for_ffmpeg",
    "forget",
    "from_library",
    "inspect_head",
    "kind_of",
    "note_event",
    "open_download",
    "parse_time",
    "recent_search",
    "recorded_days",
    "search",
    "starting_at",
    "strip_header",
    "track_of",
    "wall_offset",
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


def forget(link: IsapiLink) -> None:
    """Drop the service of a link that is closed: a reloaded entry has a new link.

    The service holds its link, so a weak map would never let either go.
    """
    _services.pop(link, None)


def parse_time(text: str | None, wall: timedelta = timedelta(0)) -> datetime | None:
    return read_time(text, wall)


def compact(moment: datetime, wall: timedelta = timedelta(0)) -> str:
    return f"{moment.astimezone(UTC) + wall:%Y%m%dT%H%M%SZ}"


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
        "facedetection": "event",
        "humanrecognition": "event",
        "vehicledetection": "event",
        "eventtrigger": "event",
        "event": "event",
        "other": "other",
    }.get(last, "other")


def from_library(item: LibraryRecording, fallback_track: str = "") -> Recording:
    """The Bridge's view of a recording the library found: its kind in the Bridge's words."""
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
    return tuple(from_library(item, track) for item in found)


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
    return [from_library(item, track) for item in found]


def note_event(link: IsapiLink, received: datetime) -> None:
    """Keep the event timestamp for clock learning."""
    _service(link).note_event(received)


def fix_basis(link: IsapiLink, utc: bool | None) -> None:
    """Apply the integration's explicit recording clock option."""
    _service(link).fix_basis(utc=utc)


@asynccontextmanager
async def open_download(link: IsapiLink, playback_uri: str) -> AsyncIterator:
    async with link.open_stream(
        DOWNLOAD, method="GET", body=download_document(playback_uri)
    ) as response:
        yield response
