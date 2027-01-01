"""Bridge-specific view of a discovered device and its channels."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from aiohikvision.models.identity import Identity
from aiohikvision.models.settings import SettingCapability, SettingKind, SettingSpec
from aiohikvision.parsers.vocabulary import Kind

if TYPE_CHECKING:
    from aiohikvision.models.system import Disk, Holiday
    from aiohikvision.services.intercom.capabilities import IntercomCapabilities
    from aiohikvision.services.intercom.talk import TalkChannel

    from .device_settings import DeviceSetting


class DeviceShape(StrEnum):
    CAMERA = "camera"
    MULTI_CAMERA = "multi_camera"
    RECORDER = "recorder"
    HYBRID_RECORDER = "hybrid_recorder"
    INTERCOM = "intercom"
    ALARM_PANEL = "alarm_panel"
    UNKNOWN = "unknown"

    @property
    def records(self) -> bool:
        return self in (DeviceShape.RECORDER, DeviceShape.HYBRID_RECORDER)


class ChannelSource(StrEnum):
    LOCAL = "local"
    PROXY = "proxy"


@dataclass(slots=True)
class StreamSpec:
    """A Bridge camera stream, including whether sound is enabled."""

    stream_id: str
    codec: str | None = None
    width: int | None = None
    height: int | None = None
    audio: bool | None = None
    audio_codec: str | None = None

    @property
    def rank(self) -> int:
        return int(self.stream_id[-2:]) if self.stream_id[-2:].isdigit() else 9


@dataclass(frozen=True, slots=True)
class BridgeSettingSpec:
    """The presentation details Bridge needs alongside aiohikvision's setting schema."""

    spec: SettingSpec

    @property
    def platform(self) -> str:
        return {
            SettingKind.SELECT: "select",
            SettingKind.NUMBER: "number",
            SettingKind.SWITCH: "switch",
        }[self.spec.kind]

    @property
    def seconds(self) -> bool:
        return self.spec.seconds

    @property
    def enabled_default(self) -> bool:
        return self.spec.enabled_default


@dataclass(frozen=True, slots=True)
class ImageCapability:
    key: str
    options: tuple[str, ...]
    minimum: int | None
    maximum: int | None
    labels: tuple[str, ...]
    setting: BridgeSettingSpec
    library: SettingCapability
    step: int = 1

    @classmethod
    def from_library(cls, capability: SettingCapability, spec: SettingSpec) -> ImageCapability:
        return cls(
            capability.key,
            capability.options,
            capability.minimum,
            capability.maximum,
            capability.labels,
            BridgeSettingSpec(spec),
            capability,
            getattr(capability, "step", 1),
        )


@dataclass(slots=True)
class PtzProfile:
    pan_tilt: bool
    zoom: bool
    presets: dict[str, str] = field(default_factory=dict)
    # Moves and focus through the recorder's proxy calls (#101, #125).
    proxy: bool = False

    @property
    def directions(self) -> list[str]:
        result = []
        if self.pan_tilt:
            result.extend(("pan_left", "pan_right", "tilt_up", "tilt_down"))
        if self.zoom:
            result.extend(("zoom_in", "zoom_out"))
        if self.proxy:
            result.extend(("focus_plus", "focus_minus", "autofocus"))
        return result


@dataclass(slots=True)
class ChannelProfile:
    channel_id: str
    name: str
    source: ChannelSource
    online: bool | None = None
    camera_address: str | None = None
    camera_model: str | None = None
    camera_serial: str | None = None
    camera_firmware: str | None = None
    kinds: set[Kind] = field(default_factory=set)
    raw_kinds: set[str] = field(default_factory=set)
    streams: list[StreamSpec] = field(default_factory=list)
    switchable: set[Kind] = field(default_factory=set)
    privacy_mask: bool = False
    image: dict[str, ImageCapability] = field(default_factory=dict)
    ptz: PtzProfile | None = None
    storage: list[StorageUnit] = field(default_factory=list)
    health: bool = False
    armable_inputs: tuple[str, ...] = ()
    # The camera's strobe light can be started and stopped by request (#122): it has strobe
    # settings and is reached directly, as the trigger names no channel.
    strobe_trigger: bool = False

    @property
    def main_stream(self) -> StreamSpec | None:
        return min(self.streams, key=lambda stream: stream.rank, default=None)

    @property
    def siren(self) -> bool:
        return any(key.startswith("siren_") for key in self.image)


@dataclass(slots=True)
class BridgePort:
    """A recorder or camera alarm port with its owning channel, if any."""

    port_id: str
    output: bool
    name: str | None = None
    channel_id: str | None = None
    proxied: bool = False


IoPort = BridgePort


@dataclass(slots=True)
class StorageUnit:
    unit_id: str
    name: str
    kind: str
    status: str
    capacity_mb: int | None
    free_mb: int | None
    network: bool = False
    healthy: bool = True
    """Whether the disk works (aiohikvision's ``Disk.healthy``): idle and sleeping disks too."""


def storage_units(disks: tuple[Disk, ...]) -> list[StorageUnit]:
    """The disks of a device as the bridge keys them.

    A NAS is ``nas<id>``, a local disk its id: the two lists number from 1, and their unit ids
    are in the unique ids of the storage sensors.
    """
    return [
        StorageUnit(
            f"nas{disk.id}" if disk.nas else str(disk.id),
            disk.name or (f"nas{disk.id}" if disk.nas else f"hdd{disk.id}"),
            "nas" if disk.nas else "local",
            disk.status or "unknown",
            disk.capacity_mb,
            disk.free_mb,
            disk.nas,
            disk.healthy,
        )
        for disk in disks
    ]


@dataclass(slots=True)
class CloudLinkState:
    enabled: bool
    registered: bool
    stream_encrypted: bool | None


@dataclass(slots=True)
class TriggerLink:
    trigger_id: str
    kind: Kind
    raw_type: str
    channel_id: str | None
    methods: set[str]

    @property
    def notifies_center(self) -> bool:
        return "center" in self.methods


@dataclass(slots=True)
class DeviceProfile:
    identity: Identity
    shape: DeviceShape
    channels: dict[str, ChannelProfile] = field(default_factory=dict)
    inputs: dict[str, BridgePort] = field(default_factory=dict)
    outputs: dict[str, BridgePort] = field(default_factory=dict)
    storage: list[StorageUnit] = field(default_factory=list)
    triggers: list[TriggerLink] = field(default_factory=list)
    cloud: CloudLinkState | None = None
    rtsp_port: int | None = None
    https_enabled: bool | None = None
    download_by_time: bool | None = None
    default_password: bool = False
    risky_password: bool = False
    has_alert_stream: bool = True
    health: bool = False
    recording: bool = False
    armable_inputs: tuple[str, ...] = ()
    intercom: IntercomCapabilities | None = None
    # Doors of a door station whose contact (open or closed) the device reports (#105).
    door_contacts: tuple[int, ...] = ()
    # Doors of a door station that can be held open, and that say whether they are.
    hold_doors: tuple[int, ...] = ()
    # Ports a door station lists but serves no state for; left out as entities (#109).
    silent_ports: list[BridgePort] = field(default_factory=list)
    talk: TalkChannel | None = None
    # The recorder's zero channel, its cameras in one picture, is switched on (#119).
    zero_channel: bool = False
    # Settings of streams, doors, volumes and calls (runtime/device_settings.py).
    settings: list[DeviceSetting] = field(default_factory=list)
    # It tells its time with the offset from UTC, and how many clients stream from it.
    clock: bool = False
    sessions: bool = False
    # Holidays of the device's recording and arming schedules (System/Holidays).
    holidays: tuple[Holiday, ...] = ()

    def trigger_for(self, kind: Kind, channel_id: str | None) -> TriggerLink | None:
        return next(
            (
                trigger
                for trigger in self.triggers
                if trigger.kind == kind and trigger.channel_id == channel_id
            ),
            None,
        )
