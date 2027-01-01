"""The adjustable settings of a channel: aiohikvision's, and those the bridge adds to them.

Added are the sensitivity of the motion detection and the date and name written over the
picture. The camera itself has them, so they are left out where only its recorder is reached.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from aiohikvision.isapi.wire.xmlview import RawDocument, parse
from aiohikvision.services.detections import _draws_polygon
from aiohikvision.services.settings import DOOR_STATION_SOURCES, SOURCES, Source
from aiohikvision.services.settings.motion import MOTION_PATH
from aiohikvision.services.write import VerifyMismatch

from .faults import Unsupported

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

_GRID = "MotionDetectionLayout/layout/gridMap"


async def _write_sensitivity(
    link: IsapiLink, channel_id: str, _key: str, field: str, value: str
) -> None:
    """Change the sensitivity and keep the area drawn on the camera.

    Some cameras hold a polygon but answer with a grid, which would replace the polygon when
    written back. Detections.switch looks after that, the library's own write of this setting
    does not. Recheck when bumping aiohikvision.
    """
    path = MOTION_PATH.format(channel=channel_id)
    raw = RawDocument((await link.call("GET", path)).text)
    if not raw.set(field, value):
        raise Unsupported(f"{path} has no element {field}")
    if await _draws_polygon(link, path, parse(raw.text)):
        raw.set("regionType", "region")
        raw.set(_GRID, "0" * len(raw.get(_GRID) or ""))
    await link.write_xml(path, raw.text)
    if RawDocument((await link.call("GET", path)).text).get(field) != value:
        raise VerifyMismatch(f"{field} did not stick", 200, "verify", element=field)


_MOTION = DOOR_STATION_SOURCES["motion"]

ADDED: dict[str, Source] = {
    # Motion detection itself is switched by its detection switch.
    "motion": replace(
        _MOTION,
        settings=tuple(
            replace(spec, enabled_default=False)
            for spec in _MOTION.settings
            if spec.key == "motion_sensitivity"
        ),
        write=_write_sensitivity,
    ),
    "overlays": DOOR_STATION_SOURCES["overlays"],
}


def channel_sources() -> dict[str, Source]:
    """Every source of channel settings; asked for late, as image_fallback replaces one."""
    return {**SOURCES, **ADDED}
