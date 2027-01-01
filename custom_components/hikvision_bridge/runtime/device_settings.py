"""Settings beside the image ones: streams of a camera; doors, volumes and calls of a door station.

Each is read from a resource of its own, so a value is only asked for while its entity is in
use (StatusRefresher). Codec and resolution are left out on purpose: the bridge reads them once
at setup, and live view and recordings depend on them.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from aiohikvision.models.settings import SettingCapability, SettingSpec
from aiohikvision.services.settings import DOOR_STATION_SOURCES, Source

from .profile import BridgeSettingSpec

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

STREAM: Final = "stream"
DOOR: Final = "door"
_STREAM_NAMES: Final = {1: "main", 2: "sub"}
# Source -> key in aiohikvision -> translation key.
_STATION: Final = {
    "audio": {
        "input_volume": "microphone_volume",
        "output_volume": "speaker_volume",
        "talk_volume": "talk_volume",
    },
    "calls": {"talk_time": "talk_time", "max_ring_time": "max_ring_time"},
}


@dataclass(frozen=True, slots=True)
class DeviceSetting:
    """One setting: whose it is, where it is read and how its entity is called."""

    feature: str
    translation_key: str
    source_name: str
    spec: SettingSpec
    capability: SettingCapability
    # The channel whose camera has it; None for the device of the entry.
    channel_id: str | None
    # Stream rank, door number, or the single channel of the resource.
    number: int = 1

    @property
    def platform(self) -> str:
        return BridgeSettingSpec(self.spec).platform

    @property
    def source(self) -> Source:
        return DOOR_STATION_SOURCES[self.source_name]

    def resource(self, remote: str) -> str:
        """What the source calls its channel, for a camera that is channel ``remote``."""
        return f"{remote}{self.number:02d}" if self.source_name == STREAM else str(self.number)


type Optional = Callable[[Awaitable[dict[str, SettingCapability]]], Awaitable[dict | None]]


async def _offered(
    link: IsapiLink, optional: Optional, source_name: str, resource: str
) -> dict[str, tuple[SettingSpec, SettingCapability]]:
    source = DOOR_STATION_SOURCES[source_name]
    found = await optional(source.read_capabilities(link, resource)) or {}
    return {spec.key: (spec, found[spec.key]) for spec in source.settings if spec.key in found}


async def stream_settings(
    link: IsapiLink, optional: Optional, channel_id: str, remote: str, ranks: set[int]
) -> list[DeviceSetting]:
    """Frame rate and highest bitrate of the main and sub stream of a camera reached directly."""
    settings = []
    for rank, name in _STREAM_NAMES.items():
        if rank not in ranks:
            continue
        offered = await _offered(link, optional, STREAM, f"{remote}{rank:02d}")
        settings.extend(
            DeviceSetting(
                f"stream_{rank}_{key}", f"{name}_{key}", STREAM, *offered[key], channel_id, rank
            )
            for key in ("frame_rate", "max_bitrate")
            if key in offered
        )
    return settings


async def door_station_settings(
    link: IsapiLink, optional: Optional, doors: tuple[int, ...], *, volumes: bool
) -> list[DeviceSetting]:
    """How long each door opens, the volumes (unless the camera has them) and the call times."""
    settings = []
    for door in doors:
        offered = await _offered(link, optional, DOOR, str(door))
        if "open_time" in offered:
            name = "door_open_time_numbered" if len(doors) > 1 else "door_open_time"
            settings.append(
                DeviceSetting(
                    f"door_{door}_open_time", name, DOOR, *offered["open_time"], None, door
                )
            )
    for source_name, names in _STATION.items():
        if source_name == "audio" and not volumes:
            continue
        offered = await _offered(link, optional, source_name, "1")
        settings.extend(
            DeviceSetting(f"station_{key}", name, source_name, *offered[key], None)
            for key, name in names.items()
            if key in offered
        )
    return settings
