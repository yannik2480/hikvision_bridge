"""Shared entity base classes."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable

from aiohikvision.models.settings import SettingKind, SettingValue
from aiohikvision.services.settings import Setting as LibrarySetting, Settings
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .runtime import identity
from .runtime.bridge import DeviceBridge
from .runtime.channel_settings import ADDED, channel_sources
from .runtime.device_settings import DeviceSetting
from .runtime.faults import BridgeFault, write_error
from .runtime.profile import ImageCapability
from .runtime.refresh import StatusRefresher
from .runtime.router import signal_state


class BridgeEntity(Entity):
    """Entity bound to one device entry; never sets an entity_id."""

    _attr_has_entity_name = True
    # Entities that show or analyze the picture go unavailable while the channel has video loss;
    # settings, connection and recording state stay readable.
    _needs_video = False

    def __init__(self, bridge: DeviceBridge, channel_id: str | None, feature: str) -> None:
        self.bridge = bridge
        self.channel_id = channel_id
        self._attr_unique_id = identity.entity_uid(bridge.profile, channel_id, feature)
        self._attr_device_info = DeviceInfo(
            identifiers={identity.entity_device_identifier(bridge.profile, channel_id)}
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.channel_id is not None and not isinstance(self, CoordinatorEntity):
            # Follow polled video loss; polled entities already listen to the refresher.
            self.async_on_remove(
                self.bridge.refresher.async_add_listener(self.async_write_ha_state)
            )

    @property
    def video_lost(self) -> bool:
        data = self.bridge.refresher.data
        return data is not None and self.channel_id in data.no_video

    @property
    def available(self) -> bool:
        return super().available and not (self._needs_video and self.video_lost)


class PushEntity(BridgeEntity):
    """Entity driven by device notifications."""

    _attr_should_poll = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_state(self.bridge.entry.entry_id), self._on_state
            )
        )

    @callback
    def _on_state(self, _slot: object) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self.bridge.router.feeds_healthy() and super().available


# BridgeEntity first, so that its availability wraps the refresher's.
class PolledEntity(BridgeEntity, CoordinatorEntity[StatusRefresher]):
    """Entity backed by the status refresher."""

    def __init__(self, bridge: DeviceBridge, channel_id: str | None, feature: str) -> None:
        CoordinatorEntity.__init__(self, bridge.refresher)
        BridgeEntity.__init__(self, bridge, channel_id, feature)


class ImageSettingEntity(PolledEntity):
    """One image setting of a channel; adjustable only while the active mode contains it."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bridge: DeviceBridge, channel_id: str, capability: ImageCapability) -> None:
        super().__init__(bridge, channel_id, f"image_{capability.key}")
        self.capability = capability
        self._attr_translation_key = capability.key
        self._attr_entity_registry_enabled_default = capability.setting.enabled_default

    @property
    def current(self) -> SettingValue | None:
        return self.coordinator.data.image.get(self.channel_id, {}).get(self.capability.key)

    @property
    def available(self) -> bool:
        return super().available and self.current is not None

    async def async_write_value(self, value: str) -> None:
        await async_write_setting(self.bridge, self.channel_id, self.capability.key, value)


class DeviceSettingEntity(PolledEntity):
    """A setting of a stream, a door, a volume or the calls; starts disabled."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, bridge: DeviceBridge, setting: DeviceSetting) -> None:
        super().__init__(bridge, setting.channel_id, setting.feature)
        self.setting = setting
        self._attr_translation_key = setting.translation_key
        if setting.translation_key.endswith("_numbered"):
            self._attr_translation_placeholders = {"door": str(setting.number)}

    @property
    def current(self) -> SettingValue | None:
        return self.coordinator.data.settings.get((self.channel_id, self.setting.feature))

    @property
    def available(self) -> bool:
        return super().available and self.current is not None

    async def async_write_value(self, value: int | str) -> None:
        setting, current = self.setting, self.current
        route = self.bridge.setting_route(self.channel_id)
        if current is None or route is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="setting_inactive")
        link, remote = route
        resource = setting.resource(remote)
        written = LibrarySetting(setting.spec.key, resource, setting.capability).written(value)
        try:
            await setting.source.write(link, resource, setting.spec.key, current.field, written)
        except BridgeFault as err:
            raise write_error(err) from err
        self.coordinator.data.settings[(self.channel_id, setting.feature)] = SettingValue(
            current.field, written
        )
        self.async_write_ha_state()
        # A camera may limit one setting by another; read them again.
        self.coordinator.request_full()
        await self.coordinator.async_request_refresh()


async def async_write_setting(bridge: DeviceBridge, channel_id: str, key: str, value: str) -> None:
    """Write one adjustable setting of a channel and show the new value at once."""
    refresher = bridge.refresher
    current = refresher.data.image.get(channel_id, {}).get(key)
    if current is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="setting_inactive")
    link, remote = bridge.route(channel_id)
    try:
        capability = bridge.profile.channels[channel_id].image[key]
        setting = LibrarySetting(key, remote, capability.library)
        source = setting.spec.source
        if channel_sources()[source].direct_only and not bridge.reaches_camera(channel_id):
            # The camera's connection is down; the recorder's setting of that id is another one.
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="setting_inactive")
        written: bool | int | str = value
        if setting.spec.kind is SettingKind.NUMBER:
            written = int(value)
        elif setting.spec.kind is SettingKind.SWITCH:
            written = value.lower() == "true"
        if source in ADDED:
            await ADDED[source].write(link, remote, key, current.field, setting.written(written))
        else:
            await Settings(link).write(setting, written, current=current)
    except BridgeFault as err:
        raise write_error(err) from err
    values = dict(refresher.data.image.get(channel_id, {}))
    values[key] = SettingValue(current.field, value)
    refresher.data.image[channel_id] = values
    # Settings that follow this one (the park action number) show the change at once.
    refresher.async_update_listeners()
    # Other settings depend on modes (e.g. light brightness); read them all again.
    refresher.request_full()
    await refresher.async_request_refresh()


def add_entities(
    bridge: DeviceBridge,
    async_add_entities: AddConfigEntryEntitiesCallback,
    entities: Iterable[BridgeEntity],
) -> None:
    """Add entities under the sub-entry their device belongs to (direct camera links)."""
    groups: dict[str | None, list[BridgeEntity]] = defaultdict(list)
    for entity in entities:
        groups[bridge.subentry_of(entity.channel_id)].append(entity)
    for subentry_id, group in groups.items():
        async_add_entities(group, config_subentry_id=subentry_id)


@callback
def drop_entities(
    hass: HomeAssistant,
    bridge: DeviceBridge,
    platform: str,
    features: Iterable[tuple[str | None, str]],
) -> None:
    """Remove entities of features a channel turned out not to have (channel, feature)."""
    registry = er.async_get(hass)
    for channel_id, feature in features:
        uid = identity.entity_uid(bridge.profile, channel_id, feature)
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, uid):
            registry.async_remove(entity_id)


def image_entities[T](
    bridge: DeviceBridge,
    platform: str,
    factory: Callable[[DeviceBridge, str, ImageCapability], T],
) -> list[T]:
    return [
        factory(bridge, channel.channel_id, capability)
        for channel in bridge.profile.channels.values()
        for capability in channel.image.values()
        if capability.setting.platform == platform
    ]
