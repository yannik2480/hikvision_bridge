"""The zero channel of a recorder, several cameras in one picture (#119)."""

from __future__ import annotations

from urllib.parse import urlsplit

from homeassistant.components.camera import CameraEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

from custom_components.hikvision_bridge.camera import ZeroChannelCamera
from custom_components.hikvision_bridge.const import OPT_TRY_ENCRYPTED_STREAM
from custom_components.hikvision_bridge.runtime.discovery import ZERO_CHANNELS
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice

LISTING = """<?xml version="1.0" encoding="UTF-8" ?>
<ZeroVideoChannelList version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">
<ZeroVideoChannel><id>1</id><enabled>{}</enabled><inputPort>0</inputPort></ZeroVideoChannel>
</ZeroVideoChannelList>"""


async def _setup(hass: HomeAssistant, serve, device: FakeDevice):
    server = await serve(device)
    # The fixture's recorder reports stream encryption, which blocks live streams without this.
    entry = device_entry(server, device, {OPT_TRY_ENCRYPTED_STREAM: True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _registered(hass: HomeAssistant, entry) -> er.RegistryEntry | None:
    entries = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return next((e for e in entries if e.unique_id.endswith("_device_zero_channel")), None)


async def test_zero_channel_is_a_camera_of_the_recorder(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("nvr")
    device.overrides[ZERO_CHANNELS] = (200, LISTING.format("true"))
    entry = await _setup(hass, serve, device)

    found = _registered(hass, entry)
    assert found is not None
    assert found.domain == "camera"
    assert found.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    recorder = dr.async_get(hass).async_get(found.device_id)
    assert recorder.via_device_id is None

    camera = ZeroChannelCamera(entry.runtime_data)
    assert camera.supported_features & CameraEntityFeature.STREAM
    assert camera.use_stream_for_stills
    assert urlsplit(await camera.stream_source()).path == "/Streaming/Channels/001"

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    "answer",
    [(200, LISTING.format("false")), (403, "<ResponseStatus/>"), (500, "<ResponseStatus/>"), None],
)
async def test_no_camera_without_a_zero_channel(hass: HomeAssistant, serve, answer) -> None:
    device = FakeDevice("nvr")
    if answer is not None:
        device.overrides[ZERO_CHANNELS] = answer
    entry = await _setup(hass, serve, device)
    assert _registered(hass, entry) is None
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_a_camera_is_not_asked_for_a_zero_channel(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g3")
    entry = await _setup(hass, serve, device)
    assert ("GET", ZERO_CHANNELS) not in device.requests
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
