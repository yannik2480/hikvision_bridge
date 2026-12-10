"""Turns device notifications into entity state, event entities and bus events.

Every router belongs to exactly one config entry; there is no lookup across entries.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import time
from typing import TYPE_CHECKING, Any

from aiohikvision.isapi.wire.faults import Unsupported
from aiohikvision.isapi.wire.feed import FeedFrame
from aiohikvision.parsers.vocabulary import DEVICE_WIDE, Kind, canonical
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from ..const import BUS_EVENT, DOMAIN, GRACE_BEFORE_UNAVAILABLE
from . import access, recordings
from .faults import BridgeFault
from .profile import ChannelSource
from .raw_events import DYN_KEY, RAW_KEY

if TYPE_CHECKING:
    from .bridge import DeviceBridge

RECENT_PER_CHANNEL = 10
MAX_UNKNOWN_CHANNELS = 32
# A hybrid DVR sends the motion of analog input N again as dynChannelID 32 + N (#87).
DYN_ANALOG_OFFSET = 32
DEVICE_SCOPE = "device"


def signal_state(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_state"


def signal_trigger(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_trigger"


@dataclass(frozen=True, slots=True)
class Origin:
    """Where a feed's frames belong: which channel ids map to which entry channels."""

    name: str
    channel_map: dict[str, str] | None = None  # remote channel -> entry channel
    exclusive_channels: frozenset[str] = frozenset()  # entry channels served by other feeds

    def place(self, frame: FeedFrame) -> str | None:
        if frame.channel_id is None:
            return None
        if self.channel_map is not None:
            return self.channel_map.get(frame.channel_id, frame.channel_id)
        return frame.channel_id


@dataclass(slots=True)
class Hit:
    channel: str  # entry channel id or "device"
    kind: Kind
    frame: FeedFrame


class EventRouter:
    def __init__(self, hass: HomeAssistant, bridge: DeviceBridge, hold_seconds: float) -> None:
        self.hass = hass
        self._bridge = bridge
        self._hold = hold_seconds
        self._active: dict[tuple[str, str], float] = {}
        self._timers: dict[tuple[str, str], CALLBACK_TYPE] = {}
        self._targets: dict[tuple[str, str], float] = {}
        self._feeds_up: dict[str, bool] = {}
        self._feeds_down_since: dict[str, float] = {}
        # Feeds whose device has no usable event stream: down, but not a reason for unavailable.
        self._feeds_unsupported: set[str] = set()
        self.recent: dict[str, deque[dict[str, Any]]] = {}
        # Per scope and event type: the masked text of the last notification as sent (#87).
        self.raw: dict[str, dict[str, str]] = {}
        # Per unknown channel id: how many events, and the last one's type and channel name.
        self.unknown_channels: dict[str, dict[str, Any]] = {}
        # Last plate notification per channel (ANPR), for the plate sensor.
        self.last_plate: dict[str, FeedFrame] = {}
        self.latency_ms: float | None = None
        # Access entries the stream and the access log both bring, let through once (#105).
        self._same_entries = access.SameEntries()

    # ---------------------------------------------------------- availability

    @callback
    def feed_state(self, name: str, connected: bool, fault: BridgeFault | None) -> None:
        self._feeds_up[name] = connected
        if isinstance(fault, Unsupported):
            self._feeds_unsupported.add(name)
        elif connected or fault is None:
            self._feeds_unsupported.discard(name)
        if connected:
            self._feeds_down_since.pop(name, None)
            self._bridge.feed_connected(name)
        else:
            self._feeds_down_since.setdefault(name, time.monotonic())
        async_dispatcher_send(self.hass, signal_state(self._bridge.entry.entry_id), None)
        if fault is not None:
            self._bridge.report_feed_fault(name, fault)

    def feeds_healthy(self) -> bool:
        """True while every feed is up or has been down for less than the grace period."""
        now = time.monotonic()
        grace = GRACE_BEFORE_UNAVAILABLE.total_seconds()
        for name, up in self._feeds_up.items():
            if name in self._feeds_unsupported:
                continue
            if not up and now - self._feeds_down_since.get(name, now) >= grace:
                return False
        return True

    def feed_connected(self, name: str) -> bool:
        return self._feeds_up.get(name, False)

    # ----------------------------------------------------------------- state

    def is_active(self, channel: str, key: str) -> bool:
        expiry = self._active.get((channel, key))
        return expiry is not None and expiry > time.monotonic()

    # ---------------------------------------------------------------- intake

    @callback
    def make_handler(self, origin: Origin) -> Callable[[FeedFrame], None]:
        def handle(frame: FeedFrame) -> None:
            self._intake(origin, frame)

        return handle

    @callback
    def _intake(self, origin: Origin, frame: FeedFrame) -> None:
        if access.is_own_operation(frame):
            return  # a login or status read of the device: the integration's own polling (#109)
        if not self._same_entries.first(origin.name, frame):
            return  # came from the other source already
        frame = access.named(frame)
        kind = canonical(frame.raw_type)
        known = True
        channel = origin.place(frame)
        if channel is not None and origin.channel_map is None:
            channel = self._analog_input(channel, frame) or channel
        if channel is not None and channel in origin.exclusive_channels:
            return  # another feed (direct camera link) owns this channel's events
        if kind == Kind.IO:
            scope = DEVICE_SCOPE
            key = f"io:{frame.port_id or frame.channel_id or '?'}"
        elif kind in DEVICE_WIDE or channel is None or self._door_access(kind):
            scope = DEVICE_SCOPE
            key = kind.value
        else:
            scope = channel
            key = kind.value
            if channel not in self._bridge.profile.channels:
                self._note_unknown(channel, frame)
                known = False

        if frame.device_time is not None and origin.name != "access_log":
            self.latency_ms = round((frame.received - frame.device_time).total_seconds() * 1000)
        if known:
            self._remember(scope, kind, frame)
        if scope != DEVICE_SCOPE and origin.channel_map is None:
            # Recordings the device's own events start show which clock it searches on.
            recordings.note_event(self._bridge.link, frame.received)

        if known and kind == Kind.ANPR and frame.plate is not None and frame.is_active:
            self.last_plate[scope] = frame

        if frame.is_active and not known:
            pass  # a device-made channel id gets no state of its own
        elif frame.is_active:
            if kind == Kind.DOORBELL and self.is_active(scope, key):
                return
            self._activate((scope, key))
            for target in frame.targets:
                self._activate((scope, f"target:{target}"))
            async_dispatcher_send(
                self.hass, signal_trigger(self._bridge.entry.entry_id), Hit(scope, kind, frame)
            )
        elif kind == Kind.IO:
            # An input reports its real state; detections end when the hold runs out.
            self._deactivate((scope, key))
        if kind == Kind.STORAGE:
            self._bridge.refresher.request_full()
        self._fire_bus_event(scope, kind, frame)
        async_dispatcher_send(self.hass, signal_state(self._bridge.entry.entry_id), (scope, key))

    def _analog_input(self, channel: str, frame: FeedFrame) -> str | None:
        """The analog input a hybrid DVR means by a ``dynChannelID`` above 32 (#87).

        An iDS-7216HQHI-M2/S sent the motion of A1 as dynChannelID 33 and of A2 as 34, while
        its inputs are 1-16 and its IP cameras sit at 17 and up. Only an id the device never
        listed, sent without a ``channelID``, whose input minus 32 is a local channel, moves.

        A DS-7608NI-I2/8P posted the detections of its IP cameras 1-4 to the alarm server as
        ``channelID`` 33-36 (#114). A plain ``channelID`` above 32 that the device never listed
        moves to the IP camera at that id minus 32; an analog input there keeps it unknown.
        """
        channels = self._bridge.profile.channels
        if channel in channels or not channel.isdigit():
            return None
        number = int(channel) - DYN_ANALOG_OFFSET
        if number < 1:
            return None
        target = channels.get(str(number))
        wanted = ChannelSource.LOCAL if frame.extra.get(DYN_KEY) else ChannelSource.PROXY
        if getattr(target, "source", None) != wanted:
            return None
        return str(number)

    def _door_access(self, kind: Kind) -> bool:
        """Door stations report access events (AccessControllerEvent, log entries) without a
        channel of their own; they belong to the device."""
        return kind is Kind.OTHER and self._bridge.profile.intercom is not None

    def _note_unknown(self, channel: str, frame: FeedFrame) -> None:
        """Count an event of a channel the device never listed; the table stays small. The
        type and channel name the device sent with it show which camera it meant (#87)."""
        seen = self.unknown_channels
        if channel not in seen and len(seen) >= MAX_UNKNOWN_CHANNELS:
            del seen[next(iter(seen))]
        count = seen[channel]["count"] if channel in seen else 0
        seen[channel] = {
            "count": count + 1,
            "raw_type": frame.raw_type,
            "channel_name": frame.channel_name,
        }
        if raw := frame.extra.get(RAW_KEY):
            seen[channel]["raw"] = raw

    def _activate(self, slot: tuple[str, str]) -> None:
        self._active[slot] = time.monotonic() + self._hold
        if (cancel := self._timers.pop(slot, None)) is not None:
            cancel()
        self._timers[slot] = async_call_later(self.hass, self._hold, self._expire_job(slot))

    def _deactivate(self, slot: tuple[str, str]) -> None:
        self._active.pop(slot, None)
        if (cancel := self._timers.pop(slot, None)) is not None:
            cancel()

    def _expire_job(self, slot: tuple[str, str]) -> Callable[[datetime], None]:
        @callback
        def release(_now: datetime) -> None:
            self._timers.pop(slot, None)
            if not self.is_active(*slot):
                self._active.pop(slot, None)
                async_dispatcher_send(self.hass, signal_state(self._bridge.entry.entry_id), slot)

        return release

    def _remember(self, scope: str, kind: Kind, frame: FeedFrame) -> None:
        bucket = self.recent.setdefault(scope, deque(maxlen=RECENT_PER_CHANNEL))
        bucket.append(
            {
                "kind": kind.value,
                "raw_type": frame.raw_type,
                # As the device sent them: a recorder that numbers its event channels
                # differently from its inputs shows here (#87).
                "channel": frame.channel_id,
                "channel_name": frame.channel_name,
                "via": frame.extra.get("via"),
                "state": frame.state,
                "targets": list(frame.targets),
                "region": frame.region_id,
                "plate": frame.plate.number if frame.plate else None,
                "device_time": frame.device_time.isoformat() if frame.device_time else None,
                "received": frame.received.isoformat(),
            }
        )
        if raw := frame.extra.get(RAW_KEY):
            self.raw.setdefault(scope, {})[frame.raw_type] = raw

    def _fire_bus_event(self, scope: str, kind: Kind, frame: FeedFrame) -> None:
        device_id = self._bridge.ha_device_id(None if scope == DEVICE_SCOPE else scope)
        self.hass.bus.async_fire(
            BUS_EVENT,
            {
                "device_id": device_id,
                "entry_id": self._bridge.entry.entry_id,
                "channel": None if scope == DEVICE_SCOPE else scope,
                "kind": kind.value,
                "raw_type": frame.raw_type,
                "state": frame.state,
                "targets": list(frame.targets),
                "region": frame.region_id,
                "port": frame.port_id,
                "anpr": frame.plate.as_dict() if frame.plate else None,
                "device_time": frame.device_time.isoformat() if frame.device_time else None,
                "received": frame.received.isoformat(),
                "door": None,
                "major": None,
                "minor": None,
                "access": None,
                "card": None,
                **access.details(frame),
            },
        )

    @callback
    def fire_doorbell(self) -> None:
        if self.is_active(DEVICE_SCOPE, Kind.DOORBELL.value):
            return
        frame = FeedFrame(raw_type="doorbell", state="active")
        self._intake(Origin("intercom"), frame)

    @callback
    def shutdown(self) -> None:
        for cancel in self._timers.values():
            cancel()
        self._timers.clear()
