"""Alarm siren and strobe light of cameras with a deterrence light and speaker.

The siren plays its sound until it is turned off; the strobe light flashes for the duration
the camera is set to, or until it is turned off.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
from typing import Any

from aiohikvision.isapi.wire.faults import DeviceRejected, detail
from aiohikvision.services.settings.signals import trigger_siren
from homeassistant.components.siren import SirenEntity, SirenEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN
from .entity import BridgeEntity, add_entities
from .runtime.bridge import DeviceBridge
from .runtime.faults import BridgeFault

PARALLEL_UPDATES = 1
# Seconds between triggers while the siren is on. A trigger that comes while the sound still
# plays is refused by the camera, which counts as playing.
RETRIGGER_SECONDS = 1.0
# Failed triggers in a row before the siren gives up and reports itself off.
MAX_FAILURES = 3
# Starts and stops the strobe light of the camera (#122); the camera has one strobe light, so
# the request names no channel.
STROBE_TRIGGER_PATH = "/ISAPI/Event/triggers/notifications/whiteLightAlarm/trigger?format=json"
# Seconds the strobe light is shown on when the camera's duration setting is not known.
STROBE_FALLBACK_SECONDS = 60

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    bridge: DeviceBridge = entry.runtime_data
    entities: list[BridgeEntity] = [
        ChannelSiren(bridge, channel.channel_id)
        for channel in bridge.profile.channels.values()
        if channel.siren
    ]
    entities.extend(
        StrobeSiren(bridge, channel.channel_id)
        for channel in bridge.profile.channels.values()
        if channel.strobe_trigger
    )
    add_entities(bridge, async_add_entities, entities)


def _still_playing(err: BridgeFault) -> bool:
    """The camera refused a trigger because the sound is still playing."""
    if not isinstance(err, DeviceRejected) or err.status != 403:
        return False
    return "playing" in f"{err} {err.sub_status or ''}".casefold()


class ChannelSiren(BridgeEntity, SirenEntity):
    """The camera's audible alarm. The camera has no stop request, so off stops re-triggering."""

    _attr_should_poll = False
    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF
    _attr_translation_key = "alarm"

    def __init__(self, bridge: DeviceBridge, channel_id: str) -> None:
        super().__init__(bridge, channel_id, "siren")
        self._sounding: asyncio.Task[None] | None = None

    @property
    def is_on(self) -> bool:
        return self._sounding is not None

    async def _play(self) -> None:
        link, _ = self.bridge.route(self.channel_id)
        await trigger_siren(link)

    async def async_turn_on(self, **kwargs: Any) -> None:
        if self.is_on:
            return
        try:
            await self._play()
        except BridgeFault as err:
            # A sound that is still playing (say, from before a restart) counts as on.
            if not _still_playing(err):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="write_failed",
                    translation_placeholders={"reason": type(err).__name__},
                ) from err
        self._sounding = self.hass.async_create_background_task(
            self._keep_sounding(), f"{DOMAIN} siren {self.channel_id}"
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._stop()
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        self._stop()
        await super().async_will_remove_from_hass()

    def _stop(self) -> None:
        if self._sounding is not None:
            self._sounding.cancel()
            self._sounding = None

    async def _keep_sounding(self) -> None:
        failures = 0
        while True:
            await asyncio.sleep(RETRIGGER_SECONDS)
            try:
                await self._play()
            except BridgeFault as err:
                if _still_playing(err):
                    failures = 0
                    continue
                failures += 1
                _LOGGER.debug("Siren trigger failed: %s (%d in a row)", detail(err), failures)
                if failures >= MAX_FAILURES:
                    _LOGGER.warning("Siren of channel %s stopped after failures", self.channel_id)
                    self._sounding = None
                    self.async_write_ha_state()
                    return
            else:
                failures = 0


class StrobeSiren(BridgeEntity, SirenEntity):
    """The camera's strobe light: on flashes it for its set duration, off stops it."""

    _attr_should_poll = False
    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF
    _attr_translation_key = "strobe"

    def __init__(self, bridge: DeviceBridge, channel_id: str) -> None:
        super().__init__(bridge, channel_id, "strobe")
        self._ends: Callable[[], None] | None = None

    @property
    def is_on(self) -> bool:
        return self._ends is not None

    @property
    def available(self) -> bool:
        # The trigger goes to the camera itself, never to a recorder.
        return super().available and self.bridge.reaches_camera(self.channel_id)

    def _duration(self) -> float:
        """Seconds the camera flashes the light on a start: its duration setting."""
        data = self.bridge.refresher.data
        current = data.image.get(self.channel_id, {}).get("strobe_duration") if data else None
        try:
            return float(current.value) if current is not None else STROBE_FALLBACK_SECONDS
        except ValueError:
            return STROBE_FALLBACK_SECONDS

    async def _trigger(self, trigger: str) -> None:
        link, _ = self.bridge.route(self.channel_id)
        try:
            await link.call(
                "PUT",
                STROBE_TRIGGER_PATH,
                body=json.dumps({"whiteLightAlarmTrigger": {"triggerType": trigger}}),
                content_type="application/json",
            )
        except BridgeFault as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"reason": type(err).__name__},
            ) from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._trigger("start")
        # A new start flashes the light for the whole duration again.
        self._cancel_end()
        self._ends = async_call_later(self.hass, self._duration(), self._ended)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._trigger("stop")
        self._cancel_end()
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_end()
        await super().async_will_remove_from_hass()

    def _cancel_end(self) -> None:
        if self._ends is not None:
            self._ends()
            self._ends = None

    async def _ended(self, _now: object) -> None:
        """The camera stopped the light by itself after its duration."""
        self._ends = None
        self.async_write_ha_state()
