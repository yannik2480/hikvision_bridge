"""The strobe light is a siren entity: on flashes it for the set duration, off stops it (#122)."""

from __future__ import annotations

from datetime import timedelta
import json

from aiohttp import web
from homeassistant import config_entries
from homeassistant.components.siren import SirenEntityFeature
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hikvision_bridge.const import DOMAIN
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice

STROBE = "/ISAPI/Event/triggers/notifications/channels/1/whiteLightAlarm"
TRIGGER = "/ISAPI/Event/triggers/notifications/whiteLightAlarm/trigger"
TRIGGER_PATH = TRIGGER + "?format=json"
LOW_PRIVILEGE = json.dumps(
    {"statusCode": 4, "statusString": "Invalid Operation", "subStatusCode": "lowPrivilege"}
)


def _with_strobe(device: FakeDevice, *, duration: int = 15) -> FakeDevice:
    device.documents.update(
        {
            f"{STROBE}/capabilities?format=json": json.dumps(
                {
                    "WhiteLightAlarmCap": {
                        "durationTime": {"@min": 1, "@max": 60},
                        "frequency": {"@opt": "high,medium,low,normallyOn"},
                    }
                }
            ),
            f"{STROBE}?format=json": json.dumps(
                {"WhiteLightAlarm": {"durationTime": duration, "frequency": "medium"}}
            ),
        }
    )
    return device


def _strobes(hass: HomeAssistant, entry) -> list[str]:
    return [
        item.entity_id
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.domain == "siren" and item.unique_id.endswith("_strobe")
    ]


def _triggers(device: FakeDevice) -> list[str]:
    return [
        json.loads(body)["whiteLightAlarmTrigger"]["triggerType"]
        for method, path, body in device.writes
        if method == "PUT" and path == TRIGGER_PATH
    ]


async def _set_up(hass: HomeAssistant, serve, device: FakeDevice):
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tear_down(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_strobe_starts_and_stops(hass: HomeAssistant, serve) -> None:
    device = _with_strobe(FakeDevice("camera_g3"))
    entry = await _set_up(hass, serve, device)

    (entity,) = _strobes(hass, entry)
    assert er.async_get(hass).async_get(entity).unique_id.endswith("_ch1_strobe")
    state = hass.states.get(entity)
    assert state.state == STATE_OFF
    assert state.attributes["supported_features"] == (
        SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF
    )

    await hass.services.async_call("siren", "turn_on", {"entity_id": entity}, blocking=True)
    assert hass.states.get(entity).state == STATE_ON
    await hass.services.async_call("siren", "turn_off", {"entity_id": entity}, blocking=True)
    assert hass.states.get(entity).state == STATE_OFF
    assert _triggers(device) == ["start", "stop"]
    await _tear_down(hass, entry)


async def test_strobe_goes_off_after_the_camera_duration(hass: HomeAssistant, serve) -> None:
    device = _with_strobe(FakeDevice("camera_g3"), duration=15)
    entry = await _set_up(hass, serve, device)
    (entity,) = _strobes(hass, entry)

    await hass.services.async_call("siren", "turn_on", {"entity_id": entity}, blocking=True)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == STATE_ON

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == STATE_OFF
    # The camera stopped the light by itself: nothing more is sent.
    assert _triggers(device) == ["start"]
    await _tear_down(hass, entry)


async def test_refused_strobe_reports_an_error(hass: HomeAssistant, serve) -> None:
    # Operator accounts are refused (lowPrivilege); only administrators may trigger the light.
    device = _with_strobe(FakeDevice("camera_g3"))
    device.responders[TRIGGER] = lambda method, body: web.Response(
        status=403, text=LOW_PRIVILEGE, content_type="application/json"
    )
    entry = await _set_up(hass, serve, device)
    (entity,) = _strobes(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("siren", "turn_on", {"entity_id": entity}, blocking=True)
    # The message names the missing right, not just a refused change.
    assert error.value.translation_key == "write_forbidden"
    assert hass.states.get(entity).state == STATE_OFF
    await _tear_down(hass, entry)


async def test_other_refusals_keep_the_general_message(hass: HomeAssistant, serve) -> None:
    device = _with_strobe(FakeDevice("camera_g3"))
    device.responders[TRIGGER] = lambda method, body: web.Response(
        status=400,
        text=json.dumps({"statusCode": 6, "subStatusCode": "badParameters"}),
        content_type="application/json",
    )
    entry = await _set_up(hass, serve, device)
    (entity,) = _strobes(hass, entry)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("siren", "turn_on", {"entity_id": entity}, blocking=True)
    assert error.value.translation_key == "write_failed"
    assert error.value.translation_placeholders == {"reason": "DeviceRejected"}
    await _tear_down(hass, entry)


async def test_no_strobe_without_strobe_settings(hass: HomeAssistant, serve) -> None:
    entry = await _set_up(hass, serve, FakeDevice("camera_g3"))
    assert _strobes(hass, entry) == []
    await _tear_down(hass, entry)


async def test_recorder_channel_without_camera_link_has_no_strobe(
    hass: HomeAssistant, serve
) -> None:
    # The recorder answers the strobe settings of its channel, but the trigger names no
    # channel: sent to the recorder it would not reach the camera.
    recorder = _with_strobe(FakeDevice("nvr"))
    entry = await _set_up(hass, serve, recorder)
    channel = entry.runtime_data.profile.channels["1"]
    assert "strobe_duration" in channel.image
    assert not channel.strobe_trigger
    assert _strobes(hass, entry) == []
    await _tear_down(hass, entry)


async def test_linked_camera_gets_the_strobe_trigger(hass: HomeAssistant, serve) -> None:
    recorder = FakeDevice("nvr")
    recorder_server = await serve(recorder)
    entry = device_entry(recorder_server, recorder)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, unique_id="testserial101")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    camera = _with_strobe(FakeDevice("camera_g3", password="camera-own-pass"))
    server = await serve(camera)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "device"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: server.host,
            CONF_PORT: server.port,
            "connection": "http",
            "verify_tls": True,
            CONF_USERNAME: camera.username,
            CONF_PASSWORD: camera.password,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "link_to_channel"}
    )
    assert result["reason"] == "linked_to_channel"
    await hass.async_block_till_done()  # the entry reloads with the new link

    (entity,) = _strobes(hass, entry)
    recorder.writes.clear()
    await hass.services.async_call("siren", "turn_on", {"entity_id": entity}, blocking=True)
    assert _triggers(camera) == ["start"]
    assert _triggers(recorder) == []
    await _tear_down(hass, entry)
