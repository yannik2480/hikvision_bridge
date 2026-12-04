"""Device registry fields without dict access on DeviceInfo (#102).

HA 2026.12 turned ``DeviceInfo`` into a dataclass and warns when an integration sets, reads or
unpacks its keys like a dict. The registry gets plain dicts, entities get a finished DeviceInfo.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hikvision_bridge.const import DOMAIN
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice
from tests.test_cloud import FETCH, _cloud_entry, _devices


class _FrozenDeviceInfo(dict):
    """Stands in for the dataclass: building it is fine, writing a key afterwards is not."""

    def __setitem__(self, key, value) -> None:
        raise AssertionError(f"DeviceInfo[{key!r}] set after construction")


async def test_recorder_devices_carry_mac_serial_and_parent(hass: HomeAssistant, serve) -> None:
    device = FakeDevice("nvr")
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    devices = dr.async_get(hass)
    main = devices.async_get_device_by_identifier((DOMAIN, "testserial101"), entry.entry_id)
    assert main is not None
    assert (dr.CONNECTION_NETWORK_MAC, "02:00:00:00:01:01") in main.connections
    assert main.manufacturer == "Hikvision"
    assert server.host in (main.configuration_url or "")
    channels = [
        d for d in dr.async_entries_for_config_entry(devices, entry.entry_id) if d.via_device_id
    ]
    assert channels
    assert all(d.via_device_id == main.id and d.manufacturer == "Hikvision" for d in channels)


async def test_cloud_device_info_is_built_in_one_go(hass: HomeAssistant) -> None:
    local = MockConfigEntry(
        domain=DOMAIN, data={}, title="local", disabled_by=ConfigEntryDisabler.USER
    )
    local.add_to_hass(hass)
    parent = dr.async_get(hass).async_get_or_create(
        config_entry_id=local.entry_id,
        identifiers={(DOMAIN, "ds0000testx0020260101aawrq00000001xyz")},
        name="Garage NVR",
    )
    entry = _cloud_entry()
    entry.add_to_hass(hass)
    with (
        patch(FETCH, AsyncMock(return_value=_devices())),
        patch("custom_components.hikvision_bridge.cloud_entry.DeviceInfo", _FrozenDeviceInfo),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    registry = dr.async_get(hass)
    via = {registry.async_get(e.device_id).via_device_id for e in entities}
    # The recorder found locally is the parent; the intercom without a local twin has none.
    assert via == {parent.id, None}
    assert await hass.config_entries.async_unload(entry.entry_id)
