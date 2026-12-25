"""PTZ buttons and preset select of a camera."""

from __future__ import annotations

from aiohikvision.services import media as lib_media
from aiohttp import web
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest

from tests.conftest import device_entry
from tests.fakedevice import FakeDevice
from tests.model.test_ptz import CAPS, PARK, PRESETS
from tests.test_status_entities import _entity


async def test_ptz_entities(hass: HomeAssistant, serve, monkeypatch) -> None:
    monkeypatch.setattr(lib_media, "STEP_SECONDS", 0)
    device = FakeDevice("camera_g3")
    device.documents.update(
        {
            "/ISAPI/PTZCtrl/channels/1/capabilities": CAPS,
            "/ISAPI/PTZCtrl/channels/1/presets": PRESETS,
        }
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    preset = _entity(hass, entry, "select", "_ptz_preset")
    state = hass.states.get(preset.entity_id)
    assert state.attributes["options"] == ["Gate", "Gate (2)", "Preset 3"]
    device.writes.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": preset.entity_id, "option": "Gate (2)"},
        blocking=True,
    )
    assert device.writes == [("PUT", "/ISAPI/PTZCtrl/channels/1/presets/2/goto", "")]

    left = _entity(hass, entry, "button", "_ptz_pan_left")
    device.writes.clear()
    await hass.services.async_call("button", "press", {"entity_id": left.entity_id}, blocking=True)
    assert [(m, p) for m, p, _ in device.writes] == [
        ("PUT", "/ISAPI/PTZCtrl/channels/1/continuous"),
        ("PUT", "/ISAPI/PTZCtrl/channels/1/continuous"),
    ]
    assert "<pan>-50</pan>" in device.writes[0][2]
    assert "<pan>0</pan><tilt>0</tilt><zoom>0</zoom>" in device.writes[1][2]

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_fixed_camera_has_no_ptz(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g3")
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert not [
        e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if "_ptz_" in e.unique_id
    ]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_ptz_buttons_go_when_ptz_is_off(hass: HomeAssistant, serve) -> None:
    """Buttons made from a switched-off serial PTZ are removed once that is recognised."""
    device = FakeDevice("camera_g3")
    device.documents["/ISAPI/PTZCtrl/channels/1/capabilities"] = CAPS
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)

    def ptz_buttons() -> list[er.RegistryEntry]:
        return [
            e
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            if e.domain == "button" and "_ptz_" in e.unique_id
        ]

    assert len(ptz_buttons()) == 6

    device.documents["/ISAPI/PTZCtrl/channels/1/capabilities"] = CAPS.replace(
        "<ContinuousPanTiltSpace>", "<enabled>false</enabled><ContinuousPanTiltSpace>", 1
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ptz_buttons() == []
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_park_action_entities(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("camera_g3")
    device.documents["/ISAPI/PTZCtrl/channels/1/parkaction"] = PARK
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    switch = _entity(hass, entry, "switch", "_image_park_action")
    assert hass.states.get(switch.entity_id).state == "off"
    kind = _entity(hass, entry, "select", "_image_park_action_type")
    state = hass.states.get(kind.entity_id)
    assert state.state == "preset"
    assert "patrol" in state.attributes["options"]
    number = _entity(hass, entry, "number", "_image_park_time")
    assert float(hass.states.get(number.entity_id).state) == 30

    device.writes.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": kind.entity_id, "option": "patrol"},
        blocking=True,
    )
    method, path, body = device.writes[0]
    assert (method, path) == ("PUT", "/ISAPI/PTZCtrl/channels/1/parkaction")
    assert "<ActionType>patrol</ActionType>" in body
    assert "<ActionNum>1</ActionNum>" in body
    assert "<Parktime>30</Parktime>" in body

    action_number = _entity(hass, entry, "select", "_image_park_action_number")
    state = hass.states.get(action_number.entity_id)
    assert state.state == "1"
    assert state.attributes["options"] == [str(n) for n in range(1, 9)]

    # A scan takes no number: the device stores 0 and the select is unavailable.
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": kind.entity_id, "option": "autoscan"},
        blocking=True,
    )
    path = "/ISAPI/PTZCtrl/channels/1/parkaction"
    device.documents[path] = device.documents[path].replace(
        "<ActionNum>1</ActionNum>", "<ActionNum>0</ActionNum>"
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(action_number.entity_id).state == "unavailable"

    # Back to a preset: a valid number is sent along instead of the 0 the scan left.
    device.writes.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": kind.entity_id, "option": "preset"},
        blocking=True,
    )
    body = device.writes[0][2]
    assert "<ActionType>preset</ActionType>" in body
    assert "<ActionNum>1</ActionNum>" in body

    device.writes.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": action_number.entity_id, "option": "7"},
        blocking=True,
    )
    body = device.writes[0][2]
    assert "<ActionType>preset</ActionType>" in body
    assert "<ActionNum>7</ActionNum>" in body

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


# The proxy PTZ capabilities of an older recorder (#101): PTZ control on, no movement spaces.
PROXY_CAPS = (
    '<PTZChannelCap xmlns="http://www.hikvision.com/ver20/XMLSchema" version="1.0">'
    '<id min="1" max="0">1</id><enabled opt="true,false">true</enabled>'
    '<videoInputID>1</videoInputID><controlProtocol opt="PELCO-D,HIKVISION">HIKVISION'
    "</controlProtocol><isSupportPosition3D>true</isSupportPosition3D></PTZChannelCap>"
)
PROXY_CAPS_OFF = PROXY_CAPS.replace("true</enabled>", "false</enabled>")
# What a recorder answers to the PTZ requests it does not take (#125).
REFUSED = (
    '<ResponseStatus xmlns="http://www.hikvision.com/ver20/XMLSchema" version="1.0">'
    "<statusCode>6</statusCode><statusString>Invalid XML Content</statusString>"
    "<subStatusCode>badXmlContent</subStatusCode></ResponseStatus>"
)
PROXY_BUTTONS = {
    "_ptz_pan_left",
    "_ptz_pan_right",
    "_ptz_tilt_up",
    "_ptz_tilt_down",
    "_ptz_zoom_in",
    "_ptz_zoom_out",
    "_ptz_focus_plus",
    "_ptz_focus_minus",
    "_ptz_autofocus",
}


async def test_recorder_proxy_moves_and_focus(hass: HomeAssistant, serve, monkeypatch) -> None:
    """A recorder that refuses PTZCtrl moves and focuses cameras through its proxy calls."""
    monkeypatch.setattr(lib_media, "STEP_SECONDS", 0)
    device = FakeDevice("nvr")
    device.documents["/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/capabilities"] = PROXY_CAPS
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    bridge = entry.runtime_data

    def proxy_buttons() -> list[er.RegistryEntry]:
        return [
            e
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            if e.domain == "button" and "_ptz_" in e.unique_id
        ]

    # Only channel 1 offers them, and they start disabled: the recorder does not say whether
    # the camera can move or has a motorized lens.
    found = proxy_buttons()
    assert {
        suffix for suffix in PROXY_BUTTONS if any(e.unique_id.endswith(suffix) for e in found)
    } == PROXY_BUTTONS
    assert len(found) == len(PROXY_BUTTONS)
    assert all(e.disabled_by is er.RegistryEntryDisabler.INTEGRATION for e in found)
    assert {bridge.ha_device_id("1")} == {e.device_id for e in found}

    for item in found:
        registry.async_update_entity(item.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    async def press(suffix: str) -> list[tuple[str, str, str]]:
        device.writes.clear()
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": _entity(hass, entry, "button", suffix).entity_id},
            blocking=True,
        )
        return list(device.writes)

    zoom = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/continuous"
    assert await press("_ptz_zoom_in") == [
        ("PUT", zoom, "<PTZData><zoom>60</zoom></PTZData>"),
        ("PUT", zoom, "<PTZData><zoom>0</zoom></PTZData>"),
    ]
    assert (await press("_ptz_zoom_out"))[0][2] == "<PTZData><zoom>-60</zoom></PTZData>"
    assert await press("_ptz_pan_left") == [
        ("PUT", zoom, "<PTZData><pan>-60</pan><tilt>0</tilt></PTZData>"),
        ("PUT", zoom, "<PTZData><pan>0</pan><tilt>0</tilt></PTZData>"),
    ]
    for suffix, move in (
        ("_ptz_pan_right", "<pan>60</pan><tilt>0</tilt>"),
        ("_ptz_tilt_up", "<pan>0</pan><tilt>60</tilt>"),
        ("_ptz_tilt_down", "<pan>0</pan><tilt>-60</tilt>"),
    ):
        assert (await press(suffix))[0][2] == f"<PTZData>{move}</PTZData>"
    focus = "/ISAPI/ContentMgmt/InputProxy/channels/1/video/focus"
    assert await press("_ptz_focus_plus") == [
        ("PUT", focus, "<FocusData><focus>60</focus></FocusData>"),
        ("PUT", focus, "<FocusData><focus>0</focus></FocusData>"),
    ]
    assert (await press("_ptz_focus_minus"))[0][2] == "<FocusData><focus>-60</focus></FocusData>"
    assert await press("_ptz_autofocus") == [
        ("PUT", "/ISAPI/PTZCtrl/channels/1/onepushfoucs/start", "")
    ]

    # Refused there, the autofocus goes through the proxy calls as well.
    device.responders["/ISAPI/PTZCtrl/channels/1/onepushfoucs/start"] = lambda _m, _b: web.Response(
        status=400, text=REFUSED, content_type="application/xml"
    )
    assert (await press("_ptz_autofocus"))[1:] == [
        ("PUT", "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/onepushfoucs/start", "")
    ]

    # The move action goes through the same call, with everything that moves in one request.
    device.writes.clear()
    await hass.services.async_call(
        "hikvision_bridge",
        "ptz_move",
        {"device_id": bridge.device_ids["1"], "pan": 30, "zoom": -40, "duration": 0.1},
        blocking=True,
    )
    assert device.writes == [
        ("PUT", zoom, "<PTZData><pan>30</pan><tilt>0</tilt><zoom>-40</zoom></PTZData>"),
        ("PUT", zoom, "<PTZData><pan>0</pan><tilt>0</tilt><zoom>0</zoom></PTZData>"),
    ]
    device.writes.clear()
    await hass.services.async_call(
        "hikvision_bridge",
        "ptz_preset",
        {"device_id": bridge.device_ids["1"], "preset": 3},
        blocking=True,
    )
    assert device.writes == [
        ("PUT", "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/presets/3/goto", "")
    ]

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("status", [200, 400])
async def test_recorder_that_calls_its_ptz_off(hass: HomeAssistant, serve, status: int) -> None:
    """A DS-7808NB-K2/8P refuses PTZCtrl and says "enabled false" for a PTZ camera (#125)."""
    device = FakeDevice("nvr")
    device.responders["/ISAPI/PTZCtrl/channels/1/capabilities"] = lambda _m, _b: web.Response(
        status=status, text=REFUSED, content_type="application/xml"
    )
    device.documents["/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/capabilities"] = PROXY_CAPS_OFF
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    found = [
        e
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if "_ptz_" in e.unique_id
    ]
    assert len(found) == len(PROXY_BUTTONS)
    assert all(e.disabled_by is er.RegistryEntryDisabler.INTEGRATION for e in found)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("answers", [True, False])
async def test_recorder_without_proxy_ptz_has_no_buttons(
    hass: HomeAssistant, serve, answers: bool
) -> None:
    """A proxy PTZ switched off makes no buttons.

    Neither without 3D positioning, nor on a recorder that answers the usual PTZ request.
    """
    device = FakeDevice("nvr")
    caps = PROXY_CAPS_OFF
    if answers:
        device.documents["/ISAPI/PTZCtrl/channels/1/capabilities"] = (
            "<PTZChanelCap><enabled>false</enabled></PTZChanelCap>"
        )
    else:
        caps = caps.replace("<isSupportPosition3D>true</isSupportPosition3D>", "")
    device.documents["/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/capabilities"] = caps
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert not [
        e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if "_ptz_" in e.unique_id
    ]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_panel_lists_the_ptz_buttons_that_are_on(
    hass: HomeAssistant, serve, hass_ws_client
) -> None:
    """The panel shows a camera's PTZ buttons on the live picture once they are on (#101)."""
    device = FakeDevice("nvr")
    device.documents["/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/capabilities"] = PROXY_CAPS
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    async def ptz() -> dict[str, dict[str, str]]:
        await client.send_json_auto_id({"type": "hikvision_bridge/cameras"})
        answer = await client.receive_json()
        assert answer["success"]
        return {c["channel_id"]: c["ptz"] for c in answer["result"]["cameras"]}

    # The proxy buttons start disabled, so the panel has none yet.
    assert not any((await ptz()).values())

    registry = er.async_get(hass)
    zoom = {
        suffix: _entity(hass, entry, "button", f"_ptz_{suffix}").entity_id
        for suffix in ("zoom_in", "zoom_out")
    }
    for entity_id in zoom.values():
        registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    found = await ptz()
    assert found["1"] == zoom
    assert list(found["1"]) == ["zoom_in", "zoom_out"]
    assert not any(moves for channel, moves in found.items() if channel != "1")

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("listed", [True, False])
async def test_recorder_proxy_presets(hass: HomeAssistant, serve, listed: bool) -> None:
    """The presets a recorder lists for a camera it moves by proxy calls make a select (#125)."""
    device = FakeDevice("nvr")
    device.responders["/ISAPI/PTZCtrl/channels/1/capabilities"] = lambda _m, _b: web.Response(
        text=REFUSED, content_type="application/xml"
    )
    device.documents["/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/capabilities"] = PROXY_CAPS_OFF
    presets = "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/presets"
    device.documents[presets] = (
        "<PTZPresetList>"
        "<PTZPreset><enabled>true</enabled><id>1</id><presetName>Gate</presetName></PTZPreset>"
        "<PTZPreset><enabled>true</enabled><id>4</id><presetName>Gate</presetName></PTZPreset>"
        "<PTZPreset><enabled>false</enabled><id>5</id><presetName>Off</presetName></PTZPreset>"
        "</PTZPresetList>"
        if listed
        else REFUSED
    )
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    # A refused list costs the select only, not the buttons.
    assert len([e for e in entries if e.domain == "button" and "_ptz_" in e.unique_id]) == 9
    found = [e for e in entries if e.unique_id.endswith("_ptz_preset")]
    assert len(found) == listed
    if listed:
        select = found[0]
        assert select.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        registry.async_update_entity(select.entity_id, disabled_by=None)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(select.entity_id).attributes["options"] == ["Gate", "Gate (4)"]
        device.writes.clear()
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select.entity_id, "option": "Gate (4)"},
            blocking=True,
        )
        assert device.writes == [("PUT", f"{presets}/4/goto", "")]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
