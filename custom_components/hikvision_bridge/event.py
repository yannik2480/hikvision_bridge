"""Event entities: one per channel, firing on every smart detection trigger."""

from __future__ import annotations

from aiohikvision.parsers.vocabulary import SMART, Kind
from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_ENTRY_KIND, KIND_CLOUD
from .entity import BridgeEntity, add_entities, drop_entities
from .runtime import access
from .runtime.bridge import DeviceBridge
from .runtime.router import DEVICE_SCOPE, Hit, signal_trigger

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.data.get(CONF_ENTRY_KIND) == KIND_CLOUD:
        from .cloud_entry import async_setup_cloud_events  # noqa: PLC0415

        await async_setup_cloud_events(hass, entry, async_add_entities)
        return
    bridge: DeviceBridge = entry.runtime_data
    channels = bridge.profile.channels.values()
    entities: list[EventEntity] = [
        DetectionEvents(bridge, channel.channel_id, sorted(channel.kinds & SMART))
        for channel in channels
        if channel.kinds & SMART and bridge.receives_events
    ]
    if bridge.profile.intercom and bridge.profile.intercom.has_call_status:
        entities.append(DoorbellEvent(bridge))
    if bridge.profile.intercom is not None:
        entities.append(AccessEvent(bridge))
    add_entities(bridge, async_add_entities, entities)
    if not bridge.receives_events:
        stale = ((channel.channel_id, "detection_events") for channel in channels)
        drop_entities(hass, bridge, "event", stale)


class DetectionEvents(BridgeEntity, EventEntity):
    _attr_translation_key = "detection"
    _attr_device_class = EventDeviceClass.MOTION
    _attr_should_poll = False
    _needs_video = True

    def __init__(self, bridge: DeviceBridge, channel_id: str, kinds: list[Kind]) -> None:
        super().__init__(bridge, channel_id, "detection_events")
        self._attr_event_types = [kind.value for kind in kinds]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )

    @callback
    def _on_hit(self, hit: Hit) -> None:
        if hit.channel != self.channel_id or hit.kind.value not in self.event_types:
            return
        attributes = {
            "targets": list(hit.frame.targets),
            "region": hit.frame.region_id,
            "raw_type": hit.frame.raw_type,
        }
        if hit.frame.plate is not None:
            attributes |= hit.frame.plate.as_dict()
        self._trigger_event(hit.kind.value, attributes)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self.bridge.router.feeds_healthy() and super().available


class DoorbellEvent(BridgeEntity, EventEntity):
    _attr_translation_key = "doorbell"
    _attr_device_class = EventDeviceClass.DOORBELL
    _attr_event_types = ["ring"]
    _attr_should_poll = False

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "doorbell")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )
        # Availability follows the polling.
        self.async_on_remove(self.bridge.refresher.async_add_listener(self.async_write_ha_state))

    @callback
    def _on_hit(self, hit: Hit) -> None:
        if hit.kind == Kind.DOORBELL:
            self._trigger_event("ring", {"raw_type": hit.frame.raw_type})
            self.async_write_ha_state()

    @property
    def available(self) -> bool:
        # The ring comes from the call status polling, the event stream only adds to it.
        return self.bridge.refresher.last_update_success


class AccessEvent(BridgeEntity, EventEntity):
    """Access and tamper entries of a door station, from its event stream and access log."""

    _attr_translation_key = "access_events"
    _attr_event_types = ["access"]
    _attr_should_poll = False

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, "access_events")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )

    @callback
    def _on_hit(self, hit: Hit) -> None:
        # The doorbell has its own entity; other device events stay on the bus.
        if hit.channel != DEVICE_SCOPE or hit.kind not in (Kind.OTHER, Kind.TAMPER):
            return
        self._trigger_event(
            "access",
            {"kind": hit.kind.value, "raw_type": hit.frame.raw_type, **access.details(hit.frame)},
        )
        self.async_write_ha_state()
