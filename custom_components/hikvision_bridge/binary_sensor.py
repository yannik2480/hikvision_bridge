"""Binary sensors: detections, alarm inputs, channel connectivity, event connection."""

from __future__ import annotations

from aiohikvision.parsers.vocabulary import Kind
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_ENTRY_KIND, KIND_CLOUD, OPT_DOOR_CONTACT_INVERTED, OPT_TARGET_SENSORS
from .entity import PolledEntity, PushEntity, add_entities, drop_entities
from .runtime import door_contacts
from .runtime.bridge import MAIN_FEED, DeviceBridge
from .runtime.profile import IoPort
from .runtime.router import DEVICE_SCOPE, signal_state

PARALLEL_UPDATES = 0

_CHANNEL_KINDS: dict[Kind, BinarySensorDeviceClass | None] = {
    Kind.MOTION: BinarySensorDeviceClass.MOTION,
    Kind.INTRUSION: BinarySensorDeviceClass.MOTION,
    Kind.LINE_CROSSING: BinarySensorDeviceClass.MOTION,
    Kind.REGION_ENTRANCE: BinarySensorDeviceClass.MOTION,
    Kind.REGION_EXITING: BinarySensorDeviceClass.MOTION,
    Kind.PIR: BinarySensorDeviceClass.MOTION,
    Kind.TAMPER: BinarySensorDeviceClass.TAMPER,
    Kind.VIDEO_LOSS: BinarySensorDeviceClass.PROBLEM,
    Kind.SCENE_CHANGE: BinarySensorDeviceClass.TAMPER,
    Kind.DEFOCUS: BinarySensorDeviceClass.PROBLEM,
    Kind.AUDIO_EXCEPTION: BinarySensorDeviceClass.SOUND,
}
_TARGETS = ("human", "vehicle")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.data.get(CONF_ENTRY_KIND) == KIND_CLOUD:
        from .cloud_entry import async_setup_cloud_binary_sensors  # noqa: PLC0415

        await async_setup_cloud_binary_sensors(hass, entry, async_add_entities)
        return
    bridge: DeviceBridge = entry.runtime_data
    profile = bridge.profile
    events = bridge.receives_events
    entities: list[BinarySensorEntity] = []
    for channel in profile.channels.values():
        if events:
            for kind in sorted(channel.kinds & _CHANNEL_KINDS.keys()):
                entities.append(DetectionSensor(bridge, channel.channel_id, kind))
            if entry.options.get(OPT_TARGET_SENSORS) and channel.kinds & {
                Kind.INTRUSION,
                Kind.LINE_CROSSING,
                Kind.REGION_ENTRANCE,
                Kind.REGION_EXITING,
                Kind.MOTION,
            }:
                entities.extend(TargetSensor(bridge, channel.channel_id, t) for t in _TARGETS)
        if profile.shape.records:
            entities.append(ChannelOnlineSensor(bridge, channel.channel_id))
        if profile.recording:
            entities.append(RecordingSensor(bridge, channel.channel_id))
    entities.extend(AlarmInputSensor(bridge, port) for port in profile.inputs.values())
    if profile.storage:
        entities.append(StorageProblemSensor(bridge))
    if events and any(trigger.kind == Kind.ILLEGAL_ACCESS for trigger in profile.triggers):
        entities.append(IllegalLoginSensor(bridge))
    if profile.cloud is not None:
        entities.append(StreamEncryptionSensor(bridge))
    if profile.intercom and profile.intercom.has_call_status:
        entities.append(DoorbellRingingSensor(bridge))
    entities.extend(
        DoorContactSensor(bridge, door_no, numbered=len(profile.door_contacts) > 1)
        for door_no in profile.door_contacts
    )
    if events:
        entities.append(EventLinkSensor(bridge))
    add_entities(bridge, async_add_entities, entities)
    # Inputs of a door station that serves no state for them, made by earlier versions (#109).
    drop_entities(
        hass,
        bridge,
        "binary_sensor",
        [
            (port.channel_id, f"input_{port.port_id}")
            for port in profile.silent_ports
            if not port.output
        ],
    )
    if not events:
        # Left over from versions that created them before finding the stream missing.
        drop_entities(
            hass,
            bridge,
            "binary_sensor",
            [
                *(
                    (channel.channel_id, feature)
                    for channel in profile.channels.values()
                    for feature in (
                        *(f"event_{kind.value}" for kind in _CHANNEL_KINDS),
                        *(f"target_{target}" for target in _TARGETS),
                    )
                ),
                (None, "illegal_login"),
                (None, "event_link"),
            ],
        )


class DetectionSensor(PushEntity, BinarySensorEntity):
    def __init__(self, bridge: DeviceBridge, channel_id: str, kind: Kind) -> None:
        super().__init__(bridge, channel_id, f"event_{kind.value}")
        self._kind = kind
        self._attr_translation_key = kind.value
        self._attr_device_class = _CHANNEL_KINDS[kind]
        if kind in (Kind.DEFOCUS, Kind.AUDIO_EXCEPTION, Kind.SCENE_CHANGE):
            self._attr_entity_registry_enabled_default = False
        self._needs_video = kind not in (Kind.VIDEO_LOSS, Kind.AUDIO_EXCEPTION, Kind.PIR)

    @property
    def is_on(self) -> bool:
        if self._kind == Kind.VIDEO_LOSS and self.video_lost:
            return True
        return self.bridge.router.is_active(self.channel_id, self._kind.value)


class TargetSensor(PushEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY
    _needs_video = True

    def __init__(self, bridge: DeviceBridge, channel_id: str, target: str) -> None:
        super().__init__(bridge, channel_id, f"target_{target}")
        self._target = target
        self._attr_translation_key = f"target_{target}"

    @property
    def is_on(self) -> bool:
        return self.bridge.router.is_active(self.channel_id, f"target:{self._target}")


class AlarmInputSensor(PolledEntity, BinarySensorEntity):
    """Polled state, sped up by push notifications."""

    _attr_translation_key = "alarm_input"

    def __init__(self, bridge: DeviceBridge, port: IoPort) -> None:
        super().__init__(bridge, port.channel_id, f"input_{port.port_id}")
        self._port = port
        self._attr_translation_placeholders = {"port": port.name or port.port_id}

    @property
    def is_on(self) -> bool | None:
        if self.bridge.router.is_active(DEVICE_SCOPE, f"io:{self._port.port_id}"):
            return True
        return self.coordinator.data.inputs.get(self._port.port_id)


class ChannelOnlineSensor(PolledEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "channel_online"

    def __init__(self, bridge: DeviceBridge, channel_id: str) -> None:
        super().__init__(bridge, channel_id, "online")

    @property
    def is_on(self) -> bool | None:
        online = self.coordinator.data.channels_online.get(self.channel_id)
        if online is None:
            return self.bridge.profile.channels[self.channel_id].online
        return online


class StorageProblemSensor(PolledEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "storage_problem"

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "storage_problem")

    @property
    def is_on(self) -> bool:
        if self.bridge.router.is_active(DEVICE_SCOPE, Kind.STORAGE.value):
            return True
        return not all(unit.healthy for unit in self.coordinator.data.storage)


class IllegalLoginSensor(PushEntity, BinarySensorEntity):
    """On for the hold time after the device reports an illegal (failed) login."""

    _attr_device_class = BinarySensorDeviceClass.SAFETY
    _attr_translation_key = "illegal_login"

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "illegal_login")

    @property
    def is_on(self) -> bool:
        return self.bridge.router.is_active(DEVICE_SCOPE, Kind.ILLEGAL_ACCESS.value)


class StreamEncryptionSensor(PolledEntity, BinarySensorEntity):
    """On while Hik-Connect stream encryption keeps Home Assistant from playing the video."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "stream_encryption"

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "stream_encryption")

    @property
    def is_on(self) -> bool | None:
        cloud = self.bridge.profile.cloud
        return cloud.stream_encrypted if cloud else False


class EventLinkSensor(PushEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "event_link"

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "event_link")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.bridge.router.feed_connected(MAIN_FEED) or self.bridge.router.feed_connected(
            "webhook"
        )


class RecordingSensor(PolledEntity, BinarySensorEntity):
    """Whether the recorder is writing this channel to disk right now."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "recording"

    def __init__(self, bridge: DeviceBridge, channel_id: str) -> None:
        super().__init__(bridge, channel_id, "recording")

    @property
    def available(self) -> bool:
        return super().available and self.channel_id in self.coordinator.data.recording

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.recording.get(self.channel_id)


class DoorContactSensor(PolledEntity, BinarySensorEntity):
    """Whether a door of a door station stands open, from its door contact (#105)."""

    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, bridge: DeviceBridge, door_no: int, *, numbered: bool) -> None:
        super().__init__(bridge, None, f"door_contact_{door_no}")
        self._door_no = door_no
        if numbered:
            self._attr_translation_key = "door_contact_numbered"
            self._attr_translation_placeholders = {"door": str(door_no)}
        else:
            self._attr_translation_key = "door_contact"

    @property
    def is_on(self) -> bool | None:
        inverted = bool(self.bridge.entry.options.get(OPT_DOOR_CONTACT_INVERTED, False))
        return door_contacts.is_open(self.coordinator.data.door_contacts, self._door_no, inverted)


class DoorbellRingingSensor(PolledEntity, BinarySensorEntity):
    """On while the doorbell is ringing (polled or pushed)."""

    _attr_translation_key = "doorbell_ringing"

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "doorbell_ringing")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_state(self.bridge.entry.entry_id), self._on_push
            )
        )

    @callback
    def _on_push(self, slot: object) -> None:
        if slot == (DEVICE_SCOPE, Kind.DOORBELL.value):
            self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        if self.bridge.router.is_active(DEVICE_SCOPE, Kind.DOORBELL.value):
            return True
        return self.coordinator.data is not None and self.coordinator.data.call_status == "ringing"
