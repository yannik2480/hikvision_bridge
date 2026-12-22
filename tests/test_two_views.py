"""Detections of a camera with two views whose trigger list names only the first (#136)."""

from __future__ import annotations

import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from tests.conftest import device_entry
from tests.fakedevice import FIXTURES, FakeDevice

STREAM = "/ISAPI/Streaming/channels"
CHANNEL_CAPS = "/ISAPI/Event/channels/capabilities"


def _two_views(second: str) -> FakeDevice:
    device = FakeDevice("camera_g3")
    first = (FIXTURES / "camera_g3" / "ISAPI_Streaming_channels_101.xml").read_text()
    first = first[first.index("<StreamingChannel ") :]
    other = first.replace("<id>101</id>", "<id>201</id>").replace(
        "<videoInputChannelID>1</videoInputChannelID>",
        "<videoInputChannelID>2</videoInputChannelID>",
    )
    device.overrides[STREAM] = (200, f"<StreamingChannelList>{first}{other}</StreamingChannelList>")
    device.overrides[CHANNEL_CAPS] = (
        200,
        '<ChannelEventCapList version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
        '<ChannelEventCap><eventType opt="VMD"/><channelID>1</channelID></ChannelEventCap>'
        f'<ChannelEventCap><eventType opt="{second}"/><channelID>2</channelID></ChannelEventCap>'
        "</ChannelEventCapList>",
    )
    return device


async def _detections(hass: HomeAssistant, serve, device: FakeDevice) -> set[str]:
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert set(entry.runtime_data.profile.channels) == {"1", "2"}
    return {
        "_ch" + item.unique_id.rsplit("_ch", 1)[1]
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.domain == "binary_sensor" and re.search(r"_ch\d+_event_", item.unique_id)
    }


async def test_second_view_has_the_events_its_channel_lists(hass: HomeAssistant, serve) -> None:
    found = await _detections(hass, serve, _two_views("VMD,linedetection"))
    assert {f for f in found if f.startswith("_ch2")} == {
        "_ch2_event_motion",
        "_ch2_event_line_crossing",
    }
    # The first view keeps what its triggers list, beyond the one type listed here.
    assert "_ch1_event_line_crossing" in found


async def test_second_view_without_events(hass: HomeAssistant, serve) -> None:
    found = await _detections(hass, serve, _two_views(""))
    assert not [f for f in found if f.startswith("_ch2")]
