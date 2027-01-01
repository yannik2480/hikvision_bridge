"""Numbers: image setting levels per channel (brightness, light intensity, WDR level, ...)."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfDataRate, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import (
    DeviceSettingEntity,
    ImageSettingEntity,
    add_entities,
    drop_entities,
    image_entities,
)
from .runtime.bridge import DeviceBridge
from .runtime.device_settings import DeviceSetting
from .runtime.profile import ImageCapability

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    bridge: DeviceBridge = entry.runtime_data
    add_entities(bridge, async_add_entities, image_entities(bridge, "number", ImageNumber))
    add_entities(
        bridge,
        async_add_entities,
        [DeviceNumber(bridge, s) for s in bridge.profile.settings if s.platform == "number"],
    )
    # The park action number of earlier versions; it is a select now.
    drop_entities(
        hass,
        bridge,
        "number",
        ((channel_id, "image_park_action_number") for channel_id in bridge.profile.channels),
    )


class DeviceNumber(DeviceSettingEntity, NumberEntity):
    """Bitrate of a stream, open time of a door, a volume or a call time."""

    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, bridge: DeviceBridge, setting: DeviceSetting) -> None:
        super().__init__(bridge, setting)
        self._attr_native_min_value = setting.capability.minimum or 0
        self._attr_native_max_value = setting.capability.maximum or 100
        if setting.spec.seconds:
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
        elif setting.spec.key == "max_bitrate":
            self._attr_device_class = NumberDeviceClass.DATA_RATE
            self._attr_native_unit_of_measurement = UnitOfDataRate.KILOBITS_PER_SECOND
        else:
            self._attr_mode = NumberMode.SLIDER

    @property
    def native_value(self) -> float | None:
        try:
            return float(self.current.value) if self.current else None
        except ValueError:
            return None

    async def async_set_native_value(self, value: float) -> None:
        await self.async_write_value(round(value))


class ImageNumber(ImageSettingEntity, NumberEntity):
    _attr_mode = NumberMode.SLIDER

    def __init__(self, bridge: DeviceBridge, channel_id: str, capability: ImageCapability) -> None:
        super().__init__(bridge, channel_id, capability)
        self._attr_native_min_value = capability.minimum or 0
        self._attr_native_max_value = capability.maximum or 100
        self._attr_native_step = capability.step
        if capability.setting.seconds:
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
            self._attr_mode = NumberMode.BOX
        elif (capability.minimum, capability.maximum) == (0, 100):
            self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> float | None:
        current = self.current
        if current is None:
            return None
        try:
            return float(current.value)
        except ValueError:
            return None

    async def async_set_native_value(self, value: float) -> None:
        # Home Assistant checks the range of an action's value, not its step.
        low, step = self._attr_native_min_value, self._attr_native_step
        level = low + round((value - low) / step) * step
        if level > self._attr_native_max_value:
            level -= step
        await self.async_write_value(str(round(level)))
