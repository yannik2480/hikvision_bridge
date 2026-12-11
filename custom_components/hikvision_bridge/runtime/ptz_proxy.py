"""Zoom and focus of cameras behind older recorders, through the recorder's proxy calls (#101).

Older recorders (DS-7604NI-K1/4P, V3.4.103) answer ``/ISAPI/PTZCtrl/channels/<n>/capabilities``
as unsupported, although their web UI zooms and focuses motorized cameras behind them. Captured
from that web UI (2026-12-11):

- zoom: PUT ``/ISAPI/ContentMgmt/PTZCtrlProxy/channels/<n>/continuous`` with
  ``<PTZData><zoom>60</zoom></PTZData>`` (-60 to zoom out), then ``<zoom>0</zoom>`` to stop;
- focus: PUT ``/ISAPI/ContentMgmt/InputProxy/channels/<n>/video/focus`` with
  ``<FocusData><focus>60</focus></FocusData>`` (-60 the other way), then ``<focus>0</focus>``;
- autofocus: PUT ``/ISAPI/PTZCtrl/channels/<n>/onepushfoucs/start`` without a body (the
  misspelling is the device's).

The proxy capabilities say only that PTZ control is on for the channel, not whether the camera
has a motorized lens, so the buttons made from them start disabled.
"""

from __future__ import annotations

import asyncio
import contextlib

from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.services import media

from .faults import BridgeFault

CAPABILITIES = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/capabilities"
ZOOM = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/continuous"
FOCUS = "/ISAPI/ContentMgmt/InputProxy/channels/{channel}/video/focus"
AUTOFOCUS = "/ISAPI/PTZCtrl/channels/{channel}/onepushfoucs/start"
# The speed the recorder's web UI sends.
SPEED = 60

# Button direction -> (what moves, sign).
STEPS: dict[str, tuple[str, int]] = {
    "zoom_in": ("zoom", 1),
    "zoom_out": ("zoom", -1),
    "focus_plus": ("focus", 1),
    "focus_minus": ("focus", -1),
}


async def has_proxy_ptz(link: IsapiLink, channel: str) -> bool:
    """Whether the recorder offers PTZ control of a channel through its proxy calls."""
    caps = await link.read_xml(CAPABILITIES.format(channel=channel), optional=True)
    return caps is not None and caps.flag("enabled") is not False


def _document(what: str, speed: int) -> tuple[str, str]:
    if what == "zoom":
        return ZOOM, f"<PTZData><zoom>{speed}</zoom></PTZData>"
    return FOCUS, f"<FocusData><focus>{speed}</focus></FocusData>"


async def move_for(link: IsapiLink, channel: str, what: str, speed: int, seconds: float) -> None:
    """Zoom or focus at ``speed`` (-100 to 100) for ``seconds``, then stop: also on failure."""
    path, document = _document(what, speed)
    path = path.format(channel=channel)
    try:
        await link.write_xml(path, document)
        await asyncio.sleep(seconds)
    finally:
        with contextlib.suppress(BridgeFault):
            await link.write_xml(path, _document(what, 0)[1])


async def step(link: IsapiLink, channel: str, direction: str) -> None:
    """One press of a zoom or focus button, as long as a PTZ step of the library."""
    what, sign = STEPS[direction]
    await move_for(link, channel, what, sign * SPEED, media.STEP_SECONDS)


async def autofocus(link: IsapiLink, channel: str) -> None:
    """Let the camera focus once by itself."""
    await link.write_xml(AUTOFOCUS.format(channel=channel), "")
