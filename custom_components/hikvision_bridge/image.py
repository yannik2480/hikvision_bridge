"""Image entities: plate pictures of ANPR cameras, and the pictures of the last detection."""

from __future__ import annotations

import asyncio

from aiohikvision.isapi.wire.scrub import scrubbed_logger
from aiohikvision.parsers.vocabulary import Kind
from homeassistant.components.camera import async_get_image
from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import BridgeEntity, add_entities, drop_entities
from .runtime import identity, pictures
from .runtime.bridge import DeviceBridge
from .runtime.playback import SOURCE_AUTO, pick_source
from .runtime.router import Hit, signal_trigger

_LOGGER = scrubbed_logger(__name__)
PARALLEL_UPDATES = 0

# Detections that something in the picture caused; plates bring their own pictures.
PICTURE_KINDS = frozenset(
    {
        Kind.MOTION,
        Kind.PIR,
        Kind.INTRUSION,
        Kind.LINE_CROSSING,
        Kind.REGION_ENTRANCE,
        Kind.REGION_EXITING,
        Kind.FACE,
        Kind.TAMPER,
        Kind.SCENE_CHANGE,
        Kind.DEFOCUS,
    }
)
# Camera entities a detection still is taken from, best first (main, then sub stream).
STILL_SOURCES = ("stream_1", "stream_2")
# Seconds to wait before each look for the picture the recorder keeps of a detection: first until
# the camera's own picture can be there (``pictures.NEAR``), last past ``pictures.AFTER``.
STORED_WAITS = (8, 10, 15)
# Say least about what was seen; a detection of another kind is the better one to show.
VAGUE_KINDS = frozenset({Kind.MOTION, Kind.PIR})


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    bridge: DeviceBridge = entry.runtime_data
    channels = bridge.profile.channels.values()
    entities: list[ImageEntity] = [
        PlatePicture(hass, bridge, channel.channel_id, slot)
        for channel in channels
        if Kind.ANPR in channel.kinds
        for slot in ("scene", "plate")
    ]
    if bridge.receives_events:
        entities.extend(
            DetectionPicture(hass, bridge, channel.channel_id)
            for channel in channels
            if channel.kinds & PICTURE_KINDS
        )
        entities.extend(
            StoredPicture(hass, bridge, channel.channel_id)
            for channel in channels
            if channel.kinds & PICTURE_KINDS
            and pick_source(bridge, channel.channel_id, SOURCE_AUTO)
        )
    add_entities(bridge, async_add_entities, entities)
    if not bridge.receives_events:
        stale = (
            (channel.channel_id, feature)
            for channel in channels
            for feature in ("detection_picture", "stored_picture")
        )
        drop_entities(hass, bridge, "image", stale)


class PlatePicture(BridgeEntity, ImageEntity):
    """Last vehicle (scene) or plate close-up picture of a plate notification."""

    _attr_should_poll = False
    _attr_content_type = "image/jpeg"

    def __init__(
        self, hass: HomeAssistant, bridge: DeviceBridge, channel_id: str, slot: str
    ) -> None:
        ImageEntity.__init__(self, hass)
        BridgeEntity.__init__(self, bridge, channel_id, f"anpr_{slot}_picture")
        self._slot = slot
        self._attr_translation_key = f"anpr_{slot}_picture"
        # The close-up is a crop of the scene picture; most automations want the scene.
        self._attr_entity_registry_enabled_default = slot == "scene"
        self._picture: bytes | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )

    @callback
    def _on_hit(self, hit: Hit) -> None:
        if hit.channel != self.channel_id or hit.kind is not Kind.ANPR:
            return
        picture = hit.frame.pictures.get(self._slot)  # an unnamed picture counts as scene
        if picture is None:
            return
        self._picture = picture
        self._attr_image_last_updated = hit.frame.received
        self.async_write_ha_state()

    async def async_image(self) -> bytes | None:
        return self._picture


class DetectionPicture(BridgeEntity, ImageEntity):
    """A still of the channel, taken from its camera entity when a detection starts.

    Off by default: every detection then costs one snapshot request to the device. While a
    still is being fetched, further detections of the channel take none of their own.
    """

    _attr_should_poll = False
    _attr_translation_key = "detection_picture"
    _attr_entity_registry_enabled_default = False
    _needs_video = True

    def __init__(self, hass: HomeAssistant, bridge: DeviceBridge, channel_id: str) -> None:
        ImageEntity.__init__(self, hass)
        BridgeEntity.__init__(self, bridge, channel_id, "detection_picture")
        self._picture: bytes | None = None
        self._fetching = False
        self._attr_extra_state_attributes = {"kind": None}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )

    @callback
    def _on_hit(self, hit: Hit) -> None:
        if hit.channel != self.channel_id or hit.kind not in PICTURE_KINDS or self._fetching:
            return
        self._fetching = True
        self.bridge.entry.async_create_background_task(
            self.hass, self._take_still(hit), f"{DOMAIN}_detection_picture"
        )

    def _camera_ids(self) -> list[str]:
        registry = er.async_get(self.hass)
        found = []
        for feature in STILL_SOURCES:
            uid = identity.entity_uid(self.bridge.profile, self.channel_id, feature)
            entity_id = registry.async_get_entity_id("camera", DOMAIN, uid)
            if entity_id is not None:
                found.append(entity_id)
        return found

    async def _take_still(self, hit: Hit) -> None:
        try:
            for entity_id in self._camera_ids():
                try:
                    still = await async_get_image(self.hass, entity_id)
                except HomeAssistantError as err:
                    # Disabled, unavailable or without a picture: the next stream may have one.
                    _LOGGER.debug("No still from %s: %s", entity_id, err)
                    continue
                self._picture = still.content
                self._attr_content_type = still.content_type
                self._attr_image_last_updated = hit.frame.received
                self._attr_extra_state_attributes = {"kind": hit.kind.value}
                self.async_write_ha_state()
                return
        finally:
            self._fetching = False

    async def async_image(self) -> bytes | None:
        return self._picture


class StoredPicture(BridgeEntity, ImageEntity):
    """The picture the recorder kept of the last detection, as the clip list shows it (#141).

    Off by default: every detection then costs a search and a picture. It comes some seconds
    after the detection, once the recorder has stored it.
    """

    _attr_should_poll = False
    _attr_translation_key = "stored_picture"
    _attr_entity_registry_enabled_default = False
    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, bridge: DeviceBridge, channel_id: str) -> None:
        ImageEntity.__init__(self, hass)
        BridgeEntity.__init__(self, bridge, channel_id, "stored_picture")
        self._picture: bytes | None = None
        self._looking: asyncio.Task[None] | None = None
        self._vague = False  # the detection looked for is of a VAGUE_KINDS
        self._attr_extra_state_attributes = {"kind": None}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_trigger(self.bridge.entry.entry_id), self._on_hit
            )
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._looking is not None:
            self._looking.cancel()
        await super().async_will_remove_from_hass()

    @callback
    def _on_hit(self, hit: Hit) -> None:
        if hit.channel != self.channel_id or hit.kind not in PICTURE_KINDS:
            return
        vague = hit.kind in VAGUE_KINDS
        if self._looking is not None and not self._looking.done():
            # Detections of one scene come together: the first counts, but one that says more
            # replaces plain motion.
            if vague or not self._vague:
                return
            self._looking.cancel()
        self._vague = vague
        self._looking = self.bridge.entry.async_create_background_task(
            self.hass, self._look(hit), f"{DOMAIN}_stored_picture"
        )

    async def _look(self, hit: Hit) -> None:
        for wait in STORED_WAITS:
            await asyncio.sleep(wait)
            source = pick_source(self.bridge, self.channel_id, SOURCE_AUTO)
            if source is None:
                return
            picture = await pictures.picture_at(source.link, source.track, hit.frame.received)
            if picture is None:
                continue  # not stored yet, or the device is busy
            if picture:
                self._picture = picture
                self._attr_image_last_updated = hit.frame.received
                self._attr_extra_state_attributes = {"kind": hit.kind.value}
                self.async_write_ha_state()
            return

    async def async_image(self) -> bytes | None:
        return self._picture
