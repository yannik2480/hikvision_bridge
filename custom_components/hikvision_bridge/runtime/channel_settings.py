"""The adjustable settings of a channel: aiohikvision's, and those the bridge adds to them.

Added are the sensitivity of the motion detection and the date and name written over the
picture. The camera itself has them, so they are left out where only its recorder is reached.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from aiohikvision.isapi.wire.xmlview import RawDocument, parse
from aiohikvision.models.settings import SettingCapability
from aiohikvision.services.detections import _draws_polygon
from aiohikvision.services.settings import DOOR_STATION_SOURCES, SOURCES, Source
from aiohikvision.services.settings.motion import MOTION_PATH, parse_capabilities
from aiohikvision.services.write import VerifyMismatch

from .faults import Unsupported

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

_GRID = "MotionDetectionLayout/layout/gridMap"
_SENSITIVITY = "MotionDetectionLayout/sensitivityLevel"


@dataclass(frozen=True, slots=True)
class SteppedCapability(SettingCapability):
    """A range of which the device only takes every ``step``-th value, from the minimum on."""

    step: int = 1


async def _read_motion_capabilities(
    link: IsapiLink, channel_id: str
) -> dict[str, SettingCapability]:
    """Like the library's, with the step of the sensitivity, which the library leaves out.

    Cameras with a step of 20 answer 200 to a value in between and keep the old one.
    """
    path = f"{MOTION_PATH.format(channel=channel_id)}/capabilities"
    document = await link.read_xml(path, optional=True)
    found = parse_capabilities(document)
    level = document.first(_SENSITIVITY) if document is not None else None
    sensitivity = found.get("motion_sensitivity")
    if level is None or sensitivity is None:
        return found
    step = level.attrs.get("step", "")
    if step.isdecimal() and int(step) > 1:
        found["motion_sensitivity"] = SteppedCapability(
            sensitivity.key,
            minimum=sensitivity.minimum,
            maximum=sensitivity.maximum,
            step=int(step),
        )
    return found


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
        read_capabilities=_read_motion_capabilities,
        write=_write_sensitivity,
    ),
    "overlays": DOOR_STATION_SOURCES["overlays"],
}


def channel_sources() -> dict[str, Source]:
    """Every source of channel settings; asked for late, as image_fallback replaces one."""
    return {**SOURCES, **ADDED}
