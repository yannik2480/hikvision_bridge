"""Motion sensitivity, picture overlays, clock deviation and open streams."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest

from tests.conftest import device_entry
from tests.fakedevice import FakeDevice

NS = 'version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema"'
INPUT = "/ISAPI/System/Video/inputs/channels/1"
MOTION = f"{INPUT}/motionDetection"
OVERLAYS = f"{INPUT}/overlays"
TIME = "/ISAPI/System/time"
SESSIONS = "/ISAPI/Streaming/status"

MOTION_CAPS = (
    f'<MotionDetection {NS}><enabled opt="true,false">true</enabled>'
    '<regionType opt="grid,region">grid</regionType><MotionDetectionLayout>'
    '<sensitivityLevel min="0" max="100">60</sensitivityLevel>'
    "</MotionDetectionLayout></MotionDetection>"
)
OVERLAY_CAPS = (
    f'<VideoOverlay {NS}><DateTimeOverlay><enabled opt="true,false">true</enabled>'
    '</DateTimeOverlay><channelNameOverlay><enabled opt="true,false">true</enabled>'
    "</channelNameOverlay></VideoOverlay>"
)
OVERLAY = (
    f"<VideoOverlay {NS}><DateTimeOverlay><enabled>true</enabled>"
    "<dateStyle>DD-MM-YYYY</dateStyle></DateTimeOverlay>"
    "<channelNameOverlay><enabled>false</enabled></channelNameOverlay></VideoOverlay>"
)
ADDED = {
    "number": ("image_motion_sensitivity",),
    "switch": ("image_date_overlay", "image_name_overlay"),
    "sensor": ("clock_deviation", "open_streams"),
}


def _time(ahead: int) -> str:
    now = (dt_util.utcnow() + timedelta(seconds=ahead)).isoformat(timespec="seconds")
    return f"<Time {NS}><timeMode>manual</timeMode><localTime>{now}</localTime></Time>"


def _sessions(count: int) -> str:
    return (
        f"<StreamingStatus {NS}><totalStreamingSessions>{count}</totalStreamingSessions>"
        "</StreamingStatus>"
    )


def _device(profile: str) -> FakeDevice:
    device = FakeDevice(profile)
    device.documents.update(
        {
            f"{MOTION}/capabilities": MOTION_CAPS,
            f"{OVERLAYS}/capabilities": OVERLAY_CAPS,
            OVERLAYS: OVERLAY,
            TIME: _time(0),
            SESSIONS: _sessions(3),
        }
    )
    return device


def _found(hass: HomeAssistant, entry) -> dict[str, er.RegistryEntry]:
    items = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {
        feature: item
        for domain, features in ADDED.items()
        for feature in features
        for item in items
        if item.domain == domain and item.unique_id.endswith(f"_{feature}")
    }


async def _setup(hass: HomeAssistant, serve, device: FakeDevice, *, enable: bool = True):
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    found = _found(hass, entry)
    assert all(item.disabled_by is er.RegistryEntryDisabler.INTEGRATION for item in found.values())
    if enable:
        for item in found.values():
            er.async_get(hass).async_update_entity(item.entity_id, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    return entry, {feature: item.entity_id for feature, item in found.items()}


async def _refresh(hass: HomeAssistant, entry) -> None:
    entry.runtime_data.refresher.request_full()
    await entry.runtime_data.refresher.async_refresh()
    await hass.async_block_till_done()


async def _unload(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_disabled_entities_cost_no_requests(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g2")
    entry, found = await _setup(hass, serve, device, enable=False)
    assert set(found) == {feature for features in ADDED.values() for feature in features}
    device.requests.clear()
    await _refresh(hass, entry)
    assert not {path for _, path in device.requests} & {OVERLAYS, TIME, SESSIONS}
    await _unload(hass, entry)


async def test_overlays(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g2")
    entry, found = await _setup(hass, serve, device)
    date = found["image_date_overlay"]
    assert hass.states.get(date).state == STATE_ON
    assert hass.states.get(found["image_name_overlay"]).state == STATE_OFF
    device.writes.clear()
    await hass.services.async_call("switch", "turn_off", {"entity_id": date}, blocking=True)
    # Only the switch of the date changes; the name keeps its own.
    (write,) = device.writes
    assert write == ("PUT", OVERLAYS, OVERLAY.replace("<enabled>true", "<enabled>false"))
    await hass.async_block_till_done()
    assert hass.states.get(date).state == STATE_OFF
    await _unload(hass, entry)


async def test_motion_sensitivity_keeps_a_drawn_polygon(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g3")
    entry, found = await _setup(hass, serve, device)
    number = found["image_motion_sensitivity"]
    before = device._index[MOTION][1]
    assert "<regionType>grid<" in before
    state = hass.states.get(number)
    assert f"<sensitivityLevel>{round(float(state.state))}<" in before
    assert (state.attributes["min"], state.attributes["max"]) == (0, 100)

    device.writes.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": 35}, blocking=True
    )
    ((_method, path, body),) = device.writes
    assert path == MOTION
    assert "<sensitivityLevel>35<" in body
    # Written back as a grid, the camera would replace the polygon drawn on it.
    assert "<regionType>region<" in body
    points = [line for line in before.splitlines() if "<position" in line]
    assert points == [line for line in body.splitlines() if "<position" in line]
    await hass.async_block_till_done()
    assert float(hass.states.get(number).state) == 35
    await _unload(hass, entry)


@pytest.mark.parametrize(
    ("maximum", "asked", "written"), [(100, 61, 60), (100, 75, 80), (100, 100, 100), (95, 95, 80)]
)
async def test_motion_sensitivity_follows_the_step_of_the_camera(
    hass: HomeAssistant, serve, maximum: int, asked: int, written: int
) -> None:
    """Cameras that take every 20th value answer 200 to another one and keep the old one."""
    device = _device("camera_g3")
    device.documents[f"{MOTION}/capabilities"] = MOTION_CAPS.replace(
        'max="100"', f'max="{maximum}" step="20"'
    )
    entry, found = await _setup(hass, serve, device)
    number = found["image_motion_sensitivity"]
    assert hass.states.get(number).attributes["step"] == 20
    device.writes.clear()
    await hass.services.async_call(
        "number", "set_value", {"entity_id": number, "value": asked}, blocking=True
    )
    ((_method, _path, body),) = device.writes
    assert f"<sensitivityLevel>{written}<" in body
    await _unload(hass, entry)


async def test_motion_sensitivity_keeps_a_grid(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g2")
    device.documents[f"{MOTION}/capabilities"] = MOTION_CAPS.replace("grid,region", "grid")
    entry, found = await _setup(hass, serve, device)
    before = device._index[MOTION][1]
    device.writes.clear()
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": found["image_motion_sensitivity"], "value": 35},
        blocking=True,
    )
    ((_method, _path, body),) = device.writes
    assert body == before.replace("<sensitivityLevel>60<", "<sensitivityLevel>35<")
    assert body != before
    await _unload(hass, entry)


async def test_clock_and_open_streams(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g2")
    entry, found = await _setup(hass, serve, device)
    assert abs(int(hass.states.get(found["clock_deviation"]).state)) <= 2
    assert hass.states.get(found["open_streams"]).state == "3"
    device.documents.update({TIME: _time(-7200), SESSIONS: _sessions(0)})
    await _refresh(hass, entry)
    assert int(hass.states.get(found["clock_deviation"]).state) == pytest.approx(-7200, abs=3)
    assert hass.states.get(found["open_streams"]).state == "0"
    await _unload(hass, entry)


async def test_failing_resources_do_not_cost_the_others(hass: HomeAssistant, serve) -> None:
    device = _device("camera_g2")
    for path in (f"{OVERLAYS}/capabilities", TIME, SESSIONS):
        device.overrides[path] = (503, "")
    entry, found = await _setup(hass, serve, device)
    assert set(found) == {"image_motion_sensitivity"}
    assert hass.states.get(found["image_motion_sensitivity"]).state != STATE_UNAVAILABLE
    await _unload(hass, entry)


async def test_recorder_does_not_answer_for_its_cameras(hass: HomeAssistant, serve) -> None:
    entry, found = await _setup(hass, serve, _device("nvr"))
    assert set(found) == {"clock_deviation", "open_streams"}
    await _unload(hass, entry)


async def test_no_write_while_the_camera_is_out_of_reach(
    hass: HomeAssistant, serve, monkeypatch
) -> None:
    device = _device("camera_g2")
    entry, found = await _setup(hass, serve, device)
    monkeypatch.setattr(type(entry.runtime_data), "reaches_camera", lambda *_: False)
    device.writes.clear()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": found["image_date_overlay"]}, blocking=True
        )
    assert device.writes == []
    await _refresh(hass, entry)
    assert hass.states.get(found["image_date_overlay"]).state == STATE_UNAVAILABLE
    await _unload(hass, entry)
