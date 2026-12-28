"""Websocket commands of the recordings panel and card: cameras, timeline, playback."""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
from typing import Any

from aiohikvision.isapi.wire.faults import detail
from aiohikvision.isapi.wire.scrub import scrubbed_logger
from homeassistant.components import websocket_api
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    CONF_ENTRY_KIND,
    DOMAIN,
    KIND_CLOUD,
    OPT_HIDDEN_CHANNELS,
    OPT_RTSP_PORT,
    RTSP_PORT_DEFAULT,
    SUBENTRY_CHANNEL_LINK,
)
from .runtime import event_log, event_reads, identity, recordings, sessions
from .runtime.bridge import DeviceBridge
from .runtime.faults import BridgeFault
from .runtime.playback import pick_source, sources
from .runtime.profile import DeviceProfile
from .views import encode_token

_LOGGER = scrubbed_logger(__name__)

MAX_WINDOW = timedelta(days=2)
# Before the wanted moment: the recording that contains it may have started earlier.
LOOK_BACK = timedelta(hours=3)
LOOK_AHEAD = timedelta(hours=6)
# Events marked read in one message; a clip opened at a time holds only a few.
MAX_MARKED = 200
# Entity id of a marker that comes from the recorder: there is no sensor behind it.
_RECORDER_PREFIX = "recorder:"

_CHANNEL = {
    vol.Required("entry_id"): str,
    vol.Required("channel_id"): str,
    vol.Required("source"): str,
}
_CAMERA = {vol.Required("entry_id"): str, vol.Required("channel_id"): str}
_EVENT_ITEM = {vol.Required("entity_id"): str, vol.Required("start"): str}


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_cameras)
    websocket_api.async_register_command(hass, ws_timeline)
    websocket_api.async_register_command(hass, ws_days)
    websocket_api.async_register_command(hass, ws_playback_start)
    websocket_api.async_register_command(hass, ws_playback_stop)
    websocket_api.async_register_command(hass, ws_playback_ended)
    websocket_api.async_register_command(hass, ws_live_sound)
    websocket_api.async_register_command(hass, ws_events_read)
    websocket_api.async_register_command(hass, ws_events_read_all)


def _bridges(hass: HomeAssistant) -> list[DeviceBridge]:
    found = []
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        bridge = getattr(entry, "runtime_data", None)
        if entry.data.get(CONF_ENTRY_KIND) != KIND_CLOUD and isinstance(bridge, DeviceBridge):
            found.append(bridge)
    return found


def _bridge(hass: HomeAssistant, entry_id: str) -> DeviceBridge | None:
    return next((b for b in _bridges(hass) if b.entry.entry_id == entry_id), None)


def _time(value: str) -> datetime:
    moment = dt_util.parse_datetime(value)
    if moment is None:
        raise vol.Invalid("invalid time")
    return dt_util.as_utc(moment)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/cameras",
        # The dashboard card finds its camera here, hidden or not; the panel lists visible ones.
        vol.Optional("include_hidden", default=False): bool,
    }
)
@callback
def ws_cameras(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    registry = er.async_get(hass)
    cameras: list[dict[str, Any]] = []
    for bridge in _bridges(hass):
        profile = bridge.profile
        hidden = set(bridge.entry.options.get(OPT_HIDDEN_CHANNELS, []))
        for channel in profile.channels.values():
            if channel.channel_id in hidden and not msg["include_hidden"]:
                continue
            live = {}
            for rank, quality in ((1, "high"), (2, "low")):
                entity_id = _enabled(
                    registry, Platform.CAMERA, profile, channel.channel_id, f"stream_{rank}"
                )
                if entity_id is not None:
                    live[quality] = entity_id
            # PTZ buttons the user has on, for the live view of the panel (#101): direction ->
            # button entity, in the order the buttons are made.
            ptz = {}
            for direction in channel.ptz.directions if channel.ptz is not None else ():
                entity_id = _enabled(
                    registry, Platform.BUTTON, profile, channel.channel_id, f"ptz_{direction}"
                )
                if entity_id is not None:
                    ptz[direction] = entity_id
            main = channel.main_stream
            cameras.append(
                {
                    "entry_id": bridge.entry.entry_id,
                    "device": bridge.entry.title,
                    "channel_id": channel.channel_id,
                    "name": identity.channel_name(hass, bridge.entry.entry_id, profile, channel),
                    "online": channel.online is not False,
                    "sources": [s.key for s in sources(bridge, channel.channel_id)],
                    "live": live,
                    "ptz": ptz,
                    # Detection sensors: entity id -> kind, for the symbols on the preview (#140).
                    "events": _event_entities(hass, bridge, channel.channel_id),
                    "audio": {str(s.rank): s.audio for s in channel.streams if s.rank <= 2},
                    "audio_codec": {
                        str(s.rank): s.audio_codec for s in channel.streams if s.rank <= 2
                    },
                    "codec": main.codec if main else None,
                    "resolution": f"{main.width}x{main.height}" if main and main.width else None,
                }
            )
    connection.send_result(msg["id"], {"cameras": cameras})


def _enabled(
    registry: er.EntityRegistry,
    platform: Platform,
    profile: DeviceProfile,
    channel_id: str,
    feature: str,
) -> str | None:
    """The entity id of a channel's entity, unless it is missing or switched off."""
    uid = identity.entity_uid(profile, channel_id, feature)
    entity_id = registry.async_get_entity_id(platform, DOMAIN, uid)
    entry = registry.async_get(entity_id) if entity_id else None
    return entity_id if entry is not None and entry.disabled_by is None else None


def _event_entities(hass: HomeAssistant, bridge: DeviceBridge, channel_id: str) -> dict[str, str]:
    """Detection binary sensors of a channel: entity id -> kind."""
    registry = er.async_get(hass)
    # The feature key drops a trailing "_", so the separator is added after it: with it inside,
    # every kind came out as "_motion" and matched no colour or symbol in the panel.
    prefixes = {
        identity.entity_uid(bridge.profile, channel_id, "event") + "_": "",
        identity.entity_uid(bridge.profile, channel_id, "target") + "_": "target_",
    }
    found: dict[str, str] = {}
    for entry in er.async_entries_for_config_entry(registry, bridge.entry.entry_id):
        if entry.domain != Platform.BINARY_SENSOR or entry.disabled_by is not None:
            continue
        for prefix, label in prefixes.items():
            if entry.unique_id.startswith(prefix):
                found[entry.entity_id] = label + entry.unique_id[len(prefix) :]
    return found


async def _events(
    hass: HomeAssistant, entities: dict[str, str], start: datetime, end: datetime
) -> list[dict[str, Any]]:
    """On-periods of the detection sensors from the recorder."""
    if not entities or "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

    states = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            start,
            end,
            list(entities),
            significant_changes_only=False,
            minimal_response=False,
            no_attributes=True,
        )
    )
    events: list[dict[str, Any]] = []
    for entity_id, changes in states.items():
        began: datetime | None = None
        for state in changes:
            moment = state.last_changed
            if state.state == "on" and began is None:
                began = max(moment, start)
            elif state.state != "on" and began is not None:
                events.append(_event(entity_id, entities[entity_id], began, moment))
                began = None
        if began is not None:
            events.append(_event(entity_id, entities[entity_id], began, min(end, dt_util.utcnow())))
    return sorted(events, key=lambda e: e["start"])


def _event(entity_id: str, kind: str, start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "kind": kind,
        "start": start.isoformat(),
        "end": max(end, start + timedelta(seconds=1)).isoformat(),
    }


# Recording kinds the recorder itself files by cause. A continuous or manual file says
# nothing about what happened, so only these become markers on the timeline.
_RECORDER_EVENT_KINDS = ("motion", "alarm", "event")
# Recorder files of one cause this close together are one marker.
_RECORDER_JOIN = timedelta(seconds=10)
# A recorder marker is dropped where Home Assistant knows the same cause: its own detection
# sensors are the finer source (they name the kind and are marked read per user).
_SAME_CAUSE = {
    "motion": {"motion", "pir", "target_human", "target_vehicle"},
    "event": {
        "intrusion",
        "line_crossing",
        "region_entrance",
        "region_exiting",
        "scene_change",
        "target_human",
        "target_vehicle",
    },
}
_OVERLAP_SLACK = timedelta(seconds=15)


def _marker(kind: str, began: datetime, ended: datetime) -> dict[str, Any]:
    return {
        "entity_id": f"{_RECORDER_PREFIX}{kind}",
        "kind": kind,
        "start": began.isoformat(),
        "end": max(ended, began + timedelta(seconds=1)).isoformat(),
        "recorder": True,
    }


def _known_at(
    known: list[dict[str, Any]], kinds: set[str], began: datetime, ended: datetime
) -> bool:
    """Whether Home Assistant already has a detection of one of the kinds at that time."""
    return any(
        ev["kind"] in kinds
        and _time(ev["start"]) < ended + _OVERLAP_SLACK
        and _time(ev["end"]) > began - _OVERLAP_SLACK
        for ev in known
    )


async def _logged_events(
    source: Any, channel_id: str, start: datetime, end: datetime, known: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Markers from the recorder's event log, for the channel, where Home Assistant has none.

    This is what a recorder that records around the clock offers: its files say nothing of
    events, but its log has every detection.
    """
    if source is None:
        return []
    channel = int(source.track) // 100 if source.track.isdigit() else None
    markers = []
    for found in await event_log.detections(source.link, start, end):
        if channel is not None and found.channel not in (None, channel):
            continue
        if _known_at(known, {found.kind, *_SAME_CAUSE.get(found.kind, ())}, found.start, found.end):
            continue
        markers.append(_marker(found.kind, found.start, found.end))
    return markers


def _recorder_events(
    found: list[recordings.Recording], known: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Markers from the kind the recorder gave its files, where Home Assistant has none.

    Home Assistant's history only holds what happened while this integration was running
    and the recorder database keeps (10 days by default). The recorder's own files carry the
    cause they were recorded for, for as long as the disk holds them.
    """
    markers: list[dict[str, Any]] = []
    for kind in _RECORDER_EVENT_KINDS:
        spans = sorted(
            ((r.start, r.end) for r in found if r.kind == kind), key=lambda span: span[0]
        )
        merged: list[list[datetime]] = []
        for began, ended in spans:
            if merged and began - merged[-1][1] <= _RECORDER_JOIN:
                merged[-1][1] = max(merged[-1][1], ended)
            else:
                merged.append([began, ended])
        covered = _SAME_CAUSE.get(kind, set())
        for began, ended in merged:
            if not _known_at(known, covered, began, ended):
                markers.append(_marker(kind, began, ended))
    return markers


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timeline",
        **_CHANNEL,
        vol.Required("start"): str,
        vol.Required("end"): str,
    }
)
@websocket_api.async_response
async def ws_timeline(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    bridge = _bridge(hass, msg["entry_id"])
    try:
        start, end = _time(msg["start"]), _time(msg["end"])
    except vol.Invalid:
        connection.send_error(msg["id"], "invalid_format", "Invalid time")
        return
    if bridge is None or msg["channel_id"] not in bridge.profile.channels:
        connection.send_error(msg["id"], "not_found", "Unknown camera")
        return
    end = min(end, start + MAX_WINDOW)
    found: list[recordings.Recording] = []
    error = None
    source = pick_source(bridge, msg["channel_id"], msg["source"])
    if source is not None:
        try:
            found = await recordings.recent_search(
                source.link, source.track, start, end, fresh=True
            )
        except BridgeFault as err:
            error = type(err).__name__
            _LOGGER.debug("No recordings list from the %s: %s", source.key, detail(err))
    events = await _events(hass, _event_entities(hass, bridge, msg["channel_id"]), start, end)
    logged = await _logged_events(source, msg["channel_id"], start, end, events)
    events = sorted(
        events + logged + _recorder_events(found, events + logged), key=lambda e: e["start"]
    )
    reads = event_reads.get(hass)
    connection.send_result(
        msg["id"],
        {
            "source": source.key if source else None,
            "error": error,
            "recordings": [
                {
                    "start": r.start.isoformat(),
                    "end": r.end.isoformat(),
                    "kind": r.kind,
                    "token": encode_token(r.playback_uri),
                }
                for r in found
            ],
            "events": [
                {
                    **ev,
                    # Markers of the recorder have no sensor to keep a read state for.
                    "read": ev.get("recorder")
                    or reads.is_read(connection.user.id, ev["entity_id"], ev["start"]),
                }
                for ev in events
            ],
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/days",
        **_CHANNEL,
        vol.Required("year"): vol.All(int, vol.Range(min=2000, max=2100)),
        vol.Required("month"): vol.All(int, vol.Range(min=1, max=12)),
    }
)
@websocket_api.async_response
async def ws_days(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Days of a month with recordings for the date picker; None if the device can't tell."""
    bridge = _bridge(hass, msg["entry_id"])
    if bridge is None or msg["channel_id"] not in bridge.profile.channels:
        connection.send_error(msg["id"], "not_found", "Unknown camera")
        return
    days = None
    source = pick_source(bridge, msg["channel_id"], msg["source"])
    if source is not None:
        try:
            days = await recordings.recorded_days(
                source.link, source.track, msg["year"], msg["month"]
            )
        except BridgeFault as err:
            _LOGGER.debug("No recorded days from the %s: %s", source.key, detail(err))
    connection.send_result(msg["id"], {"days": days})


def _event_keys(
    hass: HomeAssistant, bridge: DeviceBridge, channel_id: str, items: list[dict]
) -> list[str] | None:
    """Read keys of the events named by a client; None if one is not an event of the camera."""
    known = _event_entities(hass, bridge, channel_id)
    keys = []
    for item in items:
        if item["entity_id"] not in known:
            return None
        keys.append(event_reads.event_key(item["entity_id"], _time(item["start"]).isoformat()))
    return keys


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/events/read",
        **_CAMERA,
        vol.Required("events"): vol.All([_EVENT_ITEM], vol.Length(min=1, max=MAX_MARKED)),
        # False makes them unread again (#135).
        vol.Optional("read", default=True): bool,
    }
)
@callback
def ws_events_read(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Events the user has opened, marked read or marked unread again; only for this user."""
    bridge = _bridge(hass, msg["entry_id"])
    if bridge is None or msg["channel_id"] not in bridge.profile.channels:
        connection.send_error(msg["id"], "not_found", "Unknown camera")
        return
    try:
        keys = _event_keys(hass, bridge, msg["channel_id"], msg["events"])
    except vol.Invalid:
        connection.send_error(msg["id"], "invalid_format", "Invalid time")
        return
    if keys is None:
        connection.send_error(msg["id"], "not_found", "Unknown event")
        return
    reads = event_reads.get(hass)
    (reads.mark if msg["read"] else reads.unmark)(connection.user.id, keys)
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/events/read_all",
        **_CAMERA,
        vol.Required("start"): str,
        vol.Required("end"): str,
    }
)
@websocket_api.async_response
async def ws_events_read_all(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Every event of a time window read by this user; answers how many were unread."""
    bridge = _bridge(hass, msg["entry_id"])
    if bridge is None or msg["channel_id"] not in bridge.profile.channels:
        connection.send_error(msg["id"], "not_found", "Unknown camera")
        return
    try:
        start, end = _time(msg["start"]), _time(msg["end"])
    except vol.Invalid:
        connection.send_error(msg["id"], "invalid_format", "Invalid time")
        return
    end = min(end, start + MAX_WINDOW)
    events = await _events(hass, _event_entities(hass, bridge, msg["channel_id"]), start, end)
    keys = [event_reads.event_key(ev["entity_id"], ev["start"]) for ev in events]
    marked = event_reads.get(hass).mark(connection.user.id, keys)
    connection.send_result(msg["id"], {"marked": marked})


def _may_stop(
    manager: sessions.SessionManager, connection: websocket_api.ActiveConnection, session_id: str
) -> bool:
    """Only the user who started a session, or an admin, may end it."""
    session = manager.sessions.get(session_id)
    return session is None or connection.user.is_admin or session.owner == connection.user.id


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/playback/start",
        **_CHANNEL,
        vol.Required("time"): str,
        vol.Optional("quality", default=sessions.QUALITY_ORIGINAL): vol.In(sessions.QUALITIES),
        vol.Optional("replace"): str,
    }
)
@websocket_api.async_response
async def ws_playback_start(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    bridge = _bridge(hass, msg["entry_id"])
    channel_id = msg["channel_id"]
    source = pick_source(bridge, channel_id, msg["source"]) if bridge else None
    if bridge is None or source is None:
        connection.send_error(msg["id"], "not_found", "Unknown camera or recording source")
        return
    manager = sessions.manager(hass)
    if (replace := msg.get("replace")) and not _may_stop(manager, connection, replace):
        connection.send_error(msg["id"], "unauthorized", "Not your session")
        return
    key = (bridge.entry.entry_id, channel_id, source.key)
    # Claimed before the search: over a slow link an older search may finish later.
    ticket = manager.claim(key)
    try:
        moment = _time(msg["time"])
        # Usually answered by the search of the timeline the time was picked on.
        found = await recordings.recent_search(
            source.link, source.track, moment - LOOK_BACK, moment + LOOK_AHEAD
        )
    except vol.Invalid:
        connection.send_error(msg["id"], "invalid_format", "Invalid time")
        return
    except BridgeFault as err:
        connection.send_error(msg["id"], "playback_failed", type(err).__name__)
        return
    span = sessions.locate(found, moment)
    if span is None:
        connection.send_error(msg["id"], "no_recording", "No recording from this time on")
        return
    main = bridge.profile.channels[channel_id].main_stream
    # The video keeps the time stamps of its recorded file, as the media browser's does.
    file = sessions.covering(found, span[0])
    try:
        session = await manager.start(
            source,
            key,
            span[0],
            span[1],
            msg["quality"],
            main.codec if main else None,
            msg.get("replace"),
            found,
            ticket,
            connection.user.id,
            origin=file.start if file is not None else None,
        )
    except sessions.SessionError as err:
        connection.send_error(msg["id"], err.reason, err.reason)
        return
    except FileNotFoundError:
        connection.send_error(msg["id"], "no_ffmpeg", "ffmpeg is not available")
        return
    connection.send_result(
        msg["id"],
        {
            "session_id": session.session_id,
            "url": session.url,
            "start": session.start.isoformat(),
            "end": session.end.isoformat(),
            "quality": session.quality,
        },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/playback/stop", vol.Required("session_id"): str}
)
@websocket_api.async_response
async def ws_playback_stop(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    manager = sessions.manager(hass)
    if not _may_stop(manager, connection, msg["session_id"]):
        connection.send_error(msg["id"], "unauthorized", "Not your session")
        return
    await manager.stop(msg["session_id"])
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/playback/ended",
        vol.Required("session_id"): str,
        vol.Optional("at"): vol.Any(None, vol.All(str, vol.Length(max=40))),
        vol.Required("time"): vol.Coerce(float),
        vol.Optional("base"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("buffered", default=""): vol.All(str, vol.Length(max=200)),
        vol.Optional("stuck", default=False): bool,
        vol.Required("then"): vol.In(("resume", "next", "none")),
    }
)
@callback
def ws_playback_ended(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """The panel's video of a session ended: in the debug log next to how the file was read,
    so a clip that stops early needs no browser console (#91)."""
    manager = sessions.manager(hass)
    session = manager.sessions.get(msg["session_id"])
    if session is None or not _may_stop(manager, connection, msg["session_id"]):
        connection.send_error(msg["id"], "not_found", "Unknown session")
        return
    _LOGGER.debug(
        "Panel video of %s to %s ended at %s (video at %.1f s, starts at %s, buffered %s%s);"
        " then: %s",
        session.start.isoformat(),
        session.end.isoformat(),
        msg.get("at"),
        msg["time"],
        msg.get("base"),
        msg["buffered"] or "nothing",
        ", no further than the last restart" if msg["stuck"] else "",
        msg["then"],
    )
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live/sound",
        vol.Required("entry_id"): str,
        vol.Required("channel_id"): str,
        vol.Required("rank"): vol.In((1, 2)),
    }
)
@websocket_api.async_response
async def ws_live_sound(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Live picture with sound from the device's own stream, for streams that lack it there."""
    bridge = _bridge(hass, msg["entry_id"])
    channel_id = msg["channel_id"]
    if bridge is None or channel_id not in bridge.profile.channels or not channel_id.isdigit():
        connection.send_error(msg["id"], "not_found", "Unknown camera")
        return
    # Same source as the camera's own live stream (camera.py): a direct link is the camera
    # itself with its remote channel and login, otherwise the recorder with the channel id.
    route = bridge.routes.get(channel_id)
    direct = route is not None and route.healthy and not route.stream_from_recorder
    cloud = bridge.profile.cloud
    if cloud and cloud.stream_encrypted and not direct:
        connection.send_error(msg["id"], "unsupported", "The stream is encrypted")
        return
    if direct:
        sub = bridge.entry.subentries.get(route.subentry_id)
        if sub is None or sub.subentry_type != SUBENTRY_CHANNEL_LINK:
            connection.send_error(msg["id"], "not_found", "Unknown camera")
            return
        host, port, stream_no = route.link.endpoint.host, route.rtsp_port, route.remote_channel
        creds = sub.data
    else:
        host = bridge.link.endpoint.host
        port = (
            bridge.entry.options.get(OPT_RTSP_PORT) or bridge.profile.rtsp_port or RTSP_PORT_DEFAULT
        )
        stream_no = channel_id
        creds = bridge.entry.data
    stream_id = f"{int(stream_no) * 100 + msg['rank']}"
    url = sessions.live_rtsp_url(
        host, int(port), stream_id, creds[CONF_USERNAME], creds[CONF_PASSWORD]
    )
    stream = next(
        (s for s in bridge.profile.channels[channel_id].streams if s.rank == msg["rank"]), None
    )
    key = (bridge.entry.entry_id, channel_id, f"live{msg['rank']}")
    try:
        session = await sessions.manager(hass).start_live_sound(
            url, key, stream.codec if stream else None, connection.user.id
        )
    except sessions.SessionError as err:
        connection.send_error(msg["id"], err.reason, err.reason)
        return
    except FileNotFoundError:
        connection.send_error(msg["id"], "no_ffmpeg", "ffmpeg is not available")
        return
    connection.send_result(msg["id"], {"session_id": session.session_id, "url": session.url})
