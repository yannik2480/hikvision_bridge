"""Polling of switch states, alarm I/O, channel status and storage, with availability hysteresis."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable
from dataclasses import dataclass, field
import time
from typing import TYPE_CHECKING

from aiohikvision.isapi.wire.faults import BadCredentials, LockedOut, Unreachable
from aiohikvision.isapi.wire.scrub import scrubbed_logger
from aiohikvision.models.detections import Detection, DetectionState
from aiohikvision.models.io import Port, PortKind
from aiohikvision.models.settings import SettingValue
from aiohikvision.parsers.ids import numeric_id, seg
from aiohikvision.parsers.io import SYSTEM_IO, parse_state, parse_states, port_path
from aiohikvision.parsers.vocabulary import Kind
from aiohikvision.services.detections import Detections
from aiohikvision.services.health import (
    DeviceHealth,
    read_recording,
    read_session_count,
    read_status,
)
from aiohikvision.services.intercom.access_log import DoorMode
from aiohikvision.services.io import IO
from aiohikvision.services.privacy import Privacy, PrivacyState
from aiohikvision.services.settings import image as image_settings
from aiohikvision.services.storage import Storage
from aiohikvision.services.system import System
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from ..const import (
    DOMAIN,
    FAILURES_BEFORE_UNAVAILABLE,
    FAST_INTERVAL,
    GRACE_BEFORE_UNAVAILABLE,
)
from . import identity
from .channel_settings import ADDED, channel_sources
from .device_settings import DeviceSetting
from .discovery import CLOUD_PATH, cloud_state
from .faults import BridgeFault
from .profile import ChannelProfile, ChannelSource, StorageUnit, storage_units

if TYPE_CHECKING:
    from aiohikvision.isapi.wire.link import IsapiLink

    from .bridge import DeviceBridge

_LOGGER = scrubbed_logger(__name__)


# Multiples of the base interval (30 s).
DETECTION_EVERY = 2  # 60 s
CHANNELS_EVERY = 4  # 120 s
STORAGE_EVERY = 20  # 10 min


@dataclass(slots=True)
class Snapshot:
    detections: dict[tuple[str, Kind], DetectionState] = field(default_factory=dict)
    privacy: dict[str, PrivacyState] = field(default_factory=dict)
    inputs: dict[str, bool | None] = field(default_factory=dict)
    outputs: dict[str, bool | None] = field(default_factory=dict)
    channels_online: dict[str, bool | None] = field(default_factory=dict)
    # Recorder channels whose input has no signal (video loss).
    no_video: frozenset[str] = frozenset()
    storage: list[StorageUnit] = field(default_factory=list)
    stream_encrypted: bool | None = None
    image: dict[str, dict[str, SettingValue]] = field(default_factory=dict)
    # Keyed by channel id; None is the device of the entry itself.
    health: dict[str | None, DeviceHealth] = field(default_factory=dict)
    recording: dict[str, bool] = field(default_factory=dict)
    # Seconds the device's clock is ahead (clock_deviation), clients streaming (open_streams).
    gauges: dict[str, int] = field(default_factory=dict)
    # By DeviceSetting.feature and its channel.
    settings: dict[tuple[str | None, str], SettingValue] = field(default_factory=dict)
    # (channel id or None for the entry's device, input port id) -> armed
    armed: dict[tuple[str | None, str], bool] = field(default_factory=dict)
    channel_storage: dict[str, list[StorageUnit]] = field(default_factory=dict)
    call_status: str | None = None
    # magneticStatus of a door station, door 1 first (see runtime/door_contacts.py).
    door_contacts: tuple[int | None, ...] | None = None
    # Door -> whether it follows its lock or is held open; None where the device does not say.
    door_modes: dict[int, DoorMode | None] = field(default_factory=dict)
    # Holiday id -> enabled, for the holidays the device listed at setup.
    holidays: dict[int, bool] = field(default_factory=dict)


def _put[K, V](target: dict[K, V], key: K, value: V | None) -> None:
    """Store a read value, or forget the key when the resource could not be read."""
    if value is None:
        target.pop(key, None)
    else:
        target[key] = value


class StatusRefresher(DataUpdateCoordinator[Snapshot]):
    """One coordinator per device entry. Different resources refresh at different cadences."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, bridge: DeviceBridge) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=FAST_INTERVAL,
            always_update=False,
        )
        self._bridge = bridge
        self._tick = 0
        self._failures = 0
        self._last_success = time.monotonic()
        self._force_full = True
        # Failed reads in a row per (resource, key); values outlive a few of them.
        self._misses: dict[tuple[str, object], int] = {}

    def request_full(self) -> None:
        """Make the next refresh read every resource (after writes or events)."""
        self._force_full = True

    async def _async_update_data(self) -> Snapshot:
        previous = self.data
        full = self._force_full or previous is None
        self._force_full = False
        due = lambda every: full or self._tick % every == 0  # noqa: E731
        self._tick += 1
        snapshot = (
            Snapshot()
            if previous is None
            else Snapshot(
                detections=dict(previous.detections),
                privacy=dict(previous.privacy),
                inputs=dict(previous.inputs),
                outputs=dict(previous.outputs),
                channels_online=dict(previous.channels_online),
                no_video=previous.no_video,
                storage=list(previous.storage),
                stream_encrypted=previous.stream_encrypted,
                image=dict(previous.image),
                health=dict(previous.health),
                recording=dict(previous.recording),
                gauges=dict(previous.gauges),
                settings=dict(previous.settings),
                armed=dict(previous.armed),
                channel_storage=dict(previous.channel_storage),
                call_status=previous.call_status,
                door_contacts=previous.door_contacts,
                door_modes=dict(previous.door_modes),
                holidays=dict(previous.holidays),
            )
        )
        try:
            await self._read_io(snapshot)
            await self._read_video_inputs(snapshot)
            if due(DETECTION_EVERY):
                await self._read_detections(snapshot)
                await self._read_privacy(snapshot)
            if due(CHANNELS_EVERY):
                await self._read_channels(snapshot)
                await self._read_cloud(snapshot)
                await self._read_image(snapshot)
                await self._read_recording(snapshot)
                await self._read_gauges(snapshot)
                await self._read_settings(snapshot)
                await self._read_holidays(snapshot)
            if due(STORAGE_EVERY):
                await self._read_storage(snapshot)
                await self._read_channel_storage(snapshot)
                await self._read_health(snapshot)
                await self._read_armed(snapshot)
        except BadCredentials as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except LockedOut as err:
            self._bridge.report_lockout(err)
            raise UpdateFailed("device locked the account") from err
        except BridgeFault as err:
            return self._tolerate(err, previous)
        self._bridge.clear_lockout()
        self._failures = 0
        self._last_success = time.monotonic()
        return snapshot

    def _tolerate(self, err: BridgeFault, previous: Snapshot | None) -> Snapshot:
        """Keep the last data through short outages (3 failures or 90 s)."""
        self._failures += 1
        quiet_for = time.monotonic() - self._last_success
        if (
            previous is not None
            and self._failures < FAILURES_BEFORE_UNAVAILABLE
            and quiet_for < GRACE_BEFORE_UNAVAILABLE.total_seconds()
        ):
            _LOGGER.debug(
                "Ignoring transient error %s (%d in a row)", type(err).__name__, self._failures
            )
            return previous
        raise UpdateFailed(f"{type(err).__name__}: {err}") from err

    async def _read_io(self, snapshot: Snapshot) -> None:
        profile = self._bridge.profile
        link = self._bridge.link
        ports = [*profile.inputs.values(), *profile.outputs.values()]
        library_ports = [
            Port(
                PortKind.OUTPUT if port.output else PortKind.INPUT,
                int(port.port_id),
                port.name,
                port.proxied,
                port.channel_id,
            )
            for port in ports
        ]
        results = await self._port_states(link, library_ports)
        for port, result in zip(ports, results, strict=True):
            target = snapshot.outputs if port.output else snapshot.inputs
            if isinstance(result, (BadCredentials, LockedOut, Unreachable)):
                raise result
            if isinstance(result, BaseException) and not isinstance(result, BridgeFault):
                raise result
            key = ("io", port.port_id)
            if isinstance(result, bool):
                self._misses.pop(key, None)
                target[port.port_id] = result
            elif self._missed(key):
                target[port.port_id] = None

    @staticmethod
    async def _port_states(link: IsapiLink, ports: list[Port]) -> list[bool | BaseException | None]:
        """The state of each port: from one request when the device lists them all.

        Otherwise each port is read on its own, as before 0.2: a port that fails or stops
        answering keeps its last state for a few reads, and the others are not failed with it.
        """
        try:
            listed = parse_states(await link.read_xml(f"{SYSTEM_IO}/status", optional=True))
        except (BadCredentials, LockedOut, Unreachable):
            raise
        except BridgeFault:
            listed = {}
        if listed:
            return [listed.get((port.kind, port.id)) for port in ports]

        async def read(port: Port) -> bool | None:
            return parse_state(await link.read_xml(f"{port_path(port)}/status", optional=True))

        return await asyncio.gather(*(read(port) for port in ports), return_exceptions=True)

    async def _read_detections(self, snapshot: Snapshot) -> None:
        jobs = []
        keys = []
        for channel in self._bridge.profile.channels.values():
            for kind in channel.switchable:
                link, remote = self._bridge.detection_route(channel.channel_id, kind)
                keys.append((channel.channel_id, kind))
                jobs.append(Detections(link).read(Detection(kind.value), int(remote)))
        results = await asyncio.gather(*jobs, return_exceptions=True)
        failures = 0
        for key, result in zip(keys, results, strict=True):
            if isinstance(result, (BadCredentials, LockedOut)):
                if self._bridge.is_main_link_fault(key[0]):
                    raise result
                self._bridge.report_channel_fault(key[0], result)
                snapshot.detections.pop(key, None)
            elif isinstance(result, BridgeFault):
                failures += 1
                if self._missed(("detection", key)):
                    snapshot.detections.pop(key, None)
            elif isinstance(result, BaseException):
                raise result
            else:
                self._settle("detection", snapshot.detections, key, True, result)
        if keys and failures == len(keys):
            raise next(r for r in results if isinstance(r, BridgeFault))

    async def _read_privacy(self, snapshot: Snapshot) -> None:
        """On/off state of the privacy mask of every channel that has one."""
        for channel in self._bridge.profile.channels.values():
            if not channel.privacy_mask:
                continue
            # The device the mask was found on at discovery, also for channels reached directly.
            ok, state = await self._try_read(
                Privacy(self._bridge.link).read(int(channel.channel_id)), channel.channel_id
            )
            self._settle(
                "privacy", snapshot.privacy, channel.channel_id, ok and state is not None, state
            )

    async def _read_cloud(self, snapshot: Snapshot) -> None:
        """Follow the Hik-Connect settings, so that switching stream encryption takes effect."""
        if self._bridge.profile.cloud is None:
            return
        ok, document = await self._try_read(self._bridge.link.read_xml(CLOUD_PATH, optional=True))
        state = cloud_state(document) if ok else None
        if state is not None:
            self._bridge.update_cloud_state(state)
            snapshot.stream_encrypted = state.stream_encrypted

    async def _try_read[T](
        self, read: Awaitable[T], channel_id: str | None = None
    ) -> tuple[bool, T | None]:
        """Run one read; returns whether it worked and the value.

        Refused logins on the main link stop the refresh, as does an unreachable device for
        reads of the entry's device itself. Any other failure only fails this read.
        """
        try:
            return True, await read
        except (BadCredentials, LockedOut) as err:
            if channel_id is None or self._bridge.is_main_link_fault(channel_id):
                raise
            self._bridge.report_channel_fault(channel_id, err)
        except Unreachable:
            if channel_id is None:
                raise
            _LOGGER.debug("Channel %s unreachable", channel_id)
        except BridgeFault as err:
            _LOGGER.debug("Resource unreadable: %s", type(err).__name__)
        return False, None

    def _missed(self, key: tuple[str, object]) -> bool:
        """Count a failed read; True once the last value should be given up."""
        self._misses[key] = self._misses.get(key, 0) + 1
        return self._misses[key] >= FAILURES_BEFORE_UNAVAILABLE

    def _settle[K, V](
        self, resource: str, target: dict[K, V], key: K, ok: bool, value: V | None
    ) -> None:
        """Store a read value; through a few failed reads in a row keep the last one."""
        if ok:
            self._misses.pop((resource, key), None)
            _put(target, key, value)
        elif self._missed((resource, key)):
            target.pop(key, None)

    async def _read_image(self, snapshot: Snapshot) -> None:
        """Adjustable settings, one document per source and channel that offers any."""
        for channel in self._bridge.profile.channels.values():
            if not channel.image:
                continue
            link, remote = self._bridge.route(channel.channel_id)
            keys = set(channel.image)
            previous = snapshot.image.get(channel.channel_id, {})
            values: dict[str, SettingValue] = {}
            readable = failed = False
            for name, source in channel_sources().items():
                wanted = keys & {s.key for s in source.settings}
                if name in ADDED:
                    # Each is a request of its own: only for those with an entity in use.
                    wanted = {key for key in wanted if self._setting_in_use(channel, key)}
                if not wanted:
                    continue
                if source.direct_only and not self._bridge.reaches_camera(channel.channel_id):
                    # The camera's connection is down; the recorder would answer for itself.
                    continue
                ok, found = await self._try_read(
                    source.read_values(link, remote, wanted), channel.channel_id
                )
                if not ok:
                    # Keep this source's last values while the other sources still answer.
                    failed = True
                    values.update({k: v for k, v in previous.items() if k in wanted})
                elif found is not None:
                    readable = True
                    values.update(found)
                    if name == "image" and link is self._bridge.link:
                        values.update(
                            await self._read_image_sections(channel, wanted, found, previous)
                        )
            if readable or not failed:
                self._settle("image", snapshot.image, channel.channel_id, True, values or None)
            else:
                self._settle("image", snapshot.image, channel.channel_id, False, None)

    async def _read_image_sections(
        self,
        channel: ChannelProfile,
        wanted: set[str],
        found: dict[str, SettingValue],
        previous: dict[str, SettingValue],
    ) -> dict[str, SettingValue]:
        """Settings of a recorder's camera whose section its image document lacks (#126).

        A DS-7732NI-I4 (V4.61.030) offers the supplement light and WDR of its cameras in their
        capabilities, but leaves both sections out of the image document; each section is then
        read where it is written. Only sections with an entity in use are asked for: a large
        recorder would otherwise get hundreds of requests per refresh.
        """
        if channel.source is not ChannelSource.PROXY:
            return {}
        by_key = image_settings.BY_KEY
        present = {by_key[key].section for key in found}
        missing = {
            by_key[key].section: by_key[key].resource
            for key in wanted
            if by_key[key].section not in present and self._setting_in_use(channel, key)
        }
        if not missing:
            return {}
        link, channel_id = self._bridge.link, channel.channel_id
        base = image_settings.IMAGE_PATH.format(ch=seg(channel_id))
        answers = await asyncio.gather(
            *(
                self._try_read(link.read_xml(f"{base}/{resource}", optional=True), channel_id)
                for resource in missing.values()
            )
        )
        values: dict[str, SettingValue] = {}
        for section, (ok, document) in zip(missing, answers, strict=True):
            for key in wanted:
                spec = by_key[key]
                if spec.section != section:
                    continue
                if not ok:
                    if key in previous:
                        values[key] = previous[key]
                    continue
                for field_path in spec.fields if document is not None else ():
                    text = document.text(field_path)
                    if text is not None:
                        values[key] = SettingValue(field_path, text)
                        break
        return values

    def _setting_in_use(self, channel: ChannelProfile, key: str) -> bool:
        """Whether a setting's entity is on: by default, or because the user enabled it."""
        setting = channel.image[key].setting
        if setting.enabled_default:
            return True
        return self._in_use(setting.platform, channel.channel_id, f"image_{key}")

    def _in_use(self, platform: str, channel_id: str | None, feature: str) -> bool:
        """Whether the entity of a feature exists and is not disabled."""
        registry = er.async_get(self.hass)
        uid = identity.entity_uid(self._bridge.profile, channel_id, feature)
        entity_id = registry.async_get_entity_id(platform, DOMAIN, uid)
        entry = registry.async_get(entity_id) if entity_id else None
        return entry is not None and entry.disabled_by is None

    async def _read_health(self, snapshot: Snapshot) -> None:
        bridge = self._bridge
        profile = bridge.profile
        if profile.health:
            ok, status = await self._try_read(
                read_status(bridge.link, memory_in_mb=profile.shape.records)
            )
            self._settle("health", snapshot.health, None, ok, status)
        for channel in profile.channels.values():
            link, _ = bridge.route(channel.channel_id)
            if not channel.health or link is bridge.link:
                continue
            ok, status = await self._try_read(
                read_status(link, memory_in_mb=False), channel.channel_id
            )
            self._settle("health", snapshot.health, channel.channel_id, ok, status)

    async def _read_recording(self, snapshot: Snapshot) -> None:
        if self._bridge.profile.recording:
            _, recording = await self._try_read(read_recording(self._bridge.link))
            if recording is not None:
                snapshot.recording = recording

    async def _read_settings(self, snapshot: Snapshot) -> None:
        """Settings of streams, doors, volumes and calls, as far as their entities are in use."""
        bridge = self._bridge
        groups: dict[tuple[str | None, str, int], list[DeviceSetting]] = defaultdict(list)
        for setting in bridge.profile.settings:
            if self._in_use(setting.platform, setting.channel_id, setting.feature):
                groups[(setting.channel_id, setting.source_name, setting.number)].append(setting)
        for (channel_id, _source, _number), settings in groups.items():
            route = bridge.setting_route(channel_id)
            if route is None:
                for setting in settings:
                    snapshot.settings.pop((channel_id, setting.feature), None)
                continue
            link, remote = route
            first = settings[0]
            keys = {setting.spec.key for setting in settings}
            ok, values = await self._try_read(
                first.source.read_values(link, first.resource(remote), keys), channel_id
            )
            for setting in settings:
                value = (values or {}).get(setting.spec.key)
                self._settle("setting", snapshot.settings, (channel_id, setting.feature), ok, value)

    async def _read_gauges(self, snapshot: Snapshot) -> None:
        """Clock deviation and open streams, each only while its sensor is in use."""
        link, profile = self._bridge.link, self._bridge.profile
        if profile.clock and self._in_use("sensor", None, "clock_deviation"):
            ok, clock = await self._try_read(System(link).clock())
            ahead = clock.ahead_of(dt_util.utcnow()) if clock else None
            seconds = round(ahead.total_seconds()) if ahead is not None else None
            self._settle("gauge", snapshot.gauges, "clock_deviation", ok, seconds)
        if profile.sessions and self._in_use("sensor", None, "open_streams"):
            ok, count = await self._try_read(read_session_count(link))
            self._settle("gauge", snapshot.gauges, "open_streams", ok, count)

    async def _read_holidays(self, snapshot: Snapshot) -> None:
        if not self._bridge.profile.holidays:
            return
        ok, holidays = await self._try_read(System(self._bridge.link).holidays())
        found = {holiday.id: holiday.enabled for holiday in holidays or ()}
        for holiday in self._bridge.profile.holidays:
            self._settle("holiday", snapshot.holidays, holiday.id, ok, found.get(holiday.id))

    async def _read_armed(self, snapshot: Snapshot) -> None:
        bridge = self._bridge
        if bridge.profile.armable_inputs:
            ok, armed = await self._try_read(IO(bridge.link).armed())
            for port_id in bridge.profile.armable_inputs:
                value = (armed or {}).get(port_id)
                self._settle("armed", snapshot.armed, (None, port_id), ok, value)
        for channel in bridge.profile.channels.values():
            link, _ = bridge.route(channel.channel_id)
            if not channel.armable_inputs or link is bridge.link:
                continue
            ok, armed = await self._try_read(IO(link).armed(), channel.channel_id)
            for port_id in channel.armable_inputs:
                value = (armed or {}).get(port_id)
                self._settle("armed", snapshot.armed, (channel.channel_id, port_id), ok, value)

    async def _read_storage(self, snapshot: Snapshot) -> None:
        ok, units = await self._try_read(Storage(self._bridge.link).disks())
        if ok:
            self._misses.pop(("storage", None), None)
            snapshot.storage = storage_units(units or ())
        elif self._missed(("storage", None)):
            snapshot.storage = []

    async def _read_channel_storage(self, snapshot: Snapshot) -> None:
        bridge = self._bridge
        for channel in bridge.profile.channels.values():
            link, _ = bridge.route(channel.channel_id)
            if not channel.storage or link is bridge.link:
                continue
            ok, units = await self._try_read(Storage(link).disks(), channel.channel_id)
            self._settle(
                "storage",
                snapshot.channel_storage,
                channel.channel_id,
                ok,
                storage_units(units or ()) if ok else None,
            )

    async def _read_video_inputs(self, snapshot: Snapshot) -> None:
        """Find recorder inputs without a signal; the device describes them as NO VIDEO."""
        if not self._bridge.profile.shape.records:
            return
        ok, listing = await self._try_read(
            self._bridge.link.read_xml("/ISAPI/System/Video/inputs/channels", optional=True)
        )
        if not ok:
            if self._missed(("video_inputs", None)):
                snapshot.no_video = frozenset()
            return
        self._misses.pop(("video_inputs", None), None)
        if listing is None:
            return
        snapshot.no_video = frozenset(
            channel_id
            for node in listing.children("VideoInputChannel")
            if (channel_id := numeric_id(node.text("id")))
            and (node.text("resDesc") or "").strip().upper() == "NO VIDEO"
        )

    async def _read_channels(self, snapshot: Snapshot) -> None:
        profile = self._bridge.profile
        if not profile.shape.records:
            return
        _, status = await self._try_read(
            self._bridge.link.read_xml(
                "/ISAPI/ContentMgmt/InputProxy/channels/status", optional=True
            )
        )
        if status is None:
            return
        for node in status.children("InputProxyChannelStatus"):
            channel_id = node.text("id")
            if channel_id:
                snapshot.channels_online[channel_id] = node.flag("online")
