"""The diagnostics show each event type's last notification as the device sent it (#87)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from unittest.mock import patch

from aiohikvision.isapi.wire import feed
from aiohikvision.isapi.wire.feed import FeedFrame, MultipartSplitter
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.hikvision_bridge.const import BUS_EVENT
from custom_components.hikvision_bridge.diagnostics import async_get_config_entry_diagnostics
from custom_components.hikvision_bridge.runtime import raw_events, router as router_module
from custom_components.hikvision_bridge.runtime.router import Origin
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice, event_xml, picture_part, xml_part
from tests.test_router_limits import _router

GATE = "<dynChannelID>1</dynChannelID>\n<channelName>Gate</channelName>\n"


def _parts(*chunks: bytes):
    return list(MultipartSplitter("boundary").push(b"".join(chunks) + b"--boundary\r\n"))


def test_event_parts_keep_their_masked_text() -> None:
    (part,) = _parts(xml_part(event_xml("VMD", channel="3", extra=GATE)))
    frame = raw_events.frame_from_part(part)
    assert isinstance(frame, FeedFrame)
    raw = frame.extra[raw_events.RAW_KEY]
    assert "<channelID>3</channelID>" in raw
    assert "<dynChannelID>1</dynChannelID>" in raw
    assert "<eventType>VMD</eventType>" in raw
    assert "10.0.0.92" not in raw
    assert "02:00:00:00:01:01" not in raw


def test_personal_values_are_masked() -> None:
    """Plates, card numbers and names never reach the diagnostics, in XML or JSON parts."""
    anpr, access = _parts(
        xml_part(
            event_xml(
                "ANPR",
                extra="<ANPR><licensePlate>B AB 1234</licensePlate>"
                "<confidenceLevel>97</confidenceLevel></ANPR>\n",
            )
        ),
        xml_part(
            '{"eventType": "AccessControllerEvent", "channelID": 1, "ipAddress": "10.0.0.92",'
            ' "AccessControllerEvent": {"cardNo": "12345678", "name": "Jane Doe",'
            ' "employeeNoString": "42", "serialNo": 123456, "majorEventType": 5}}',
            "application/json",
        ),
    )
    raw = raw_events.masked(anpr.body)
    assert "B AB 1234" not in raw
    assert "<confidenceLevel>97</confidenceLevel>" in raw
    assert "<eventType>ANPR</eventType>" in raw
    assert "<dateTime>2026-10-21T11:18:01+02:00</dateTime>" in raw
    raw = raw_events.masked(access.body)
    for value in ("12345678", "Jane Doe", "10.0.0.92", "123456"):
        assert value not in raw
    assert '"eventType": "AccessControllerEvent"' in raw
    assert '"channelID": 1' in raw
    assert '"majorEventType": 5' in raw


def test_heartbeats_pictures_and_long_parts() -> None:
    heartbeat, picture, long = _parts(
        xml_part(event_xml("videoloss", state="inactive")),
        picture_part(b"\xff\xd8jpeg\xff\xd9"),
        xml_part(event_xml("VMD", extra="<slot>1</slot>\n" * 1000)),
    )
    beat = raw_events.frame_from_part(heartbeat)
    assert isinstance(beat, FeedFrame)
    assert raw_events.RAW_KEY not in beat.extra
    assert raw_events.frame_from_part(picture) == b"\xff\xd8jpeg\xff\xd9"
    frame = raw_events.frame_from_part(long)
    assert isinstance(frame, FeedFrame)
    assert len(frame.extra[raw_events.RAW_KEY]) == raw_events.MAX_RAW + 3


def test_install_lets_the_stream_reader_keep_the_text() -> None:
    raw_events.install()
    raw_events.install()
    assert feed.frame_from_part is raw_events.frame_from_part
    (part,) = _parts(xml_part(event_xml("VMD", channel="3")))
    frame = feed.frame_from_part(part)
    assert isinstance(frame, FeedFrame)
    assert raw_events.RAW_KEY in frame.extra


def test_router_keeps_the_last_text_per_channel_and_type() -> None:
    router = _router({"1", "3"})
    origin = Origin("main")

    def frame(kind: str, channel: str, raw: str) -> FeedFrame:
        return FeedFrame(kind, "active", channel_id=channel, extra={raw_events.RAW_KEY: raw})

    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        router._intake(origin, frame("VMD", "3", "first"))
        router._intake(origin, frame("VMD", "3", "second"))
        router._intake(origin, frame("linedetection", "3", "line"))
        router._intake(origin, frame("VMD", "33", "unknown"))
        router._intake(origin, FeedFrame("VMD", "active", channel_id="1"))
    assert router.raw == {"3": {"VMD": "second", "linedetection": "line"}}
    assert router.unknown_channels["33"]["raw"] == "unknown"


async def test_diagnostics_show_the_notification_as_sent(hass: HomeAssistant, serve) -> None:
    def now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    device = FakeDevice(
        "nvr",
        stream_parts=[lambda: xml_part(event_xml("VMD", channel="3", when=now(), extra=GATE))],
        stream_hold=2,
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    bus = async_capture_events(hass, BUS_EVENT)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(100):  # the feed runs in the background over a real socket
        if bus:
            break
        await asyncio.sleep(0.02)
    await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, entry)
    raw = result["events"]["raw"]["3"]["VMD"]
    assert "<dynChannelID>1</dynChannelID>" in raw
    text = json.dumps(result, default=str)
    for secret in ("10.0.0.92", "02:00:00:00:01:01", device.password, device.username):
        assert secret not in text

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def test_frames_named_only_by_dyn_channel_id_are_marked() -> None:
    """The router moves such a frame to the analog input the hybrid DVR means (#87)."""
    dyn_only, empty_channel, both, plain, json_dyn, json_both = _parts(
        xml_part(
            event_xml("VMD", channel=None).replace(
                "<channelID/>", "<dynChannelID>33</dynChannelID>"
            )
        ),
        xml_part(event_xml("VMD", channel=None, extra="<dynChannelID>34</dynChannelID>\n")),
        xml_part(event_xml("VMD", channel="3", extra=GATE)),
        xml_part(event_xml("VMD", channel="3")),
        xml_part('{"eventType": "VMD", "dynChannelID": 33}', "application/json"),
        xml_part('{"eventType": "VMD", "channelID": 3, "dynChannelID": 33}', "application/json"),
    )
    for part, channel in ((dyn_only, "33"), (empty_channel, "34")):
        frame = raw_events.frame_from_part(part)
        assert isinstance(frame, FeedFrame)
        assert frame.channel_id == channel
        assert frame.extra[raw_events.DYN_KEY] is True
    for part in (both, plain):
        frame = raw_events.frame_from_part(part)
        assert isinstance(frame, FeedFrame)
        assert raw_events.DYN_KEY not in frame.extra
    assert raw_events.only_dyn_channel(json_dyn.body)
    assert not raw_events.only_dyn_channel(json_both.body)
