"""Access entries of door stations: own operations, names, device zone and doubles (#105, #109)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta, timezone
import json
import logging

from aiohikvision.isapi.wire.feed import FeedFrame, MultipartSplitter
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.hikvision_bridge.const import BUS_EVENT
from custom_components.hikvision_bridge.runtime import access, raw_events
from custom_components.hikvision_bridge.runtime.bridge import DeviceBridge
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice, xml_part
from tests.test_intercom_entities import (
    DEVICE_INFO_INTERCOM,
    DOOR_CAPS,
    INTERCOM_CAPS,
    _access_log,
)

ZONE = timedelta(hours=2)


def _frame(major: int, minor: int, **fields) -> FeedFrame:
    return FeedFrame(
        raw_type=fields.pop("raw_type", f"acs_{major}_{minor}"),
        state="active",
        extra={"major": major, "minor": minor, "door": fields.pop("door", 1)},
        **fields,
    )


def test_own_operations_are_told_from_door_commands() -> None:
    assert access.is_own_operation(_frame(3, 0x70))  # remote login
    assert access.is_own_operation(_frame(3, 0x78))  # remote: get status
    assert access.is_own_operation(_frame(3, 0x405))  # logged after the device came back (#109)
    assert not access.is_own_operation(_frame(3, 0x400))  # remote open of a door
    assert not access.is_own_operation(_frame(5, 0x15))
    assert not access.is_own_operation(FeedFrame(raw_type="VMD", state="active"))


def test_details_of_an_entry() -> None:
    assert access.details(_frame(5, 0x17, raw_type="exit_button")) == {
        "door": 1,
        "major": 5,
        "minor": 0x17,
        "access": "exit_button",
        "card": None,
    }
    assert access.details(_frame(5, 0x15, raw_type="door_unlocked"))["access"] is None
    assert access.details(FeedFrame(raw_type="VMD", state="active")) == {}


def test_stream_event_takes_the_name_of_its_log_entry() -> None:
    frame = access.named(_frame(5, 0x1A, raw_type="AccessControllerEvent"))
    assert (frame.raw_type, frame.state) == ("door_open", "inactive")
    # A code without a name reads the same both ways (#105).
    unnamed = access.named(_frame(5, 0x01, raw_type="AccessControllerEvent"))
    assert (unnamed.raw_type, unnamed.state) == ("acs_5_1", "active")
    logged = access.named(_frame(5, 0x4B))
    assert logged.raw_type == "acs_5_75"
    other = FeedFrame(raw_type="AccessControllerEvent", state="active")
    assert access.named(other) is other  # no codes: nothing to name it by


def test_log_time_in_the_device_zone() -> None:
    received = datetime(2026, 12, 7, 20, 5, 20, tzinfo=UTC)
    wall = datetime(2026, 12, 7, 22, 5, 18, tzinfo=UTC)  # the device's 22:05:18, read as UTC
    frame = access.zoned(_frame(5, 0x15, device_time=wall, received=received), ZONE)
    assert frame.device_time.isoformat() == "2026-12-07T22:05:18+02:00"
    assert frame.device_time == received - timedelta(seconds=2)

    # A time that was UTC already stays, and so does one with a zone of its own.
    utc = datetime(2026, 12, 7, 20, 5, 18, tzinfo=UTC)
    assert (
        access.zoned(_frame(5, 0x15, device_time=utc, received=received), ZONE).device_time == utc
    )
    own = datetime(2026, 12, 7, 21, 5, 18, tzinfo=timezone(timedelta(hours=1)))
    assert (
        access.zoned(_frame(5, 0x15, device_time=own, received=received), ZONE).device_time is own
    )
    assert (
        access.zoned(_frame(5, 0x15, device_time=wall, received=received), None).device_time is wall
    )


def test_same_entry_from_both_sources_once() -> None:
    seen = access.SameEntries()
    stamp = datetime(2026, 12, 7, 22, 5, 18, tzinfo=timezone(ZONE))
    stream = _frame(5, 0x15, device_time=stamp)
    logged = _frame(5, 0x15, device_time=stamp.replace(tzinfo=UTC))  # the wall clock as UTC
    assert seen.first("main", stream)
    assert not seen.first("access_log", logged)
    assert seen.first("main", stream)  # the same source may repeat itself
    assert seen.first("access_log", _frame(5, 0x16, device_time=stamp))
    assert seen.first("access_log", FeedFrame(raw_type="VMD", state="active"))


def test_same_entry_of_two_doors_is_two_entries() -> None:
    # Two gates unlocked in the same second are two entries; one without a door may be
    # either of them, so it is the same entry as one that names a door (#105).
    seen = access.SameEntries()
    stamp = datetime(2026, 12, 7, 22, 5, 18, tzinfo=timezone(ZONE))
    assert seen.first("main", _frame(5, 0x15, device_time=stamp, door=1))
    assert seen.first("access_log", _frame(5, 0x15, device_time=stamp, door=2))
    assert not seen.first("access_log", _frame(5, 0x15, device_time=stamp, door=1))
    assert not seen.first("main", _frame(5, 0x15, device_time=stamp, door=2))
    assert not seen.first("access_log", _frame(5, 0x15, device_time=stamp, door=None))
    later = stamp + timedelta(seconds=1)
    assert seen.first("main", _frame(5, 0x01, device_time=later, door=None))
    assert not seen.first("access_log", _frame(5, 0x01, device_time=later, door=2))


def test_stream_part_keeps_the_access_codes() -> None:
    body = json.dumps(
        {
            "eventType": "AccessControllerEvent",
            "AccessControllerEvent": {"majorEventType": 3, "subEventType": 120, "doorNo": 2},
        }
    ).encode()
    assert raw_events.access_codes(body) == {"major": 3, "minor": 120, "door": 2}
    xml = b"<AccessControllerEvent><majorEventType>5</majorEventType><subEventType>21</subEventType></AccessControllerEvent>"
    assert raw_events.access_codes(xml) == {"major": 5, "minor": 21}
    assert raw_events.access_codes(b"<EventNotificationAlert><eventType>VMD</eventType>") == {}


def test_stream_part_keeps_the_card_of_a_card_access() -> None:
    # The stream names the card of a card access; the masked text keeps it out (#105).
    body = json.dumps(
        {
            "channelID": 1,
            "dateTime": "2026-12-10T11:26:25+01:00",
            "activePostCount": 1,
            "eventType": "AccessControllerEvent",
            "eventState": "active",
            "AccessControllerEvent": {
                "majorEventType": 5,
                "subEventType": 1,
                "serialNo": 816,
                "cardNo": "0012345678",
                "currentEvent": True,
            },
        }
    )
    assert raw_events.card_number(body.encode()) == "0012345678"
    chunk = xml_part(body, content_type="application/json") + b"--boundary\r\n"
    (part,) = list(MultipartSplitter("boundary").push(chunk))
    frame = raw_events.frame_from_part(part)
    assert isinstance(frame, FeedFrame)
    assert frame.extra["card"] == "0012345678"
    assert access.details(access.named(frame)) == {
        "door": None,
        "major": 5,
        "minor": 1,
        "access": "card",
        "card": "0012345678",
    }
    assert access.named(frame).raw_type == "acs_5_1"
    assert "0012345678" not in frame.extra[raw_events.RAW_KEY]
    xml = b"<AccessControllerEvent><majorEventType>5</majorEventType><subEventType>1</subEventType><cardNo>77</cardNo></AccessControllerEvent>"
    assert raw_events.card_number(xml) == "77"
    assert "77" not in raw_events.masked(xml)
    assert raw_events.card_number(b"<EventNotificationAlert><eventType>VMD</eventType>") is None


def _stream_event(when: str, major: int, minor: int) -> bytes:
    body = {
        "ipAddress": "10.0.0.92",
        "portNo": 443,
        "protocol": "HTTPS",
        "channelID": 1,
        "dateTime": when,
        "activePostCount": 1,
        "eventType": "AccessControllerEvent",
        "eventState": "active",
        "eventDescription": "Access Controller Event",
        "AccessControllerEvent": {
            "deviceName": "Door Station",
            "majorEventType": major,
            "subEventType": minor,
            "doorNo": 1,
            "currentEvent": True,
        },
    }
    return xml_part(json.dumps(body), content_type="application/json")


async def test_door_station_access_entries_end_to_end(
    hass: HomeAssistant, serve, caplog: pytest.LogCaptureFixture
) -> None:
    # The stream posts the integration's own status read (#109) and an unlock; the log then
    # brings the unlock again, without a zone, and a lock of its own (#105).
    wall = datetime.now(UTC).replace(microsecond=0) + ZONE
    stamped = f"{wall:%Y-%m-%dT%H:%M:%S}+02:00"
    device = FakeDevice(
        "camera_g2",
        stream_parts=[
            lambda: _stream_event(stamped, 3, 120),
            lambda: _stream_event(stamped, 5, 0x15),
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
            "/ISAPI/System/time": (
                "<Time><timeMode>NTP</timeMode>"
                f"<localTime>{datetime.now(UTC) + ZONE:%Y-%m-%dT%H:%M:%S}+02:00</localTime>"
                "<timeZone>CST-2:00:00</timeZone></Time>"
            ),
        }
    )
    log = [{"major": 5, "minor": 75, "time": "2026-11-14T08:00:00", "serialNo": 1, "doorNo": 1}]
    _access_log(device, log)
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
    bridge: DeviceBridge = entry.runtime_data

    assert [(e.data["raw_type"], e.data["major"], e.data["minor"]) for e in bus] == [
        ("door_unlocked", 5, 0x15)
    ]
    assert bus[0].data["device_time"] == wall.replace(tzinfo=timezone(ZONE)).isoformat()

    bus.clear()
    later = wall + timedelta(seconds=3)
    log.extend(
        [
            {
                "major": 5,
                "minor": 0x15,
                "time": f"{wall:%Y-%m-%dT%H:%M:%S}",
                "serialNo": 2,
                "doorNo": 1,
            },
            {
                "major": 5,
                "minor": 0x16,
                "time": f"{later:%Y-%m-%dT%H:%M:%S}",
                "serialNo": 3,
                "doorNo": 1,
            },
            # A remote login and another operation on the device: not events (#109).
            {"major": 3, "minor": 112, "time": f"{later:%Y-%m-%dT%H:%M:%S}", "serialNo": 4},
            {"major": 3, "minor": 1029, "time": f"{later:%Y-%m-%dT%H:%M:%S}", "serialNo": 5},
        ]
    )
    caplog.set_level(logging.DEBUG, logger="custom_components.hikvision_bridge.runtime.bridge")
    await bridge.async_poll_access_log()
    await hass.async_block_till_done()
    assert [(e.data["raw_type"], e.data["state"]) for e in bus] == [("door_unlocked", "inactive")]
    assert "acs_3_112 (major 3, minor 112) left out" in caplog.text
    assert "acs_3_1029 (major 3, minor 1029) left out" in caplog.text
    assert bus[0].data["device_time"] == later.replace(tzinfo=timezone(ZONE)).isoformat()

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
