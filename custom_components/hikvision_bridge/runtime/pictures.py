"""Pictures a recorder kept at a moment: the pictures of single detections in the clip list (#133).

Beside the video tracks of a channel (101 and 102 for channel 1) recorders keep a picture track
(103): pictures taken on a schedule every few seconds or when a detection fires, as the
device's capture settings say. The search for recordings finds them too, with an ``http``
playback address of the device's own; the picture is read with a GET of that address's path.

A card of a detection in a continuous recording shows the picture closest to the detection's
start. That costs a search and a small picture, not a playback slot of the recorder.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re
import time
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from aiohikvision.isapi.wire.scrub import scrubbed_logger

from . import recordings
from .faults import BridgeFault, Unsupported, detail

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

_LOGGER = scrubbed_logger(__name__)

# Pictures searched around a moment: one taken just before still shows the scene, the picture
# of the detection itself comes a moment after its start.
BEFORE = timedelta(seconds=2)
AFTER = timedelta(seconds=20)
# A device that cannot search or serve pictures is left alone for this long.
RETRY_SECONDS = 600.0
# The path and query of a picture's playback address, as recorders write it.
_PATH = re.compile(r"^/(?:picture/)?Streaming/tracks/\d+/?$", re.IGNORECASE)
_QUERY = re.compile(r"^[A-Za-z0-9_.=&%:+-]*$")

_failed: dict[IsapiLink, float] = {}


def picture_track(track: str) -> str | None:
    """The picture track beside a video track: 101 -> 103, 3302 -> 3303; None for other tracks."""
    if not track.isdigit() or int(track) % 100 not in (1, 2):
        return None
    return str(int(track) // 100 * 100 + 3)


def picture_path(playback_uri: str) -> str | None:
    """The path to GET a picture of a search at, or None if the address is no picture's."""
    parts = urlsplit(playback_uri.replace("&amp;", "&"))
    if parts.scheme.lower() not in ("http", "https") or not _PATH.match(parts.path):
        return None
    if not _QUERY.match(parts.query):
        return None
    return f"{parts.path}?{parts.query}" if parts.query else parts.path


async def picture_at(
    link: IsapiLink, track: str, moment: datetime, now: datetime | None = None
) -> bytes | None:
    """The picture the device kept closest to ``moment`` on the track's channel.

    ``b""`` when the device has none there (for good: the moment is past the search window),
    None when it cannot tell now: the search or the read failed, or the moment is too recent
    for its pictures to be stored yet.
    """
    clock = time.monotonic()
    pictures = picture_track(track)
    if pictures is None or _failed.get(link, 0.0) > clock:
        return None
    try:
        found = await recordings.search(link, pictures, moment - BEFORE, moment + AFTER)
    except BridgeFault as err:
        _LOGGER.debug("No picture search on track %s: %s", pictures, detail(err))
        _failed[link] = clock + RETRY_SECONDS
        return None
    candidates = [(item, path) for item in found if (path := picture_path(item.playback_uri))]
    if not candidates:
        settled = moment + AFTER < (now or datetime.now(UTC))
        return b"" if settled else None
    _item, path = min(candidates, key=lambda pair: abs(pair[0].start - moment))
    try:
        reply = await link.read_bytes(path)
    except Unsupported as err:
        _LOGGER.debug("Pictures of track %s cannot be read: %s", pictures, detail(err))
        _failed[link] = clock + RETRY_SECONDS
        return None
    except BridgeFault as err:
        _LOGGER.debug("Picture of track %s not read for now: %s", pictures, detail(err))
        return None
    if not reply.content_type.lower().startswith("image/") and not reply.body.startswith(
        b"\xff\xd8"
    ):
        return b""
    return reply.body


def forget(link: IsapiLink) -> None:
    """Drop what is kept of a link that is closed."""
    _failed.pop(link, None)
