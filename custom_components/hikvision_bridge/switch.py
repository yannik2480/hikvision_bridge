"""Switches: detections per channel, alarm outputs, input arming, holidays and held doors."""

from __future__ import annotations

import re
from typing import Any

from aiohikvision.isapi.wire.scrub import scrubbed_logger
from aiohikvision.models.detections import Detection
from aiohikvision.models.io import Port, PortKind
from aiohikvision.models.system import Holiday
from aiohikvision.parsers.vocabulary import Kind
from aiohikvision.services.detections import Detections
from aiohikvision.services.intercom.access_log import DoorMode
from aiohikvision.services.intercom.door_mode import hold_door_open
from aiohikvision.services.io import IO
from aiohikvision.services.privacy import Privacy
from aiohikvision.services.system import System
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import (
    ImageSettingEntity,
    PolledEntity,
    add_entities,
    drop_entities,
    image_entities,
)
from .runtime.bridge import DeviceBridge
from .runtime.faults import BridgeFault, write_error
from .runtime.profile import IoPort

_LOGGER = scrubbed_logger(__name__)

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    bridge: DeviceBridge = entry.runtime_data
    entities: list[SwitchEntity] = [
        DetectionSwitch(bridge, channel.channel_id, kind)
        for channel in bridge.profile.channels.values()
        for kind in sorted(channel.switchable)
    ]
    entities.extend(
        PrivacyMaskSwitch(bridge, channel.channel_id)
        for channel in bridge.profile.channels.values()
        if channel.privacy_mask
    )
    entities.extend(AlarmOutputSwitch(bridge, port) for port in bridge.profile.outputs.values())
    entities.extend(image_entities(bridge, "switch", ImageSwitch))
    profile = bridge.profile
    entities.extend(
        InputArmSwitch(bridge, None, port_id, profile.inputs[port_id].name)
        for port_id in profile.armable_inputs
    )
    entities.extend(
        InputArmSwitch(bridge, channel.channel_id, port_id, None)
        for channel in profile.channels.values()
        for port_id in channel.armable_inputs
    )
    entities.extend(HolidaySwitch(bridge, holiday) for holiday in profile.holidays)
    entities.extend(HoldDoorSwitch(bridge, door_no) for door_no in profile.hold_doors)
    add_entities(bridge, async_add_entities, entities)
    # Lock relays of a door station listed as outputs by earlier versions (#109).
    drop_entities(
        hass,
        bridge,
        "switch",
        [
            (port.channel_id, f"output_{port.port_id}")
            for port in profile.silent_ports
            if port.output
        ],
    )


def _default_holiday_name(name: str | None) -> bool:
    """Whether a holiday still carries the name the device gave it (``Holiday1``…)."""
    return not name or bool(re.fullmatch(r"holiday\s*\d*", name.strip(), flags=re.IGNORECASE))


class PrivacyMaskSwitch(PolledEntity, SwitchEntity):
    """Hides or shows the areas masked on the camera; the areas themselves are set up there."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "privacy_mask"

    def __init__(self, bridge: DeviceBridge, channel_id: str) -> None:
        super().__init__(bridge, channel_id, "switch_privacy_mask")

    @property
    def _state(self) -> Any | None:
        return self.coordinator.data.privacy.get(self.channel_id)

    @property
    def available(self) -> bool:
        return super().available and self._state is not None

    @property
    def is_on(self) -> bool | None:
        state = self._state
        return state.enabled if state else None

    async def _apply(self, on: bool) -> None:
        try:
            # The device the mask was found on at discovery, also for channels reached directly.
            state = await Privacy(self.bridge.link).switch(int(self.channel_id), on=on)
        except BridgeFault as err:
            raise write_error(err) from err
        self.coordinator.data.privacy[self.channel_id] = state
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)


class DetectionSwitch(PolledEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bridge: DeviceBridge, channel_id: str, kind: Kind) -> None:
        super().__init__(bridge, channel_id, f"switch_{kind.value}")
        self._kind = kind
        self._attr_translation_key = f"{kind.value}_detection"

    @property
    def _state(self) -> Any | None:
        return self.coordinator.data.detections.get((self.channel_id, self._kind))

    @property
    def available(self) -> bool:
        return super().available and self._state is not None

    @property
    def is_on(self) -> bool | None:
        state = self._state
        return state.enabled if state else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        state = self._state
        if state is None or state.area_defined is None:
            return None
        return {"area_defined": state.area_defined}

    async def _apply(self, on: bool) -> None:
        link, remote = self.bridge.detection_route(self.channel_id, self._kind)
        try:
            await Detections(link).switch(Detection(self._kind.value), int(remote), on=on)
            state = await Detections(link).read(Detection(self._kind.value), int(remote))
            if state is None:
                # The change could not be read back: told like a write that did not take.
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="write_failed",
                    translation_placeholders={"reason": "VerifyMismatch"},
                )
        except BridgeFault as err:
            raise write_error(err) from err
        self.coordinator.data.detections[(self.channel_id, self._kind)] = state
        self.async_write_ha_state()
        self.bridge.refresher.request_full()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)


class AlarmOutputSwitch(PolledEntity, SwitchEntity):
    _attr_translation_key = "alarm_output"

    def __init__(self, bridge: DeviceBridge, port: IoPort) -> None:
        super().__init__(bridge, port.channel_id, f"output_{port.port_id}")
        self._port = port
        self._attr_translation_placeholders = {"port": port.name or port.port_id}

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.outputs.get(self._port.port_id)

    async def _apply(self, on: bool) -> None:
        try:
            link = self.bridge.link
            port = Port(
                PortKind.OUTPUT,
                int(self._port.port_id),
                self._port.name,
                self._port.proxied,
                self._port.channel_id,
            )
            if self._port.proxied and self._port.channel_id:
                link = self.bridge.route(self._port.channel_id)[0]
            await IO(link).switch(port, on=on)
        except BridgeFault as err:
            raise write_error(err) from err
        self.coordinator.data.outputs[self._port.port_id] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)


class ImageSwitch(ImageSettingEntity, SwitchEntity):
    """An image function that is on or off (BLC, HLC, flip, stabilisation, ...)."""

    @property
    def is_on(self) -> bool | None:
        current = self.current
        return current.value.lower() == "true" if current else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_write_value("true")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_write_value("false")


class HolidaySwitch(PolledEntity, SwitchEntity):
    """A holiday of the device's schedules: while on, its days follow the holiday plan.

    Holidays the device still lists under its own name and that are off start disabled:
    a recorder keeps up to 32 of them, mostly unused.
    """

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bridge: DeviceBridge, holiday: Holiday) -> None:
        super().__init__(bridge, None, f"holiday_{holiday.id}")
        self._holiday_id = holiday.id
        unnamed = _default_holiday_name(holiday.name)
        if unnamed:
            self._attr_translation_key = "holiday_numbered"
            self._attr_translation_placeholders = {"number": str(holiday.id)}
        else:
            self._attr_translation_key = "holiday"
            self._attr_translation_placeholders = {"name": str(holiday.name).strip()}
        self._attr_entity_registry_enabled_default = holiday.enabled or not unnamed
        self._dates = {
            "start": holiday.start.isoformat() if holiday.start else None,
            "end": holiday.end.isoformat() if holiday.end else None,
        }

    @property
    def available(self) -> bool:
        return super().available and self._holiday_id in self.coordinator.data.holidays

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.holidays.get(self._holiday_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._dates

    async def _apply(self, on: bool) -> None:
        try:
            await System(self.bridge.link).set_holiday(self._holiday_id, enabled=on)
        except BridgeFault as err:
            raise write_error(err) from err
        self.coordinator.data.holidays[self._holiday_id] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)


class HoldDoorSwitch(PolledEntity, SwitchEntity):
    """Holds a door of a door station open: unlocked until it is switched off again.

    Starts disabled, and is a configuration entity so that switching a whole area or a voice
    assistant does not unlock the door by accident.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, bridge: DeviceBridge, door_no: int) -> None:
        super().__init__(bridge, None, f"hold_door_{door_no}")
        self._door_no = door_no
        if bridge.profile.intercom and len(bridge.profile.intercom.doors) > 1:
            self._attr_translation_key = "hold_door_numbered"
            self._attr_translation_placeholders = {"door": str(door_no)}
        else:
            self._attr_translation_key = "hold_door"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.bridge.followed_doors.add(self._door_no)
        self.async_on_remove(lambda: self.bridge.followed_doors.discard(self._door_no))

    @property
    def is_on(self) -> bool | None:
        mode = self.coordinator.data.door_modes.get(self._door_no)
        return None if mode is None else mode is DoorMode.ALWAYS_OPEN

    async def _apply(self, held: bool) -> None:
        try:
            await hold_door_open(self.bridge.link, self._door_no, held=held)
        except BridgeFault as err:
            raise write_error(err) from err
        try:
            # Show what the door does, not what was asked of it; the poll follows a late change.
            await self.bridge.async_read_doors()
        except BridgeFault as err:
            _LOGGER.debug("Door mode not read back: %s", type(err).__name__)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)


class InputArmSwitch(PolledEntity, SwitchEntity):
    """Whether an alarm input is armed, i.e. raises alarms at all."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "input_armed"

    def __init__(
        self, bridge: DeviceBridge, owner: str | None, port_id: str, name: str | None
    ) -> None:
        # ``owner`` is the channel whose camera has the input; None for the entry's device.
        port = bridge.profile.inputs.get(port_id) if owner is None else None
        channel_id = port.channel_id if port else owner
        feature = f"armed_{port_id}" if owner is None else f"camera_armed_{port_id}"
        super().__init__(bridge, channel_id, feature)
        self._key = (owner, port_id)
        self._port_id = port_id
        self._attr_translation_placeholders = {"port": name or port_id}

    @property
    def available(self) -> bool:
        return super().available and self._key in self.coordinator.data.armed

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.armed.get(self._key)

    async def _apply(self, on: bool) -> None:
        owner = self._key[0]
        link = self.bridge.link if owner is None else self.bridge.route(owner)[0]
        if owner is not None and link is self.bridge.link:
            # The camera connection is down; the recorder's input of that id is another input.
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="setting_inactive")
        try:
            port = Port(PortKind.INPUT, int(self._port_id))
            await IO(link).arm(port, on=on)
            armed = await IO(link).armed()
        except BridgeFault as err:
            raise write_error(err) from err
        if (armed or {}).get(self._port_id) is not on:
            # Read back as before 0.2: a device that keeps its value has not taken the change.
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"reason": "VerifyMismatch"},
            )
        self.coordinator.data.armed[self._key] = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)
