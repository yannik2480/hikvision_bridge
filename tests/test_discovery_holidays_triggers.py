"""DHCP discovery, schedule holidays, device triggers, restart action, codec sensors."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.components import automation
from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.const import CONF_HOST, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.hikvision_bridge.const import BUS_EVENT, DOMAIN
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice

HOLIDAYS = "/ISAPI/System/Holidays"
HOLIDAY_LIST = """<?xml version="1.0" encoding="UTF-8"?>
<HolidayList version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">
<holiday><id>1</id><enabled>false</enabled><holidayName>Christmas</holidayName>
<holidayMode>date</holidayMode><holidayDate><startDate>2026-12-24</startDate>
<endDate>2026-12-26</endDate></holidayDate></holiday>
<holiday><id>2</id><enabled>false</enabled><holidayName>Holiday2</holidayName>
<holidayMode>date</holidayMode><holidayDate><startDate>2026-01-01</startDate>
<endDate>2026-01-01</endDate></holidayDate></holiday>
</HolidayList>
"""


def _uid_entity(hass: HomeAssistant, entry, domain: str, suffix: str) -> er.RegistryEntry:
    for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if item.domain == domain and item.unique_id.endswith(suffix):
            return item
    raise AssertionError(f"no {domain} entity ending in {suffix}")


async def _set_up(hass: HomeAssistant, serve, device: FakeDevice):
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return server, entry


async def _tear_down(hass: HomeAssistant, entry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


# ------------------------------------------------------------------ holidays


async def test_holiday_switch_writes_only_its_holiday(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("nvr")
    device.documents[HOLIDAYS] = HOLIDAY_LIST
    _, entry = await _set_up(hass, serve, device)

    named = _uid_entity(hass, entry, "switch", "_device_holiday_1")
    unnamed = _uid_entity(hass, entry, "switch", "_device_holiday_2")
    # A recorder keeps up to 32 holidays; the ones it still calls HolidayN start disabled.
    assert named.disabled_by is None
    assert unnamed.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    state = hass.states.get(named.entity_id)
    assert state.state == STATE_OFF
    assert state.attributes["start"] == "2026-12-24"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": named.entity_id}, blocking=True
    )
    assert hass.states.get(named.entity_id).state == STATE_ON
    method, path, body = device.writes[-1]
    assert (method, path) == ("PUT", HOLIDAYS)
    assert body.count("<enabled>true</enabled>") == 1
    assert "<holidayName>Christmas</holidayName>" in body
    await _tear_down(hass, entry)


async def test_device_without_holidays_gets_no_holiday_switch(hass: HomeAssistant, serve) -> None:
    _, entry = await _set_up(hass, serve, FakeDevice("nvr"))
    uids = [
        i.unique_id for i in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    ]
    assert not any("_holiday_" in uid for uid in uids)
    await _tear_down(hass, entry)


# ------------------------------------------------------------ restart action


async def test_restart_device_restarts_the_recorder(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("nvr")
    _, entry = await _set_up(hass, serve, device)
    bridge = entry.runtime_data

    await hass.services.async_call(
        DOMAIN, "restart_device", {"device_id": bridge.device_ids[None]}, blocking=True
    )
    assert ("PUT", "/ISAPI/System/reboot") in [(m, p) for m, p, _ in device.writes]

    # A camera reached only through the recorder: restarting it would stop every channel.
    device.writes.clear()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "restart_device", {"device_id": bridge.device_ids["1"]}, blocking=True
        )
    assert not device.writes
    await _tear_down(hass, entry)


# --------------------------------------------------------- device triggers


async def test_device_triggers_follow_channel_detections(hass: HomeAssistant, serve) -> None:
    _, entry = await _set_up(hass, serve, FakeDevice("nvr"))
    bridge = entry.runtime_data
    channel_device = bridge.device_ids["1"]
    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, [channel_device]
    )
    ours = {t["type"] for t in triggers[channel_device] if t["domain"] == DOMAIN}
    assert {kind.value for kind in bridge.profile.channels["1"].kinds} >= ours
    assert "line_crossing" in ours

    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: {
                "trigger": {
                    "platform": "device",
                    "domain": DOMAIN,
                    "device_id": channel_device,
                    "type": "line_crossing",
                },
                "action": {"service": "test.automation"},
            }
        },
    )
    event = {"device_id": channel_device, "kind": "line_crossing", "state": "inactive"}
    hass.bus.async_fire(BUS_EVENT, event)  # the end of a detection does not trigger
    hass.bus.async_fire(BUS_EVENT, {**event, "kind": "motion", "state": "active"})
    hass.bus.async_fire(BUS_EVENT, {**event, "state": "active"})
    await hass.async_block_till_done()
    assert len(calls) == 1
    await _tear_down(hass, entry)


# --------------------------------------------------------- codec and still


async def test_codec_sensors_and_detection_picture_start_disabled(
    hass: HomeAssistant, serve
) -> None:
    _, entry = await _set_up(hass, serve, FakeDevice("nvr"))
    codec = _uid_entity(hass, entry, "sensor", "_ch1_stream_1_codec")
    assert codec.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert codec.entity_category == "diagnostic"
    picture = _uid_entity(hass, entry, "image", "_ch1_detection_picture")
    assert picture.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await _tear_down(hass, entry)


# ---------------------------------------------------------- DHCP discovery


def _dhcp(ip: str, mac: str = "c0517e123456") -> DhcpServiceInfo:
    return DhcpServiceInfo(ip=ip, hostname="ipc", macaddress=mac)


async def test_dhcp_discovery_prefills_the_address(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP}, data=_dhcp("192.0.2.40")
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "device"
    schema = result["data_schema"].schema
    host = next(key for key in schema if key == CONF_HOST)
    assert host.description["suggested_value"] == "192.0.2.40"


async def test_dhcp_known_device_follows_new_address(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("nvr")
    server = await serve(device)
    entry = device_entry(server, device, mac="02:00:00:00:01:01", host="192.0.2.10")

    entry.add_to_hass(hass)

    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_DHCP},
            data=_dhcp("192.0.2.11", "020000000101"),
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.0.2.11"
    reload.assert_called_once_with(entry.entry_id)

    # An address an entry already uses is not offered again.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP}, data=_dhcp("192.0.2.11")
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
