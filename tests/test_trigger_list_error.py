"""Detections of a camera that fails on its event trigger list (#128)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest

from tests.conftest import device_entry
from tests.fakedevice import FakeDevice

TRIGGERS = "/ISAPI/Event/triggers"
CHANNEL_CAPS = "/ISAPI/Event/channels/capabilities"
DEVICE_ERROR = (
    "<ResponseStatus><statusCode>6</statusCode><statusString>Device Error</statusString>"
    "<subStatusCode>deviceError</subStatusCode></ResponseStatus>"
)
DETECTIONS = (
    "_ch1_event_motion",
    "_ch1_event_intrusion",
    "_ch1_event_line_crossing",
    "_ch1_event_region_entrance",
    "_ch1_event_region_exiting",
    "_ch1_event_tamper",
)


async def _detections(hass: HomeAssistant, serve, device: FakeDevice) -> set[str]:
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    found = {
        suffix
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        for suffix in DETECTIONS
        if item.domain == "binary_sensor" and item.unique_id.endswith(suffix)
    }
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    return found


@pytest.mark.parametrize("answer", [(500, DEVICE_ERROR), (404, "<ResponseStatus/>")])
async def test_detections_come_from_the_channel_capabilities(
    hass: HomeAssistant, serve, answer
) -> None:
    """A camera without storage answers the trigger list with HTTP 500 (DS-2CD2647G3)."""
    device = FakeDevice("camera_g3")
    device.overrides[TRIGGERS] = answer
    assert await _detections(hass, serve, device) == set(DETECTIONS)


async def test_the_trigger_list_still_decides_when_it_answers(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g3")
    # Capabilities without line crossing: the triggers, which list it, win.
    device.overrides[CHANNEL_CAPS] = (
        200,
        '<ChannelEventCapList version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
        '<ChannelEventCap><eventType opt="VMD"/><channelID>1</channelID></ChannelEventCap>'
        "</ChannelEventCapList>",
    )
    assert "_ch1_event_line_crossing" in await _detections(hass, serve, device)


async def test_no_detections_without_either_list(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g3")
    device.overrides[TRIGGERS] = (500, DEVICE_ERROR)
    device.overrides[CHANNEL_CAPS] = (404, "<ResponseStatus/>")
    assert await _detections(hass, serve, device) == set()
