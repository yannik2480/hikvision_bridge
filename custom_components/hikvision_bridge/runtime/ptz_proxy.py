"""PTZ and focus of cameras behind recorders that only take proxy calls (#101, #125).

Older recorders (DS-7604NI-K1/4P, V3.4.103) answer ``/ISAPI/PTZCtrl/channels/<n>/capabilities``
as unsupported, although their web UI zooms and focuses motorized cameras behind them. Captured
from that web UI (2026-12-11):

- zoom: PUT ``/ISAPI/ContentMgmt/PTZCtrlProxy/channels/<n>/continuous`` with
  ``<PTZData><zoom>60</zoom></PTZData>`` (-60 to zoom out), then ``<zoom>0</zoom>`` to stop;
- focus: PUT ``/ISAPI/ContentMgmt/InputProxy/channels/<n>/video/focus`` with
  ``<FocusData><focus>60</focus></FocusData>`` (-60 the other way), then ``<focus>0</focus>``;
- autofocus: PUT ``/ISAPI/PTZCtrl/channels/<n>/onepushfoucs/start`` without a body (the
  misspelling is the device's).

Pan and tilt go to the same address as the zoom, with ``<pan>60</pan><tilt>0</tilt>``: the
vendor's ISAPI guide and web SDK move the cameras behind a recorder that way, and call a preset
with PUT ``.../PTZCtrlProxy/channels/<n>/presets/<preset>/goto`` (#125).

The proxy capabilities do not say whether the camera can move or has a motorized lens, so the
buttons made from them start disabled. Their ``enabled`` says little too: a DS-7808NB-K2/8P answers
``false`` for a pan/tilt camera it moves in its own live view (#125).
"""

from __future__ import annotations

import asyncio
import contextlib

from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.models.media import Preset
from aiohikvision.parsers.media import parse_presets
from aiohikvision.services import media

from .faults import BridgeFault, DeviceRejected, Unsupported

# The usual PTZ request of a channel, which these recorders refuse.
DIRECT_CAPABILITIES = "/ISAPI/PTZCtrl/channels/{channel}/capabilities"
CAPABILITIES = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/capabilities"
MOVE = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/continuous"
PRESETS = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/presets"
PRESET = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/presets/{preset}/goto"
FOCUS = "/ISAPI/ContentMgmt/InputProxy/channels/{channel}/video/focus"
AUTOFOCUS = "/ISAPI/PTZCtrl/channels/{channel}/onepushfoucs/start"
# Where the ISAPI guide has the autofocus of a camera behind a recorder.
AUTOFOCUS_PROXY = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/{channel}/onepushfoucs/start"
# The speed the recorder's web UI sends.
SPEED = 60

# Button direction -> (what moves, sign).
STEPS: dict[str, tuple[str, int]] = {
    "pan_left": ("pan", -1),
    "pan_right": ("pan", 1),
    "tilt_up": ("tilt", 1),
    "tilt_down": ("tilt", -1),
    "zoom_in": ("zoom", 1),
    "zoom_out": ("zoom", -1),
    "focus_plus": ("focus", 1),
    "focus_minus": ("focus", -1),
}


async def has_proxy_ptz(link: IsapiLink, channel: str, *, refused: bool) -> bool:
    """Whether the recorder offers PTZ control of a channel through its proxy calls.

    ``refused``: the recorder refused the usual PTZ request of the channel. Only then a channel
    with PTZ switched off counts too, if it can turn to a point of the picture (3D positioning).
    """
    caps = await link.read_xml(CAPABILITIES.format(channel=channel), optional=True)
    if caps is None:
        return False
    if caps.flag("enabled") is not False:
        return True
    return refused and caps.flag("isSupportPosition3D") is True


async def presets(link: IsapiLink, channel: str) -> tuple[Preset, ...]:
    """The presets the recorder lists for a channel; none where it refuses the list."""
    try:
        return parse_presets(await link.read_xml(PRESETS.format(channel=channel), optional=True))
    except DeviceRejected:
        return ()


async def _write_for(link: IsapiLink, path: str, go: str, stop: str, seconds: float) -> None:
    """Send ``go``, wait ``seconds``, then send ``stop``: also on failure."""
    try:
        await link.write_xml(path, go)
        await asyncio.sleep(seconds)
    finally:
        with contextlib.suppress(BridgeFault):
            await link.write_xml(path, stop)


async def move_for(
    link: IsapiLink, channel: str, seconds: float, *, pan: int = 0, tilt: int = 0, zoom: int = 0
) -> None:
    """Move at the given speeds (-100 to 100) for ``seconds``, then stop.

    Only what moves is named, as in the requests of the recorder's web UI.
    """
    turns = bool(pan or tilt)
    zooms = bool(zoom) or not turns

    def document(pan: int, tilt: int, zoom: int) -> str:
        parts = f"<pan>{pan}</pan><tilt>{tilt}</tilt>" if turns else ""
        if zooms:
            parts += f"<zoom>{zoom}</zoom>"
        return f"<PTZData>{parts}</PTZData>"

    path = MOVE.format(channel=channel)
    await _write_for(link, path, document(pan, tilt, zoom), document(0, 0, 0), seconds)


async def step(link: IsapiLink, channel: str, direction: str) -> None:
    """One press of a move or focus button, as long as a PTZ step of the library."""
    what, sign = STEPS[direction]
    if what != "focus":
        await move_for(link, channel, media.STEP_SECONDS, **{what: sign * SPEED})
        return
    go, stop = (f"<FocusData><focus>{speed}</focus></FocusData>" for speed in (sign * SPEED, 0))
    await _write_for(link, FOCUS.format(channel=channel), go, stop, media.STEP_SECONDS)


async def goto(link: IsapiLink, channel: str, preset: int) -> None:
    """Turn the camera to a preset."""
    await link.write_xml(PRESET.format(channel=channel, preset=preset), "")


async def autofocus(link: IsapiLink, channel: str) -> None:
    """Let the camera focus once by itself."""
    try:
        await link.write_xml(AUTOFOCUS.format(channel=channel), "")
    except (DeviceRejected, Unsupported):
        # A recorder that refuses the PTZ requests of its channels altogether (#125).
        await link.write_xml(AUTOFOCUS_PROXY.format(channel=channel), "")
