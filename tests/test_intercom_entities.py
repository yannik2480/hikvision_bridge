"""Tests for intercom entities: unlock button, call status sensor, ringing sensor, and doorbell event."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
import logging
import re
import time

from aiohikvision.isapi.wire.feed import frame_from_json, frame_from_xml
from aiohikvision.isapi.wire.xmlview import parse
from aiohikvision.parsers.vocabulary import Kind, canonical
from aiohikvision.services.intercom.access_log import DoorMode
from aiohttp import web
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
)
import voluptuous as vol

from custom_components.hikvision_bridge.const import (
    BUS_EVENT,
    OPT_ACCESS_LOG_SECONDS,
    OPT_DOOR_CONTACT_INVERTED,
)
from custom_components.hikvision_bridge.runtime import bridge as bridge_mod, door_contacts
from custom_components.hikvision_bridge.runtime.bridge import MAIN_FEED, DeviceBridge
from custom_components.hikvision_bridge.runtime.router import DEVICE_SCOPE
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice, event_xml, xml_part

DEVICE_INFO_INTERCOM = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<DeviceInfo version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
    "<deviceName>Door Station</deviceName>"
    "<deviceID>TESTDOORBELL</deviceID>"
    "<model>DS-KV6113-PE1</model>"
    "<serialNumber>TESTDOORBELL101</serialNumber>"
    "<macAddress>02:00:00:00:09:01</macAddress>"
    "<firmwareVersion>V3.7.0</firmwareVersion>"
    "<firmwareReleasedDate>build 240801</firmwareReleasedDate>"
    "<deviceType>VIS</deviceType>"
    "</DeviceInfo>"
)

INTERCOM_CAPS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<VideoIntercomCap version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
    "<isSupportCallStatus>true</isSupportCallStatus>"
    "<isSupportRemoteOpenDoor>true</isSupportRemoteOpenDoor>"
    "</VideoIntercomCap>"
)

DOOR_CAPS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<RemoteControlDoor version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
    '<doorNo min="1" max="1"/>'
    '<cmd opt="open,close"/>'
    "</RemoteControlDoor>"
)

DOOR_CAPS_MULTI = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<RemoteControlDoor version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
    '<doorNo min="1" max="2"/>'
    '<cmd opt="open,close"/>'
    "</RemoteControlDoor>"
)


def _entity(hass: HomeAssistant, entry, domain: str, suffix: str) -> er.RegistryEntry:
    for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if item.domain == domain and item.unique_id.endswith(suffix):
            return item
    raise AssertionError(f"no {domain} entity ending in {suffix}")


async def test_intercom_entities_setup_and_unlock(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Check button
    unlock_btn = _entity(hass, entry, "button", "_open_door_1")
    assert unlock_btn is not None
    assert unlock_btn.translation_key == "open_door"

    # Check call status sensor
    call_status = _entity(hass, entry, "sensor", "_call_status")
    assert hass.states.get(call_status.entity_id).state == "idle"

    # Check ringing binary sensor
    ringing = _entity(hass, entry, "binary_sensor", "_doorbell_ringing")
    assert hass.states.get(ringing.entity_id).state == STATE_OFF

    # Check doorbell event
    bell_event = _entity(hass, entry, "event", "_doorbell")
    assert bell_event is not None

    # Door stations get the event stream too (tamper, motion); the doorbell does not depend on it
    bridge: DeviceBridge = entry.runtime_data
    assert MAIN_FEED in bridge.feeds
    assert _entity(hass, entry, "binary_sensor", "_event_link") is not None
    bridge.router._feeds_up[MAIN_FEED] = False
    # monotonic() counts from boot: 0.0 is still inside the grace period on a fresh runner
    bridge.router._feeds_down_since[MAIN_FEED] = time.monotonic() - 3600
    assert not bridge.router.feeds_healthy()
    bridge.refresher.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(bell_event.entity_id).state != STATE_UNAVAILABLE
    bridge.router._feeds_up[MAIN_FEED] = True
    bridge.router._feeds_down_since.pop(MAIN_FEED)

    # Test unlocking the door via button press
    device.writes.clear()
    await hass.services.async_call(
        "button", "press", {"entity_id": unlock_btn.entity_id}, blocking=True
    )
    assert len(device.writes) == 1
    method, path, body = device.writes[0]
    assert method == "PUT"
    assert path == "/ISAPI/AccessControl/RemoteControl/door/1"
    assert "<cmd>open</cmd>" in body

    # Test fast intercom polling with ring status
    device.documents["/ISAPI/VideoIntercom/callStatus?format=json"] = json.dumps(
        {"CallStatus": {"status": "ring"}}
    )
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()

    assert hass.states.get(call_status.entity_id).state == "ringing"
    assert hass.states.get(ringing.entity_id).state == STATE_ON
    assert hass.states.get(ringing.entity_id).attributes.get("device_class") is None
    assert hass.states.get(bell_event.entity_id).attributes.get("event_type") == "ring"

    # Test deduplication: calling fire_doorbell while already active does not duplicate Hit
    initial_event_time = hass.states.get(bell_event.entity_id).state
    bridge.router.fire_doorbell()
    await hass.async_block_till_done()
    assert hass.states.get(bell_event.entity_id).state == initial_event_time

    # Test fast poll back to idle
    device.documents["/ISAPI/VideoIntercom/callStatus?format=json"] = json.dumps(
        {"CallStatus": {"status": "idle"}}
    )
    bridge.router._deactivate((DEVICE_SCOPE, "doorbell"))
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()

    assert hass.states.get(call_status.entity_id).state == "idle"
    assert hass.states.get(ringing.entity_id).state == STATE_OFF

    # Test call answered: when status switches to onCall, ringing sensor turns off
    device.documents["/ISAPI/VideoIntercom/callStatus?format=json"] = json.dumps(
        {"CallStatus": {"status": "ring"}}
    )
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()
    assert hass.states.get(call_status.entity_id).state == "ringing"
    assert hass.states.get(ringing.entity_id).state == STATE_ON

    # Once answered (onCall) and router hold ends, ringing turns off while call_status remains on_call
    bridge.router._deactivate((DEVICE_SCOPE, "doorbell"))
    device.documents["/ISAPI/VideoIntercom/callStatus?format=json"] = json.dumps(
        {"CallStatus": {"status": "onCall"}}
    )
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()

    assert hass.states.get(call_status.entity_id).state == "on_call"
    assert hass.states.get(ringing.entity_id).state == STATE_OFF

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_sets_up_without_its_screen_and_buttons(
    hass: HomeAssistant, serve
) -> None:
    """A door station that fails reads the integration has no use for still sets up (#127)."""
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    refused = "<ResponseStatus><statusCode>2</statusCode><subStatusCode>deviceBusy</subStatusCode></ResponseStatus>"
    unused = (
        "/ISAPI/VideoIntercom/SubModules?format=json",
        "/ISAPI/System/IO/outputs/capabilities",
        "/ISAPI/System/IO/inputs/capabilities",
    )
    # Read for their settings, which a failure only leaves out.
    optional = (
        "/ISAPI/AccessControl/Door/param/1",
        "/ISAPI/VideoIntercom/operationTime/capabilities",
        "/ISAPI/System/Audio/AudioIn/channels/1/capabilities",
    )
    for path in (*unused, *optional):
        device.overrides[path] = (503, refused)
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert _entity(hass, entry, "button", "_open_door_1") is not None
    assert _entity(hass, entry, "camera", "_stream_1") is not None
    asked = {path for _, path in device.requests}
    assert not asked & set(unused)

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def test_doorbell_vocabulary_aliases() -> None:
    assert canonical("doorbell") is Kind.DOORBELL
    assert canonical("ring") is Kind.DOORBELL
    assert canonical("ringCall") is Kind.DOORBELL
    assert canonical("bell") is Kind.DOORBELL
    # Broad aliases must not map to DOORBELL
    assert canonical("callstatus") is Kind.OTHER
    assert canonical("intercom") is Kind.OTHER
    assert canonical("videointercom") is Kind.OTHER


def test_access_controller_event_feed() -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<AccessControllerEvent version="2.0">'
        "<majorEventType>5</majorEventType>"
        "<subEventType>37</subEventType>"
        "</AccessControllerEvent>"
    )
    frame = frame_from_xml(parse(xml))
    assert frame is not None
    assert frame.raw_type == "doorbell"
    assert canonical(frame.raw_type) is Kind.DOORBELL

    data = {"AccessControllerEvent": {"majorEventType": 5, "subEventType": 37}}
    frame_json = frame_from_json(data)
    assert frame_json is not None
    assert frame_json.raw_type == "doorbell"
    assert canonical(frame_json.raw_type) is Kind.DOORBELL

    # Non-doorbell access control events (majorEventType without doorbell subEventType) are dropped
    other_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<AccessControllerEvent version="2.0">'
        "<majorEventType>5</majorEventType>"
        "<subEventType>1</subEventType>"
        "<eventDescription>Card Swiped</eventDescription>"
        "</AccessControllerEvent>"
    )
    assert frame_from_xml(parse(other_xml)) is None

    other_json = {
        "AccessControllerEvent": {
            "majorEventType": 5,
            "subEventType": 1,
            "eventDescription": "Card Swiped",
        }
    }
    assert frame_from_json(other_json) is None


async def test_door_station_stream_delivers_tamper_and_motion(
    hass: HomeAssistant, serve, caplog
) -> None:
    # The door station of the report: its tamper alarm and motion come over the event stream.
    def now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    caplog.set_level(logging.DEBUG, logger="aiohikvision.isapi.wire.feed")
    device = FakeDevice(
        "camera_g2",
        stream_parts=[
            lambda: xml_part(event_xml("tamperdetection", channel=None, when=now())),
            lambda: xml_part(event_xml("VMD", channel="1", when=now())),
        ],
        stream_hold=3,
    )
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    bus = async_capture_events(hass, BUS_EVENT)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(150):
        if {"tamper", "motion"} <= {event.data["kind"] for event in bus}:
            break
        await asyncio.sleep(0.02)
    await hass.async_block_till_done()

    kinds = {event.data["kind"] for event in bus}
    assert {"tamper", "motion"} <= kinds
    assert _entity(hass, entry, "binary_sensor", "_event_link")
    link = hass.states.get(_entity(hass, entry, "binary_sensor", "_event_link").entity_id)
    assert link.state == STATE_ON
    assert "delivered tamperdetection" in caplog.text
    assert "delivered VMD" in caplog.text

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _access_log(device: FakeDevice, log: list[dict], *, reverse: bool = True) -> list[dict]:
    """An access event log answering searches like a DS-KD8003; returns the requests seen."""
    seen: list[dict] = []

    def respond(method: str, body: str) -> web.Response:
        cond = json.loads(body)["AcsEventCond"]
        seen.append(cond)
        ordered = list(reversed(log)) if reverse and cond.get("timeReverseOrder") else list(log)
        start = cond["searchResultPosition"]
        page = ordered[start : start + cond["maxResults"]]
        return web.json_response(
            {
                "AcsEvent": {
                    "searchID": cond["searchID"],
                    "responseStatusStrg": "MORE" if start + len(page) < len(log) else "OK",
                    "numOfMatches": len(page),
                    "totalMatches": len(log),
                    "InfoList": page,
                }
            }
        )

    device.responders["/ISAPI/AccessControl/AcsEvent"] = respond
    return seen


def _log_entry(serial: int, major: int, minor: int) -> dict:
    return {
        "major": major,
        "minor": minor,
        "time": f"2026-11-14T08:00:{serial % 60:02d}+01:00",
        "serialNo": serial,
        "doorNo": 1,
    }


@pytest.mark.parametrize("reverse", [True, False])
async def test_door_station_access_log_delivers_new_entries(
    hass: HomeAssistant, serve, reverse: bool
) -> None:
    # The DS-KD8003 of #44 keeps tamper alarms in its access event log, read like its web UI.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    log = [_log_entry(n, 5, 75) for n in range(1, 41)]  # older than a page
    seen = _access_log(device, log, reverse=reverse)
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    bus = async_capture_events(hass, BUS_EVENT)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bridge: DeviceBridge = entry.runtime_data
    assert seen, "the log was not read"
    assert bridge.access_log is not None
    assert bridge.access_log.supported
    assert not [e for e in bus if e.data["raw_type"].startswith("acs_")]  # backlog skipped

    log.extend(
        [
            _log_entry(41, 1, 0x404),
            _log_entry(42, 5, 37),
            _log_entry(43, 3, 0x70),  # remote login: the integration's own (#109)
            _log_entry(44, 3, 0x400),  # remote open of a door
        ]
    )
    await bridge.async_poll_access_log()
    await hass.async_block_till_done()
    delivered = [(e.data["kind"], e.data["raw_type"], e.data["state"]) for e in bus]
    assert delivered == [("tamper", "tamper", "active"), ("other", "remote_open_door", "active")]
    assert [(e.data["door"], e.data["major"], e.data["minor"], e.data["access"]) for e in bus] == [
        (1, 1, 0x404, "tamper"),
        (1, 3, 0x400, "remote"),
    ]
    assert bridge.router.is_active(DEVICE_SCOPE, Kind.TAMPER.value)

    bus.clear()
    await bridge.async_poll_access_log()
    await hass.async_block_till_done()
    assert bus == []

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_access_entries_change_the_access_event_entity(
    hass: HomeAssistant, serve
) -> None:
    # Activity of the door station: tamper and access entries of the log must show up in an
    # entity, not only on the bus; the doorbell keeps its own entity.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    log = [_log_entry(n, 5, 75) for n in range(1, 4)]
    _access_log(device, log)
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bridge: DeviceBridge = entry.runtime_data

    log.extend([_log_entry(4, 5, 0x17), _log_entry(5, 5, 37), _log_entry(6, 3, 0x78)])
    await bridge.async_poll_access_log()
    await hass.async_block_till_done()

    access = _entity(hass, entry, "event", "_access_events")
    state = hass.states.get(access.entity_id)
    assert state.state != STATE_UNAVAILABLE
    assert state.attributes["event_type"] == "access"
    # The exit button; the bell is not one, nor the status read of the integration (#109).
    assert state.attributes["raw_type"] == "exit_button"
    assert state.attributes["kind"] == "other"
    assert state.attributes["door"] == 1
    assert (state.attributes["major"], state.attributes["minor"]) == (5, 0x17)
    assert state.attributes["access"] == "exit_button"

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_logged_motion_is_motion_not_access(hass: HomeAssistant, serve) -> None:
    # #109: a DS-KD8003-IME1(B) logs the motion of its camera as major 1, minor 3 every few
    # minutes. That is the camera's motion, and must not fire the access event entity.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    log = [_log_entry(n, 5, 75) for n in range(1, 4)]
    _access_log(device, log)
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    bus = async_capture_events(hass, BUS_EVENT)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bridge: DeviceBridge = entry.runtime_data
    assert "1" in bridge.profile.channels

    log.append(_log_entry(4, 1, 3))
    await bridge.async_poll_access_log()
    await hass.async_block_till_done()

    delivered = [(e.data["kind"], e.data["channel"], e.data["raw_type"]) for e in bus]
    assert delivered == [("motion", "1", "VMD")]
    assert bridge.router.is_active("1", Kind.MOTION.value)
    access = _entity(hass, entry, "event", "_access_events")
    assert hass.states.get(access.entity_id).state == STATE_UNKNOWN  # never fired

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_without_motion_trigger_has_a_motion_sensor(
    hass: HomeAssistant, serve
) -> None:
    # #109: the DS-KD8003-IME1(B) lists no motion trigger, but logs its camera's motion.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    device.overrides["/ISAPI/Event/triggers"] = (404, "")
    _access_log(device, [_log_entry(1, 5, 75)])
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bridge: DeviceBridge = entry.runtime_data
    assert Kind.MOTION in bridge.profile.channels["1"].kinds
    motion = _entity(hass, entry, "binary_sensor", "_motion")
    assert hass.states.get(motion.entity_id).state == STATE_OFF

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_stream_access_event_reaches_the_access_event_entity(
    hass: HomeAssistant, serve, caplog
) -> None:
    # AccessControllerEvent over the event stream of a door station (channel 1, no port).
    def now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    caplog.set_level(logging.DEBUG, logger="aiohikvision.isapi.wire.feed")
    device = FakeDevice(
        "camera_g2",
        stream_parts=[
            lambda: xml_part(event_xml("AccessControllerEvent", channel="1", when=now())),
        ],
        stream_hold=3,
    )
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    bus = async_capture_events(hass, BUS_EVENT)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(150):
        if bus:
            break
        await asyncio.sleep(0.02)
    await hass.async_block_till_done()

    assert "delivered AccessControllerEvent" in caplog.text
    assert [(e.data["channel"], e.data["kind"]) for e in bus] == [(None, "other")]
    access = _entity(hass, entry, "event", "_access_events")
    state = hass.states.get(access.entity_id)
    assert state.attributes["raw_type"] == "AccessControllerEvent"

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_access_log_stops_on_devices_without_one(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
        }
    )
    device.responders["/ISAPI/AccessControl/AcsEvent"] = lambda method, body: web.Response(
        status=404, text="<ResponseStatus><statusCode>4</statusCode></ResponseStatus>"
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bridge: DeviceBridge = entry.runtime_data
    assert bridge.access_log is not None
    assert bridge.access_log.supported is False
    assert bridge._access_log_unsub is None
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(("options", "seconds"), [({}, 5), ({OPT_ACCESS_LOG_SECONDS: 7}, 7)])
async def test_access_log_interval_follows_the_option(
    hass: HomeAssistant, serve, monkeypatch, options: dict, seconds: int
) -> None:
    scheduled: list[timedelta] = []
    real = bridge_mod.async_track_time_interval

    def spy(hass_, action, interval, **kwargs):
        scheduled.append(interval)
        return real(hass_, action, interval, **kwargs)

    monkeypatch.setattr(bridge_mod, "async_track_time_interval", spy)
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
        }
    )
    server = await serve(device)
    entry = device_entry(server, device, options=options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert timedelta(seconds=seconds) in scheduled
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_intercom_multi_door(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS_MULTI,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    door1 = _entity(hass, entry, "button", "_open_door_1")
    door2 = _entity(hass, entry, "button", "_open_door_2")
    assert door1 is not None
    assert door2 is not None
    assert door1.translation_key == "open_door_numbered"
    assert door2.translation_key == "open_door_numbered"

    device.writes.clear()
    await hass.services.async_call("button", "press", {"entity_id": door2.entity_id}, blocking=True)
    assert len(device.writes) == 1
    method, path, body = device.writes[0]
    assert (method, path) == ("PUT", "/ISAPI/AccessControl/RemoteControl/door/2")
    assert "<cmd>open</cmd>" in body

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _work_status(*magnetic: int) -> str:
    """AcsWorkStatus the way a door station answers it (DS-KV8113, #105)."""
    doors = len(magnetic)
    return json.dumps(
        {
            "AcsWorkStatus": {
                "doorLockStatus": [0] * doors,
                "doorStatus": [4] * doors,
                "magneticStatus": list(magnetic),
            }
        }
    )


def test_door_contact_values() -> None:
    assert door_contacts.parse(_work_status(1, 0)) == (1, 0)
    assert door_contacts.parse('{"AcsWorkStatus": {"doorStatus": [4]}}') is None
    assert door_contacts.parse("not json") is None
    assert door_contacts.parse(None) is None
    assert door_contacts.parse('{"AcsWorkStatus": {"magneticStatus": [1, "x", true]}}') == (
        1,
        None,
        None,
    )
    # 0 closed, 1 open as Hikvision names them; the option turns that round.
    assert door_contacts.is_open((0, 1), 1, inverted=False) is False
    assert door_contacts.is_open((0, 1), 2, inverted=False) is True
    assert door_contacts.is_open((0, 1), 2, inverted=True) is False
    # Wiring faults (short or broken circuit) and doors the answer has no value for: unknown.
    assert door_contacts.is_open((2,), 1, inverted=False) is None
    assert door_contacts.is_open((0,), 2, inverted=False) is None
    assert door_contacts.is_open(None, 1, inverted=False) is None


async def _door_station(hass: HomeAssistant, serve, door_caps: str, work_status: str | None):
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": door_caps,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    if work_status is not None:
        device.documents[door_contacts.PATH] = work_status
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return device, entry


async def test_door_contact_sensor(hass: HomeAssistant, serve) -> None:
    """The door contact follows magneticStatus on every intercom poll (#105)."""
    device, entry = await _door_station(hass, serve, DOOR_CAPS, _work_status(0, 0))
    bridge: DeviceBridge = entry.runtime_data
    # The device answers for two doors, the door station has one: one sensor.
    assert bridge.profile.door_contacts == (1,)
    contact = _entity(hass, entry, "binary_sensor", "_door_contact_1")
    assert contact.translation_key == "door_contact"
    state = hass.states.get(contact.entity_id)
    assert state.state == STATE_OFF
    assert state.attributes["device_class"] == "door"

    device.documents[door_contacts.PATH] = _work_status(1, 0)
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()
    assert hass.states.get(contact.entity_id).state == STATE_ON

    # A wiring fault says nothing about the door.
    device.documents[door_contacts.PATH] = _work_status(3, 0)
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()
    assert hass.states.get(contact.entity_id).state == STATE_UNKNOWN

    # Wired the other way round: the option turns the reading round (the entry reloads).
    device.documents[door_contacts.PATH] = _work_status(0, 0)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert OPT_DOOR_CONTACT_INVERTED in form["data_schema"].schema
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {**_option_defaults(form), OPT_DOOR_CONTACT_INVERTED: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[OPT_DOOR_CONTACT_INVERTED] is True
    assert hass.states.get(contact.entity_id).state == STATE_ON

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _option_defaults(form) -> dict:
    """The values the options form fills in by itself."""
    values = {}
    for key in form["data_schema"].schema:
        default = getattr(key, "default", vol.UNDEFINED)
        if default is not vol.UNDEFINED:
            values[str(key)] = default()
    return values


async def test_door_contacts_numbered(hass: HomeAssistant, serve) -> None:
    _device, entry = await _door_station(hass, serve, DOOR_CAPS_MULTI, _work_status(0, 1))
    one = _entity(hass, entry, "binary_sensor", "_door_contact_1")
    two = _entity(hass, entry, "binary_sensor", "_door_contact_2")
    assert one.translation_key == two.translation_key == "door_contact_numbered"
    assert hass.states.get(one.entity_id).state == STATE_OFF
    assert hass.states.get(two.entity_id).state == STATE_ON
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_no_door_contact_without_work_status(hass: HomeAssistant, serve) -> None:
    """A door station without AcsWorkStatus gets no sensor and no option for it."""
    _device, entry = await _door_station(hass, serve, DOOR_CAPS, None)
    assert entry.runtime_data.profile.door_contacts == ()
    assert not any(
        item.unique_id.endswith("_door_contact_1")
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert OPT_DOOR_CONTACT_INVERTED not in form["data_schema"].schema
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


HOLD_CAPS = DOOR_CAPS.replace("open,close", "open,close,alwaysOpen,resume")
HOLD_CAPS_MULTI = DOOR_CAPS_MULTI.replace("open,close", "open,close,alwaysOpen,resume")


def _door_status(*doors: int) -> str:
    """AcsWorkStatus with a mode per door (2 held open, 3 held closed, 4 normal) and no contact."""
    return json.dumps({"AcsWorkStatus": {"doorStatus": list(doors)}})


def _hold_switches(hass: HomeAssistant, entry) -> list[er.RegistryEntry]:
    return sorted(
        (
            item
            for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            if "_hold_door_" in item.unique_id
        ),
        key=lambda item: item.unique_id,
    )


async def _enable(hass: HomeAssistant, entry, item: er.RegistryEntry) -> None:
    er.async_get(hass).async_update_entity(item.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


def test_door_modes() -> None:
    assert door_contacts.parse_modes(_door_status(4, 2, 3, 1)) == {
        1: DoorMode.NORMAL,
        2: DoorMode.ALWAYS_OPEN,
        3: DoorMode.ALWAYS_CLOSED,
        4: None,
    }
    for text in (None, "not json", "[]", '{"AcsWorkStatus": {"magneticStatus": [0]}}'):
        assert door_contacts.parse_modes(text) == {}


async def test_hold_door_open(hass: HomeAssistant, serve) -> None:
    device, entry = await _door_station(hass, serve, HOLD_CAPS, _door_status(4, 4))
    (hold,) = _hold_switches(hass, entry)
    assert hold.translation_key == "hold_door"
    # It leaves a door unlocked: off until the user wants it, and its status is not polled.
    assert hold.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hold.entity_category is EntityCategory.CONFIG
    device.requests.clear()
    await entry.runtime_data.async_poll_intercom()
    assert door_contacts.PATH not in {path for _, path in device.requests}

    await _enable(hass, entry, hold)
    bridge: DeviceBridge = entry.runtime_data
    await bridge.async_poll_intercom()
    await hass.async_block_till_done()
    assert hass.states.get(hold.entity_id).state == STATE_OFF

    async def call(service: str) -> str:
        device.writes.clear()
        await hass.services.async_call(
            "switch", service, {"entity_id": hold.entity_id}, blocking=True
        )
        ((method, path, body),) = device.writes
        assert (method, path) == ("PUT", "/ISAPI/AccessControl/RemoteControl/door/1")
        return re.search(r"<cmd>(\w+)</cmd>", body)[1]

    # A door station that takes the command but keeps the door locked is not shown as held.
    assert await call("turn_on") == "alwaysOpen"
    assert hass.states.get(hold.entity_id).state == STATE_OFF

    device.documents[door_contacts.PATH] = _door_status(2, 4)
    assert await call("turn_on") == "alwaysOpen"
    assert hass.states.get(hold.entity_id).state == STATE_ON

    device.documents[door_contacts.PATH] = _door_status(4, 4)
    assert await call("turn_off") == "resume"
    assert hass.states.get(hold.entity_id).state == STATE_OFF

    # Held open at the door station itself, then asleep: followed by the poll.
    for status, state in ((2, STATE_ON), (1, STATE_UNKNOWN)):
        device.documents[door_contacts.PATH] = _door_status(status, 4)
        await bridge.async_poll_intercom()
        await hass.async_block_till_done()
        assert hass.states.get(hold.entity_id).state == state

    # Refused: an error, and no change.
    device.responders["/ISAPI/AccessControl/RemoteControl/door/1"] = lambda _method, _body: (
        web.Response(status=403)
    )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": hold.entity_id}, blocking=True
        )

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert bridge.followed_doors == set()


async def test_hold_door_open_without_an_answer(hass: HomeAssistant, serve) -> None:
    """The door took the command, but its status cannot be read: no error, and nothing made up."""
    device, entry = await _door_station(hass, serve, HOLD_CAPS, _door_status(4, 4))
    (hold,) = _hold_switches(hass, entry)
    await _enable(hass, entry, hold)
    await entry.runtime_data.async_poll_intercom()
    await hass.async_block_till_done()
    device.overrides[door_contacts.PATH] = (503, "")
    device.writes.clear()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": hold.entity_id}, blocking=True
    )
    assert len(device.writes) == 1
    assert hass.states.get(hold.entity_id).state == STATE_OFF
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_hold_door_open_numbered(hass: HomeAssistant, serve) -> None:
    device, entry = await _door_station(hass, serve, HOLD_CAPS_MULTI, _door_status(4, 2))
    _one, two = _hold_switches(hass, entry)
    assert two.translation_key == "hold_door_numbered"
    await _enable(hass, entry, two)
    await entry.runtime_data.async_poll_intercom()
    await hass.async_block_till_done()
    assert hass.states.get(two.entity_id).state == STATE_ON
    device.writes.clear()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": two.entity_id}, blocking=True
    )
    assert device.writes[0][1] == "/ISAPI/AccessControl/RemoteControl/door/2"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("door_caps", "work_status"),
    [
        (DOOR_CAPS, _door_status(4)),
        # Could be held open, but not brought back.
        (DOOR_CAPS.replace("open,close", "open,alwaysOpen"), _door_status(4)),
        # No status that shows whether the door is held.
        (HOLD_CAPS, None),
    ],
)
async def test_no_hold_door_switch(hass: HomeAssistant, serve, door_caps, work_status) -> None:
    _device, entry = await _door_station(hass, serve, door_caps, work_status)
    assert _hold_switches(hass, entry) == []
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _port_ids(hass: HomeAssistant, entry) -> set[str]:
    """The alarm input and output features the entry has entities for (``input_1``)."""
    found = set()
    for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if match := re.search(r"_((?:input|output)_\d+)$", item.unique_id):
            found.add(match[1])
    return found


async def test_door_station_ports_without_state_are_left_out(hass: HomeAssistant, serve) -> None:
    # #109: a DS-KD8003 lists its inputs (door contacts, exit buttons) and outputs (locks),
    # but answers every IO status read with notSupport: no alarm input or output entities.
    _device, entry = await _door_station(hass, serve, DOOR_CAPS, None)
    profile = entry.runtime_data.profile
    assert profile.inputs == {}
    assert profile.outputs == {}
    assert {port.port_id for port in profile.silent_ports} == {"1"}
    assert _port_ids(hass, entry) == set()
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_ports_with_state_stay(hass: HomeAssistant, serve) -> None:
    # A door station that answers for its ports keeps them as alarm inputs and outputs.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
            "/ISAPI/System/IO/inputs/1/status": "<IOPortStatus><ioState>inactive</ioState></IOPortStatus>",
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    profile = entry.runtime_data.profile
    assert set(profile.inputs) == {"1"}
    assert profile.silent_ports == []
    assert "input_1" in _port_ids(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_door_station_silent_port_entities_of_earlier_versions_go(
    hass: HomeAssistant, serve
) -> None:
    # Entities earlier versions made for those ports are removed from the registry.
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
            "/ISAPI/System/IO/inputs/1/status": "<IOPortStatus><ioState>inactive</ioState></IOPortStatus>",
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert "input_1" in _port_ids(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    del device.documents["/ISAPI/System/IO/inputs/1/status"]
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.profile.silent_ports
    assert _port_ids(hass, entry) == set()
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_polls_stop_with_home_assistant(
    hass: HomeAssistant, serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Home Assistant closes its HTTP session while stopping, without unloading the entry: a poll
    # started after that failed with "Session is closed" (#120).
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS,
            "/ISAPI/VideoIntercom/callStatus?format=json": json.dumps(
                {"CallStatus": {"status": "idle"}}
            ),
        }
    )
    started: list[str] = []
    for name in ("async_poll_intercom", "async_poll_access_log", "async_run_audit"):

        async def poll(_bridge: DeviceBridge, name: str = name) -> None:
            started.append(name)

        monkeypatch.setattr(DeviceBridge, name, poll)
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    later = dt_util.utcnow() + bridge_mod.AUDIT_INTERVAL + timedelta(minutes=1)
    started.clear()
    async_fire_time_changed(hass, later)
    await hass.async_block_till_done()
    assert set(started) == {"async_poll_intercom", "async_poll_access_log", "async_run_audit"}

    started.clear()
    await hass.async_stop(force=True)
    async_fire_time_changed(hass, later + bridge_mod.AUDIT_INTERVAL)
    await asyncio.sleep(0)
    assert started == []
