"""Runtime object of one device entry (stored in ``entry.runtime_data``)."""

from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import time

from aiohikvision.device import Device
from aiohikvision.isapi.wire.faults import BadCredentials, DeviceRejected, LockedOut, Unsupported
from aiohikvision.isapi.wire.feed import BACKLOG_TOLERANCE, AlarmFeed, FeedFrame, stream_missing
from aiohikvision.isapi.wire.link import Endpoint, IsapiLink
from aiohikvision.isapi.wire.scrub import scrubbed_logger
from aiohikvision.models.detections import Detection
from aiohikvision.models.media import Preset
from aiohikvision.models.system import Holiday
from aiohikvision.parsers.media import wall_offset
from aiohikvision.parsers.system import TIME as SYSTEM_TIME
from aiohikvision.parsers.vocabulary import Kind
from aiohikvision.services.detections import Detections
from aiohikvision.services.health import read_recording, read_session_count, read_status
from aiohikvision.services.intercom.access_log import AccessLog
from aiohikvision.services.intercom.capabilities import read_call_status
from aiohikvision.services.io import IO
from aiohikvision.services.media import Ptz
from aiohikvision.services.settings import SOURCES
from aiohikvision.services.storage import Storage
from aiohikvision.services.system import System
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from ..const import (
    AUDIT_INTERVAL,
    CONF_CAMERA_SERIAL,
    CONF_CHANNEL_ID,
    CONF_EVENT_SOURCE,
    CONF_RTSP_PORT,
    CONF_SCHEME,
    CONF_STREAM_SOURCE,
    CONF_VERIFY_TLS,
    DEFAULT_ACCESS_LOG_SECONDS,
    DEFAULT_HOLD_SECONDS,
    DOMAIN,
    EVENT_PATH_STREAM,
    EVENT_PATH_WEBHOOK,
    EVENT_SOURCE_CAMERA,
    INTERCOM_INTERVAL,
    OPT_ACCESS_LOG_SECONDS,
    OPT_EVENT_PATH,
    OPT_HOLD_SECONDS,
    RTSP_PORT_DEFAULT,
    SCHEME_HTTPS,
    STREAM_SOURCE_RECORDER,
    SUBENTRY_CHANNEL_LINK,
)
from . import (
    access,
    door_contacts,
    event_log,
    identity,
    pictures,
    ptz_proxy,
    raw_events,
    recordings,
)
from .channel_settings import ADDED
from .device_settings import door_station_settings, stream_settings
from .faults import BridgeFault
from .hookin import webhook_wanted
from .live import LiveRelay
from .profile import (
    ChannelSource,
    CloudLinkState,
    DeviceProfile,
    ImageCapability,
    PtzProfile,
    storage_units,
)
from .refresh import StatusRefresher
from .router import EventRouter, Origin
from .tls import device_context

_LOGGER = scrubbed_logger(__name__)
MAIN_FEED = "main"
RECORDER_ONLY = frozenset({Kind.VIDEO_LOSS})
# What a device answers when all its event stream (arming) slots are taken (#110).
SLOTS_FULL = "deployexceedmax"
# Refusals in a row before it is reported: a recorder refuses everyone for about 30 s after
# it started, and the retries wait 5, 10 and 20 s.
SLOTS_FULL_REPORT_AFTER = 3
# The access log entry a door station writes for the motion detection of its camera (major 1,
# minor 3; a DS-KD8003-IME1(B) names it "Motion Detection Alarm Started", aiohikvision 0.2.3
# maps it in the event stream). It is motion, not an access (#109).
DOOR_STATION_MOTION = (1, 3)
DOOR_STATION_CAMERA = "1"
# How long the device's offset from UTC is kept before it is read again (summer time).
DEVICE_ZONE_SECONDS = 3600.0
# Time zones differ from UTC by whole quarter hours.
ZONE_STEP = timedelta(minutes=15)


class RecorderAlarmFeed(AlarmFeed):
    """Event stream of a recorder whose heartbeats may name another time zone than its events.

    A DS-7608NI-K2 stamps its heartbeats two hours ahead and its events correctly, so every
    fresh event looked two hours old and was dropped as a replay (#142).
    """

    def _deliver(self, frame: FeedFrame, connected_at: datetime) -> None:
        offset = self._clock_offset
        if frame.device_time is None or self._offset_source != "heartbeat":
            super()._deliver(frame, connected_at)
            return
        self._clock_offset = event_offset(offset, frame.device_time - frame.received)
        try:
            super()._deliver(frame, connected_at)
        finally:
            self._clock_offset = offset


class AuditFinding(StrEnum):
    CENTER_LINK_MISSING = "center_link_missing"
    AREA_MISSING = "area_missing"
    DETECTION_OFF = "detection_off"
    RECORDER_TARGET_FILTER = "recorder_target_filter"
    STREAM_ENCRYPTED = "stream_encrypted"
    DEFAULT_PASSWORD = "default_password"  # noqa: S105  # Audit finding key, not a credential.
    BASIC_OVER_HTTP = "basic_over_http"
    CLOCK_SKEW = "clock_skew"


@dataclass(frozen=True, slots=True)
class AuditItem:
    finding: AuditFinding
    channel_id: str | None = None
    kind: Kind | None = None
    trigger_id: str | None = None
    detail: str | None = None

    @property
    def key(self) -> str:
        return "_".join(
            p
            for p in (
                self.finding.value,
                self.channel_id or "device",
                self.kind.value if self.kind else "",
            )
            if p
        )


def slots_full(fault: BaseException | None) -> bool:
    """Whether the device refused the event stream because all its slots are taken (#110)."""
    return (
        isinstance(fault, DeviceRejected) and (fault.sub_status or "").strip().lower() == SLOTS_FULL
    )


def event_offset(heartbeat: timedelta, ahead: timedelta) -> timedelta:
    """The clock offset that fits an event stamped ``ahead`` of its arrival.

    Either the offset of the heartbeats, or what is left of it without whole quarter hours: time
    zones differ by those, the rest is how wrong the clock is. An offset that puts the event in
    the future is ruled out; of the others the one that makes the event most recent counts.
    """
    clock_error = heartbeat - round(heartbeat / ZONE_STEP) * ZONE_STEP
    possible = [o for o in (heartbeat, clock_error) if ahead - o <= BACKLOG_TOLERANCE]
    return min(possible, default=heartbeat)


def clock_skew_of(offset: timedelta, local_offset: timedelta) -> timedelta:
    return min(offset, offset - local_offset, key=abs)


async def _ptz_capability(link: IsapiLink, channel: str) -> PtzProfile | None:
    try:
        capabilities = await Ptz(link).capabilities(int(channel))
    except DeviceRejected as err:
        if err.status != 200:
            raise
        # Some firmwares put the refusal in an answer with HTTP 200, which the link does not
        # take for an unsupported resource by itself.
        link.unsupported.add(ptz_proxy.DIRECT_CAPABILITIES.format(channel=channel))
        return None
    if capabilities is None:
        return None
    return PtzProfile(capabilities.pan_tilt, capabilities.zoom, _preset_names(capabilities.presets))


def _preset_names(presets: tuple[Preset, ...]) -> dict[str, str]:
    """Preset number -> the name to show, each name once."""
    names: dict[str, str] = {}
    for preset in presets:
        name = preset.name or f"Preset {preset.id}"
        if name in names.values():
            name = f"{name} ({preset.id})"
        names[str(preset.id)] = name
    return names


def build_link(hass: HomeAssistant, data: dict) -> IsapiLink:
    scheme = data.get(CONF_SCHEME, "http")
    verify = bool(data.get(CONF_VERIFY_TLS, True)) if scheme == SCHEME_HTTPS else True
    session = async_get_clientsession(hass, verify_ssl=verify)
    return IsapiLink(
        session,
        Endpoint(data[CONF_HOST], int(data[CONF_PORT]), scheme),
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        trusted=True,
        ssl_context=device_context(verify),
    )


def direct_rtsp_port(data: dict, recorder_host: str) -> int:
    """RTSP port of a direct camera connection.

    A camera at the recorder's own address is reached through the recorder's port forwarding,
    which carries RTSP on the same port as HTTP.
    """
    if data.get(CONF_RTSP_PORT):
        return int(data[CONF_RTSP_PORT])
    if data[CONF_HOST].strip().lower() == recorder_host.strip().lower():
        return int(data[CONF_PORT])
    return RTSP_PORT_DEFAULT


@dataclass(slots=True)
class ChannelRoute:
    """A direct connection to the camera behind a recorder channel."""

    subentry_id: str
    channel_id: str
    link: IsapiLink
    remote_channel: str = "1"
    rtsp_port: int = RTSP_PORT_DEFAULT
    events_from_camera: bool = False
    stream_from_recorder: bool = False
    healthy: bool = True


@dataclass(slots=True)
class DeviceBridge:
    hass: HomeAssistant
    entry: ConfigEntry
    link: IsapiLink
    profile: DeviceProfile
    device: Device
    refresher: StatusRefresher = field(init=False)
    router: EventRouter = field(init=False)
    routes: dict[str, ChannelRoute] = field(default_factory=dict)
    feeds: dict[str, AlarmFeed] = field(default_factory=dict)
    live_relays: dict[str, LiveRelay] = field(default_factory=dict)
    audited: bool = False
    audit_items: list[AuditItem] = field(default_factory=list)
    device_ids: dict[str | None, str] = field(default_factory=dict)
    _unsubs: list[CALLBACK_TYPE] = field(default_factory=list)
    _last_audit: datetime | None = None
    _intercom_busy: bool = field(default=False, init=False)
    # Doors whose hold open switch is in use: only then is their mode asked for.
    followed_doors: set[int] = field(default_factory=set, init=False)
    access_log: AccessLog | None = field(default=None, init=False)
    _access_log_busy: bool = field(default=False, init=False)
    _access_log_unsub: CALLBACK_TYPE | None = field(default=None, init=False)
    # The device's wall clock ahead of UTC, and when it was read (access log times, #105).
    _zone: timedelta | None = field(default=None, init=False)
    _zone_read: float | None = field(default=None, init=False)
    # Per feed: how often in a row the device said its event stream slots are taken (#110).
    _slots_full: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.refresher = StatusRefresher(self.hass, self.entry, self)
        hold = float(self.entry.options.get(OPT_HOLD_SECONDS, DEFAULT_HOLD_SECONDS))
        self.router = EventRouter(self.hass, self, hold)

    # ------------------------------------------------------------- routing

    def route(self, channel_id: str) -> tuple[IsapiLink, str]:
        """Which link and channel id to use for configuration of an entry channel."""
        direct = self.routes.get(channel_id)
        if direct is not None and direct.healthy:
            return direct.link, direct.remote_channel
        return self.link, channel_id

    def detection_route(self, channel_id: str, kind: Kind) -> tuple[IsapiLink, str]:
        """Like ``route``, but detections the recorder watches itself stay on the recorder."""
        if kind in RECORDER_ONLY:
            return self.link, channel_id
        return self.route(channel_id)

    def reaches_camera(self, channel_id: str) -> bool:
        """Whether settings of the camera itself are reachable for this channel."""
        direct = self.routes.get(channel_id)
        return (direct is not None and direct.healthy) or not self.profile.shape.records

    def setting_route(self, channel_id: str | None) -> tuple[IsapiLink, str] | None:
        """Where the settings of a camera or of the device are; None while out of reach.

        A recorder is never asked in place of its camera: it would answer for itself.
        """
        if channel_id is None:
            return self.link, "1"
        return self.route(channel_id) if self.reaches_camera(channel_id) else None

    def channel_address(self, channel_id: str | None) -> str | None:
        """Network address of the camera of a channel (or of the device itself)."""
        if channel_id is None:
            return self.link.endpoint.host
        direct = self.routes.get(channel_id)
        if direct is not None:
            return direct.link.endpoint.host
        channel = self.profile.channels.get(channel_id)
        if channel is not None and channel.camera_address:
            return channel.camera_address
        return None if identity.uses_channel_devices(self.profile) else self.link.endpoint.host

    def is_main_link_fault(self, channel_id: str) -> bool:
        direct = self.routes.get(channel_id)
        return direct is None or not direct.healthy

    def ha_device_id(self, channel_id: str | None) -> str | None:
        if channel_id is not None and channel_id in self.device_ids:
            return self.device_ids[channel_id]
        return self.device_ids.get(None)

    # ----------------------------------------------------------- lifecycle

    async def async_prepare_routes(self) -> None:
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_CHANNEL_LINK:
                continue
            data = dict(subentry.data)
            channel_id = data[CONF_CHANNEL_ID]
            route = ChannelRoute(
                subentry_id=subentry.subentry_id,
                channel_id=channel_id,
                link=build_link(self.hass, data),
                rtsp_port=direct_rtsp_port(data, self.link.endpoint.host),
                events_from_camera=data.get(CONF_EVENT_SOURCE) == EVENT_SOURCE_CAMERA,
                stream_from_recorder=data.get(CONF_STREAM_SOURCE) == STREAM_SOURCE_RECORDER,
            )
            self.routes[channel_id] = route
            try:
                found = await System(route.link).identity()
            except BridgeFault as err:
                self.report_channel_fault(channel_id, err)
                continue
            expected = data.get(CONF_CAMERA_SERIAL)
            if expected and found.serial != expected:
                route.healthy = False
                self._issue(
                    f"channel_mismatch_{channel_id}",
                    "channel_link_mismatch",
                    {"channel": self._channel_name(channel_id)},
                )
            else:
                ir.async_delete_issue(
                    self.hass, DOMAIN, self._issue_id(f"channel_auth_{channel_id}")
                )

    async def async_probe_extras(self) -> None:
        """Find adjustable settings, PTZ, status, recording and armable inputs (GET only).

        Camera-side resources are read over a direct connection where one exists. Faults of a
        direct connection are reported and skipped; refused logins on the main link raise.
        """
        profile = self.profile
        if self._wants_stream() and await stream_missing(self.link):
            profile.has_alert_stream = False
            _LOGGER.warning(
                "%s has no event stream (HTTP 404); event entities are left out",
                self.link.endpoint.host,
            )
        records = profile.shape.records
        profile.health = await read_status(self.link, memory_in_mb=records) is not None
        if records:
            profile.recording = bool(await read_recording(self.link))
        armed = await IO(self.link).armed() or {}
        profile.armable_inputs = tuple(p for p in armed if p in profile.inputs)
        profile.holidays = await self._read_holidays()
        clock = await self._optional(System(self.link).clock())
        profile.clock = clock is not None and clock.local_time is not None
        profile.sessions = await self._optional(read_session_count(self.link)) is not None
        for channel in profile.channels.values():
            if channel.online is False:
                continue
            channel_id = channel.channel_id
            link, remote = self.route(channel_id)
            reaches_camera = self.reaches_camera(channel_id)
            try:
                found = {}
                for source in SOURCES.values():
                    if source.direct_only and not reaches_camera:
                        continue
                    capabilities = await source.read_capabilities(link, remote)
                    specs = {spec.key: spec for spec in source.settings}
                    found.update(
                        {
                            key: ImageCapability.from_library(capability, specs[key])
                            for key, capability in capabilities.items()
                        }
                    )
                if reaches_camera:
                    found.update(await self._added_settings(link, remote))
                    profile.settings.extend(
                        await stream_settings(
                            link,
                            self._optional,
                            channel_id,
                            remote,
                            {stream.rank for stream in channel.streams},
                        )
                    )
                channel.image = found
                channel.strobe_trigger = reaches_camera and any(
                    key.startswith("strobe_") for key in found
                )
                channel.ptz = await _ptz_capability(link, remote)
                if (
                    channel.ptz is None
                    and link is self.link
                    and profile.shape.records
                    and channel.source == ChannelSource.PROXY
                    and await ptz_proxy.has_proxy_ptz(
                        link,
                        remote,
                        refused=ptz_proxy.DIRECT_CAPABILITIES.format(channel=remote)
                        in link.unsupported,
                    )
                ):
                    # These recorders move and focus their cameras only through proxy calls.
                    channel.ptz = PtzProfile(
                        pan_tilt=True,
                        zoom=True,
                        presets=_preset_names(await ptz_proxy.presets(link, remote)),
                        proxy=True,
                    )
                if link is not self.link:
                    status = await read_status(link, memory_in_mb=False)
                    channel.health = status is not None
                    channel.storage = storage_units(await Storage(link).disks())
                    channel.armable_inputs = tuple(await IO(link).armed() or ())
            except (BadCredentials, LockedOut) as err:
                if self.is_main_link_fault(channel_id):
                    raise
                self.report_channel_fault(channel_id, err)
            except BridgeFault as err:
                _LOGGER.debug("Channel capabilities incomplete: %s", type(err).__name__)

        if profile.intercom is not None:
            profile.settings.extend(
                await door_station_settings(
                    self.link,
                    self._optional,
                    profile.intercom.doors,
                    volumes=not any(
                        "speaker_volume" in channel.image for channel in profile.channels.values()
                    ),
                )
            )

    async def _optional[T](self, read: Awaitable[T]) -> T | None:
        """A read the setup can do without: None where it fails; refused logins raise."""
        try:
            return await read
        except (BadCredentials, LockedOut):
            raise
        except BridgeFault as err:
            _LOGGER.debug("Optional resource unreadable: %s", type(err).__name__)
            return None

    async def _added_settings(self, link: IsapiLink, remote: str) -> dict[str, ImageCapability]:
        """The settings of channel_settings.ADDED; one that fails does not cost the others."""
        found = {}
        for source in ADDED.values():
            capabilities = await self._optional(source.read_capabilities(link, remote)) or {}
            for spec in source.settings:
                if spec.key in capabilities:
                    found[spec.key] = ImageCapability.from_library(capabilities[spec.key], spec)
        return found

    async def _read_holidays(self) -> tuple[Holiday, ...]:
        """The holidays of the device's schedules; none where it has none or refuses them."""
        try:
            return await System(self.link).holidays()
        except (BadCredentials, LockedOut):
            raise
        except BridgeFault as err:
            _LOGGER.debug("Holidays unreadable: %s", type(err).__name__)
            return ()

    @callback
    def register_devices(self) -> None:
        registry = dr.async_get(self.hass)
        main = registry.async_get_or_create(
            config_entry_id=self.entry.entry_id,
            **identity.main_device_fields(self.profile, self.link.endpoint.base),
        )
        self.device_ids[None] = main.id
        if not identity.uses_channel_devices(self.profile):
            for channel_id in self.profile.channels:
                self.device_ids[channel_id] = main.id
            return
        for channel in self.profile.channels.values():
            route = self.routes.get(channel.channel_id)
            subentry_id = route.subentry_id if route else None
            info = identity.channel_device_fields(self.profile, channel, main.id)
            if route is not None:
                info["configuration_url"] = route.link.endpoint.base
            # A channel with a direct camera link belongs to that link; move it explicitly
            # when a link was added or removed since the device was created.
            existing = registry.async_get_device_by_identifier(
                next(iter(info["identifiers"])), self.entry.entry_id
            )
            if existing is not None and existing.config_subentry_id != subentry_id:
                registry.async_update_device(existing.id, new_config_subentry_id=subentry_id)
            device = registry.async_get_or_create(
                config_entry_id=self.entry.entry_id, config_subentry_id=subentry_id, **info
            )
            self.device_ids[channel.channel_id] = device.id

    def subentry_of(self, channel_id: str | None) -> str | None:
        """The channel link sub-entry whose device shows this channel's entities."""
        if channel_id is None or self.device_ids.get(channel_id) == self.device_ids.get(None):
            return None
        route = self.routes.get(channel_id)
        return route.subentry_id if route else None

    def _wants_stream(self) -> bool:
        return self.entry.options.get(OPT_EVENT_PATH, EVENT_PATH_STREAM) != EVENT_PATH_WEBHOOK

    @property
    def receives_events(self) -> bool:
        """False for firmware without an event stream, unless a webhook stands in for it."""
        # shortcut: device-wide; channels with their own camera link lose events too on such
        # firmware. Make it per channel if a DVR without a stream ever has camera links.
        return self.profile.has_alert_stream or webhook_wanted(self.entry)

    def start_feeds(self) -> None:
        # Door stations get the stream as well (tamper, motion, inputs). Their doorbell comes
        # from the call status polling and stays available when the stream drops.
        if not self._wants_stream() or not self.profile.has_alert_stream:
            return
        raw_events.install()
        camera_channels = frozenset(
            cid for cid, route in self.routes.items() if route.events_from_camera and route.healthy
        )
        main = RecorderAlarmFeed(
            self.link,
            self.router.make_handler(Origin(MAIN_FEED, exclusive_channels=camera_channels)),
            lambda up, fault: self.router.feed_state(MAIN_FEED, up, fault),
        )
        self.feeds[MAIN_FEED] = main
        for channel_id in camera_channels:
            route = self.routes[channel_id]
            name = f"channel_{channel_id}"
            self.feeds[name] = RecorderAlarmFeed(
                route.link,
                self.router.make_handler(
                    Origin(name, channel_map={route.remote_channel: channel_id})
                ),
                lambda up, fault, n=name: self.router.feed_state(n, up, fault),
            )
        for feed in self.feeds.values():
            feed.start(
                lambda coro, name: self.entry.async_create_background_task(self.hass, coro, name)
            )

    def schedule_audit(self) -> None:
        self.entry.async_create_background_task(self.hass, self.async_run_audit(), "audit")
        # All polls stop with Home Assistant: its HTTP session closes before the timers do (#120).
        unsubscribe = async_track_time_interval(
            self.hass, self._audit_tick, AUDIT_INTERVAL, cancel_on_shutdown=True
        )
        self._unsubs.append(unsubscribe)
        self.entry.async_on_unload(unsubscribe)

    @callback
    def _audit_tick(self, _now: datetime) -> None:
        self.entry.async_create_background_task(self.hass, self.async_run_audit(), "audit")

    async def async_run_audit(self) -> None:
        main_feed = self.feeds.get(MAIN_FEED)
        skew = None
        if main_feed and main_feed.stats.heartbeats:
            local = dt_util.now().utcoffset() or timedelta(0)
            skew = clock_skew_of(main_feed.clock_offset, local).total_seconds()
        items: list[AuditItem] = []
        if self.profile.cloud and self.profile.cloud.stream_encrypted:
            items.append(AuditItem(AuditFinding.STREAM_ENCRYPTED))
        if self.profile.default_password or self.profile.risky_password:
            items.append(AuditItem(AuditFinding.DEFAULT_PASSWORD))
        if self.link.auth_scheme == "basic" and self.link.endpoint.scheme == "http":
            items.append(AuditItem(AuditFinding.BASIC_OVER_HTTP))
        if skew is not None and abs(skew) > 300:
            items.append(AuditItem(AuditFinding.CLOCK_SKEW, detail=f"{skew:.0f}"))
        for channel in self.profile.channels.values():
            if channel.online is False:
                continue
            link, remote = self.route(channel.channel_id)
            for kind in sorted(channel.switchable):
                try:
                    state = await Detections(link).read(Detection(kind.value), int(remote))
                except (BadCredentials, LockedOut) as err:
                    _LOGGER.debug("Audit skipped: %s", type(err).__name__)
                    return
                except BridgeFault as err:
                    # One camera that does not answer leaves out its findings, not the audit.
                    _LOGGER.debug(
                        "Audit of channel %s %s skipped: %s",
                        channel.channel_id,
                        kind.value,
                        type(err).__name__,
                    )
                    continue
                if state is None:
                    continue
                trigger = self.profile.trigger_for(kind, channel.channel_id)
                if state.enabled:
                    if trigger is not None and not trigger.notifies_center:
                        items.append(
                            AuditItem(
                                AuditFinding.CENTER_LINK_MISSING,
                                channel.channel_id,
                                kind,
                                trigger.trigger_id,
                            )
                        )
                    if state.area_defined is False:
                        items.append(AuditItem(AuditFinding.AREA_MISSING, channel.channel_id, kind))
                elif trigger is not None and trigger.notifies_center and kind is not Kind.MOTION:
                    items.append(AuditItem(AuditFinding.DETECTION_OFF, channel.channel_id, kind))
                if (
                    kind is Kind.MOTION
                    and self.profile.shape.records
                    and state.enabled
                    and state.target_filter
                ):
                    items.append(
                        AuditItem(
                            AuditFinding.RECORDER_TARGET_FILTER,
                            channel.channel_id,
                            kind,
                            detail=",".join(state.target_filter),
                        )
                    )
        self.audit_items = sorted(items, key=lambda item: item.key)
        self.audited = True
        self._publish_audit(self.audit_items)

    def schedule_intercom_poll(self) -> None:
        caps = self.profile.intercom
        if caps is None or not (
            caps.has_call_status or self.profile.door_contacts or self.profile.hold_doors
        ):
            return
        self.entry.async_create_task(self.hass, self.async_poll_intercom(), "intercom_poll")
        unsubscribe = async_track_time_interval(
            self.hass, self._intercom_tick, INTERCOM_INTERVAL, cancel_on_shutdown=True
        )
        self._unsubs.append(unsubscribe)
        self.entry.async_on_unload(unsubscribe)

    @callback
    def _intercom_tick(self, _now: datetime) -> None:
        self.entry.async_create_background_task(
            self.hass, self.async_poll_intercom(), "intercom_poll"
        )

    async def async_poll_intercom(self) -> None:
        if self._intercom_busy:
            return
        self._intercom_busy = True
        try:
            caps = self.profile.intercom
            if caps is not None and caps.has_call_status:
                await self._poll_call_status()
            if self.profile.door_contacts or self.followed_doors:
                await self.async_read_doors()
        except (BadCredentials, LockedOut) as err:
            if isinstance(err, LockedOut):
                self.report_lockout(err)
            elif isinstance(err, BadCredentials):
                self.entry.async_start_reauth(self.hass)
        except BridgeFault as err:
            _LOGGER.debug("Intercom poll skipped: %s", type(err).__name__)
        finally:
            self._intercom_busy = False

    async def _poll_call_status(self) -> None:
        status = await read_call_status(self.link)
        if status is None:
            return
        current = self.refresher.data.call_status if self.refresher.data else None
        if status in ("ringing", "on_call") and current not in ("ringing", "on_call"):
            self.router.fire_doorbell()
        if self.refresher.data is not None and self.refresher.data.call_status != status:
            new_data = replace(self.refresher.data, call_status=status)
            self.refresher.async_set_updated_data(new_data)

    async def async_read_doors(self) -> None:
        """Read the contact and the mode of the doors; one request answers both."""
        status = await door_contacts.read(self.link)
        data = self.refresher.data
        if data is None:
            return
        contacts, modes = door_contacts.parse(status), door_contacts.parse_modes(status)
        if (data.door_contacts, data.door_modes) != (contacts, modes):
            self.refresher.async_set_updated_data(
                replace(data, door_contacts=contacts, door_modes=modes)
            )

    def schedule_access_log(self) -> None:
        """Door stations keep tamper, door and access events in a log instead of pushing them."""
        if self.profile.intercom is None:
            return
        self.access_log = AccessLog(self.link)
        self.entry.async_create_task(self.hass, self.async_poll_access_log(), "access_log")
        seconds = float(self.entry.options.get(OPT_ACCESS_LOG_SECONDS, DEFAULT_ACCESS_LOG_SECONDS))
        self._access_log_unsub = async_track_time_interval(
            self.hass,
            self._access_log_tick,
            timedelta(seconds=seconds),
            cancel_on_shutdown=True,
        )
        self._unsubs.append(self._stop_access_log)

    @callback
    def _stop_access_log(self) -> None:
        if self._access_log_unsub is not None:
            self._access_log_unsub()
            self._access_log_unsub = None

    @callback
    def _access_log_tick(self, _now: datetime) -> None:
        self.entry.async_create_background_task(
            self.hass, self.async_poll_access_log(), "access_log"
        )

    async def async_poll_access_log(self) -> None:
        log = self.access_log
        if log is None or self._access_log_busy:
            return
        self._access_log_busy = True
        try:
            frames = await log.poll()
        except Unsupported:
            if log.supported is False:
                _LOGGER.debug("%s has no access event log", self.link.endpoint.host)
                self._stop_access_log()
            return
        except LockedOut as err:
            self.report_lockout(err)
            return
        except BadCredentials:
            self.entry.async_start_reauth(self.hass)
            return
        except BridgeFault as err:
            _LOGGER.debug("Access event log poll skipped: %s", type(err).__name__)
            return
        finally:
            self._access_log_busy = False
        handle = self.router.make_handler(Origin("access_log"))
        ringing_polled = self.profile.intercom is not None and self.profile.intercom.has_call_status
        zone = await self._device_zone() if frames else None
        for frame in (access.zoned(frame, zone) for frame in frames):
            if access.is_own_operation(frame):
                # A login, a status read and the like: the router drops it, so the log says so
                # instead of listing it like an event (#109).
                _LOGGER.debug(
                    "Access event log of %s: %s (%s) left out, an operation on the device",
                    self.link.endpoint.host,
                    frame.raw_type,
                    frame.description,
                )
                continue
            _LOGGER.debug(
                "Access event log of %s: %s (%s)",
                self.link.endpoint.host,
                frame.raw_type,
                frame.description,
            )
            if ringing_polled and frame.raw_type == "doorbell":
                continue  # the call status polling rings the bell already
            handle(self._door_station_motion(frame))

    async def _device_zone(self) -> timedelta | None:
        """How far the device's wall clock is ahead of UTC; read hourly, None if unknown."""
        if self._zone_read is not None and time.monotonic() - self._zone_read < DEVICE_ZONE_SECONDS:
            return self._zone
        try:
            document = await self.link.read_xml(SYSTEM_TIME, optional=True)
        except BridgeFault:
            return self._zone
        local = document.text("localTime") if document is not None else None
        self._zone = wall_offset(local, datetime.now(UTC)) if local else None
        self._zone_read = time.monotonic()
        return self._zone

    def _door_station_motion(self, frame: FeedFrame) -> FeedFrame:
        """An access log entry for the motion of the door station's camera, as motion (#109)."""
        if (frame.extra.get("major"), frame.extra.get("minor")) != DOOR_STATION_MOTION:
            return frame
        camera = DOOR_STATION_CAMERA if DOOR_STATION_CAMERA in self.profile.channels else None
        return replace(frame, raw_type="VMD", channel_id=camera)

    @callback
    def update_cloud_state(self, state: CloudLinkState) -> None:
        """Take over re-read Hik-Connect settings and keep the encryption repair in step."""
        if state == self.profile.cloud:
            return
        self.profile.cloud = state
        if not self.audited:
            return
        items = [
            item for item in self.audit_items if item.finding is not AuditFinding.STREAM_ENCRYPTED
        ]
        if state.stream_encrypted:
            items.append(AuditItem(AuditFinding.STREAM_ENCRYPTED))
        self.audit_items = sorted(items, key=lambda item: item.key)
        self._publish_audit(self.audit_items)

    @callback
    def _publish_audit(self, items: list[AuditItem]) -> None:
        wanted: set[str] = set()
        for item in items:
            issue_key = f"audit_{item.key}"
            placeholders = {
                "device": self.entry.title,
                "channel": self._channel_name(item.channel_id) if item.channel_id else "",
                "kind": item.kind.value if item.kind else "",
                "detail": item.detail or "",
            }
            fixable = item.finding == AuditFinding.CENTER_LINK_MISSING
            self._issue(
                issue_key,
                item.finding.value,
                placeholders,
                fixable=fixable,
                data={"trigger_id": item.trigger_id} if item.trigger_id else None,
                severity=ir.IssueSeverity.ERROR
                if item.finding == AuditFinding.DEFAULT_PASSWORD
                else ir.IssueSeverity.WARNING,
            )
            wanted.add(self._issue_id(issue_key))
        prefix = self._issue_id("audit_")
        registry = ir.async_get(self.hass)
        for domain, issue_id in list(registry.issues):
            if domain == DOMAIN and issue_id.startswith(prefix) and issue_id not in wanted:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    async def async_shutdown(self) -> None:
        for relay in self.live_relays.values():
            await relay.close()
        self.live_relays.clear()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for feed in self.feeds.values():
            await feed.stop()
        self.feeds.clear()
        self.router.shutdown()
        for link in (self.link, *(route.link for route in self.routes.values())):
            recordings.forget(link)
            event_log.forget(link)
            pictures.forget(link)

    # --------------------------------------------------------- reporting

    def _issue_id(self, key: str) -> str:
        return f"{self.entry.entry_id}_{key}"

    def _channel_name(self, channel_id: str | None) -> str:
        if channel_id is None:
            return ""
        channel = self.profile.channels.get(channel_id)
        return channel.name if channel else channel_id

    def _issue(
        self,
        key: str,
        translation_key: str,
        placeholders: dict[str, str],
        *,
        fixable: bool = False,
        data: dict | None = None,
        severity: ir.IssueSeverity = ir.IssueSeverity.WARNING,
    ) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id(key),
            is_fixable=fixable,
            is_persistent=False,
            severity=severity,
            translation_key=translation_key,
            translation_placeholders={"device": self.entry.title, **placeholders},
            data={"entry_id": self.entry.entry_id, **(data or {})},
        )

    @callback
    def report_lockout(self, err: LockedOut) -> None:
        minutes = str(round((err.retry_after or 1800) / 60))
        self._issue("locked", "locked_out", {"minutes": minutes}, severity=ir.IssueSeverity.ERROR)

    @callback
    def clear_lockout(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id("locked"))

    @callback
    def report_live_failure(self) -> None:
        """The decrypting live relay was refused (code, login or Basic-only RTSP)."""
        self._issue("live_decryption", "live_decryption_failed", {})

    @callback
    def clear_live_failure(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id("live_decryption"))

    @callback
    def feed_connected(self, name: str) -> None:
        """A feed is up again: a refusal for taken slots is over."""
        if self._slots_full.pop(name, 0) >= SLOTS_FULL_REPORT_AFTER:
            _LOGGER.info("%s accepts the event stream again", self._feed_source(name))
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(f"event_slots_full_{name}"))

    def _feed_source(self, name: str) -> str:
        if name == MAIN_FEED:
            return self.link.endpoint.host
        channel_id = name.removeprefix("channel_")
        route = self.routes.get(channel_id)
        return route.link.endpoint.host if route else self._channel_name(channel_id)

    @callback
    def _report_slots_full(self, name: str) -> None:
        """The device keeps refusing the event stream: all its arming slots are taken (#110).

        Some recorders keep the slot of a connection that is gone (a restart of Home
        Assistant) until they reboot; an open web interface takes one too. Without this the
        only sign is the event connection sensor staying off.
        """
        count = self._slots_full.get(name, 0) + 1
        self._slots_full[name] = count
        if count != SLOTS_FULL_REPORT_AFTER:
            return
        _LOGGER.warning(
            "%s refuses the event stream: all its event stream slots are taken "
            "(deployExceedMax). Another client holds the slot, or the device kept it for an "
            "earlier connection; events stay off until it is free (a reboot of the device frees "
            "it) or the webhook event path is used. Still retrying",
            self._feed_source(name),
        )
        channel_id = None if name == MAIN_FEED else name.removeprefix("channel_")
        self._issue(
            f"event_slots_full_{name}",
            "event_slots_full",
            {"source": self._channel_name(channel_id) or self.entry.title},
        )

    @callback
    def report_channel_fault(self, channel_id: str, err: BaseException) -> None:
        route = self.routes.get(channel_id)
        if route is None:
            return
        route.healthy = False
        if isinstance(err, BadCredentials | LockedOut):
            self._issue(
                f"channel_auth_{channel_id}",
                "channel_link_auth",
                {"channel": self._channel_name(channel_id)},
                severity=ir.IssueSeverity.ERROR,
            )
        else:
            _LOGGER.info(
                "Direct link of channel %s unavailable (%s); using the recorder instead",
                channel_id,
                type(err).__name__,
            )

    @callback
    def report_feed_fault(self, name: str, fault: BridgeFault) -> None:
        if slots_full(fault):
            self._report_slots_full(name)
        elif isinstance(fault, LockedOut):
            self.report_lockout(fault)
        elif isinstance(fault, BadCredentials):
            if name == MAIN_FEED:
                self.entry.async_start_reauth(self.hass)
            else:
                self.report_channel_fault(name.removeprefix("channel_"), fault)
