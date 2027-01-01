"""Settings of streams, and the doors, volumes and calls of a door station."""

from __future__ import annotations

from aiohttp import web
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest

from tests.conftest import device_entry
from tests.fakedevice import FakeDevice
from tests.test_intercom_entities import DEVICE_INFO_INTERCOM, DOOR_CAPS_MULTI, INTERCOM_CAPS

NS = 'version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"'
MAIN = "/ISAPI/Streaming/channels/101"
DOOR = "/ISAPI/AccessControl/Door/param"
TIMES = "/ISAPI/VideoIntercom/operationTime"
AUDIO_OUT = "/ISAPI/System/Audio/AudioOut/channels/1"
STREAM_CAPS = (
    f'<StreamingChannel {NS}><id>101</id><Video><videoCodecType opt="H.264,H.265">H.265'
    '</videoCodecType><vbrUpperCap min="32" max="16384">12288</vbrUpperCap>'
    '<maxFrameRate opt="2000,1500,50">2000</maxFrameRate></Video></StreamingChannel>'
)


def _volumes(**values: str) -> str:
    return (
        f"<AudioOut {NS}><id>1</id><AudioOutVolumelist><AudioOutVlome>"
        + "".join(f"<{name}{value}</{name}>" for name, value in values.items())
        + "</AudioOutVlome></AudioOutVolumelist></AudioOut>"
    )


def _door(number: int, seconds: int) -> str:
    return (
        f"<DoorParam {NS}><doorNo>{number}</doorNo><doorName>Gate</doorName>"
        f"<openDuration>{seconds}</openDuration></DoorParam>"
    )


def _found(hass: HomeAssistant, entry) -> dict[str, er.RegistryEntry]:
    return {
        setting.feature: item
        for setting in entry.runtime_data.profile.settings
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.domain == setting.platform and item.unique_id.endswith(f"_{setting.feature}")
    }


async def _setup(hass: HomeAssistant, serve, device: FakeDevice):
    """Set the device up; its settings start disabled and cost no reads until enabled."""
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    found = _found(hass, entry)
    device.requests.clear()
    await _refresh(hass, entry)
    asked = {path for _, path in device.requests}
    assert not asked & {MAIN, f"{DOOR}/1", TIMES, AUDIO_OUT}
    for item in found.values():
        assert item.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        er.async_get(hass).async_update_entity(item.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry, {feature: item.entity_id for feature, item in found.items()}


def _camera() -> FakeDevice:
    """A camera with a main and a sub stream; only the main one tells its choices."""
    device = FakeDevice("camera_g2")
    main = device._index[MAIN][1].split("?>", 1)[1]
    device.documents["/ISAPI/Streaming/channels"] = (
        f"<StreamingChannelList {NS}>{main}{main.replace('<id>101<', '<id>102<')}"
        "</StreamingChannelList>"
    )
    device.documents[f"{MAIN}/capabilities"] = STREAM_CAPS
    return device


async def _refresh(hass: HomeAssistant, entry) -> None:
    entry.runtime_data.refresher.request_full()
    await entry.runtime_data.refresher.async_refresh()
    await hass.async_block_till_done()


async def _set(hass: HomeAssistant, entity_id: str, value: float | str) -> None:
    domain = entity_id.split(".", maxsplit=1)[0]
    service, key = {"number": ("set_value", "value"), "select": ("select_option", "option")}[domain]
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, key: value}, blocking=True
    )
    await hass.async_block_till_done()


async def _unload(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_stream_settings(hass: HomeAssistant, serve, monkeypatch) -> None:
    device = _camera()
    entry, found = await _setup(hass, serve, device)
    # Codec and resolution are not offered; the sub stream told no choices.
    assert set(found) == {"stream_1_frame_rate", "stream_1_max_bitrate"}
    rate, bitrate = found["stream_1_frame_rate"], found["stream_1_max_bitrate"]
    state = hass.states.get(rate)
    assert (state.state, state.attributes["options"]) == ("20", ["20", "15", "0.5"])
    state = hass.states.get(bitrate)
    assert float(state.state) == 12288
    assert state.attributes["unit_of_measurement"] == "kbit/s"

    before = device._index[MAIN][1]
    device.writes.clear()
    await _set(hass, bitrate, 4096)
    after = before.replace("<vbrUpperCap>12288<", "<vbrUpperCap>4096<")
    assert device.writes == [("PUT", MAIN, after)]
    assert float(hass.states.get(bitrate).state) == 4096

    device.writes.clear()
    await _set(hass, rate, "15")
    after = after.replace("<maxFrameRate>2000<", "<maxFrameRate>1500<")
    assert device.writes == [("PUT", MAIN, after)]
    assert hass.states.get(rate).state == "15"

    # A constant bitrate is another element: followed, and written there.
    device.documents[MAIN] = after.replace(">VBR<", ">CBR<")
    await _refresh(hass, entry)
    assert float(hass.states.get(bitrate).state) == 12288
    await _set(hass, bitrate, 8192)
    assert "<constantBitRate>8192<" in device.documents[MAIN]
    assert "<vbrUpperCap>4096<" in device.documents[MAIN]

    # The camera's own connection is down: the recorder is not written to in its place.
    monkeypatch.setattr(type(entry.runtime_data), "reaches_camera", lambda *_: False)
    device.writes.clear()
    with pytest.raises(HomeAssistantError):
        await _set(hass, bitrate, 2048)
    assert device.writes == []
    await _refresh(hass, entry)
    assert hass.states.get(bitrate).state == STATE_UNAVAILABLE
    await _unload(hass, entry)


async def test_a_camera_that_keeps_its_bitrate(hass: HomeAssistant, serve) -> None:
    device = _camera()
    entry, found = await _setup(hass, serve, device)
    kept = device._index[MAIN][1]
    device.responders[MAIN] = lambda method, _body: web.Response(
        text=kept
        if method == "GET"
        else "<ResponseStatus><statusCode>1</statusCode></ResponseStatus>",
        content_type="application/xml",
    )
    with pytest.raises(HomeAssistantError):
        await _set(hass, found["stream_1_max_bitrate"], 4096)
    assert float(hass.states.get(found["stream_1_max_bitrate"]).state) == 12288
    await _unload(hass, entry)


async def test_door_station_settings(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g2")
    device.documents.update(
        {
            "/ISAPI/System/deviceInfo": DEVICE_INFO_INTERCOM,
            "/ISAPI/VideoIntercom/capabilities": INTERCOM_CAPS,
            "/ISAPI/AccessControl/RemoteControl/door/capabilities": DOOR_CAPS_MULTI,
            f"{DOOR}/1": _door(1, 5),
            f"{DOOR}/2": _door(2, 7),
            f"{TIMES}/capabilities": (
                f'<OperationTime {NS}><talkTime min="90" max="1800">90</talkTime>'
                '<maxRingTime min="15" max="60">30</maxRingTime></OperationTime>'
            ),
            TIMES: f"<OperationTime {NS}><talkTime>90</talkTime><maxRingTime>30</maxRingTime></OperationTime>",
            f"{AUDIO_OUT}/capabilities": _volumes(
                volume=' min="0" max="10">7', talkVolume=' min="0" max="10">6'
            ),
            AUDIO_OUT: _volumes(volume=">7", talkVolume=">6"),
        }
    )
    entry, found = await _setup(hass, serve, device)
    assert {feature: float(hass.states.get(item).state) for feature, item in found.items()} == {
        "door_1_open_time": 5,
        "door_2_open_time": 7,
        "station_output_volume": 7,
        "station_talk_volume": 6,
        "station_talk_time": 90,
        "station_max_ring_time": 30,
    }
    device.writes.clear()
    await _set(hass, found["door_2_open_time"], 20)
    await _set(hass, found["station_talk_volume"], 9)
    await _set(hass, found["station_talk_time"], 300)
    assert device.writes == [
        ("PUT", f"{DOOR}/2", _door(2, 20)),
        ("PUT", AUDIO_OUT, _volumes(volume=">7", talkVolume=">9")),
        (
            "PUT",
            TIMES,
            f"<OperationTime {NS}><talkTime>300</talkTime><maxRingTime>30</maxRingTime></OperationTime>",
        ),
    ]
    assert float(hass.states.get(found["door_2_open_time"]).state) == 20
    assert float(hass.states.get(found["door_1_open_time"]).state) == 5
    await _unload(hass, entry)
