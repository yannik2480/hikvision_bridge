"""Device triggers: a detection that starts on a camera, channel or recorder.

They listen to the bus event the router fires for every notification, filtered on the
device, the kind and the start of the event, so the automation editor can offer the
detections of a device without an entity id.
"""

from __future__ import annotations

from aiohikvision.parsers.vocabulary import Kind
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event as event_trigger
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .const import BUS_EVENT, DOMAIN

# Detections of a video channel, in the order the editor lists them.
CHANNEL_KINDS: tuple[Kind, ...] = (
    Kind.MOTION,
    Kind.PIR,
    Kind.INTRUSION,
    Kind.LINE_CROSSING,
    Kind.REGION_ENTRANCE,
    Kind.REGION_EXITING,
    Kind.FACE,
    Kind.ANPR,
    Kind.TAMPER,
    Kind.SCENE_CHANGE,
    Kind.DEFOCUS,
    Kind.AUDIO_EXCEPTION,
    Kind.VIDEO_LOSS,
)
# Events of the device itself: the doorbell of a door station, its alarm inputs.
DEVICE_KINDS: tuple[Kind, ...] = (Kind.DOORBELL, Kind.IO)
TRIGGER_TYPES = frozenset(kind.value for kind in (*CHANNEL_KINDS, *DEVICE_KINDS))

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend({vol.Required(CONF_TYPE): vol.In(TRIGGER_TYPES)})


def _kinds_of(hass: HomeAssistant, device_id: str) -> list[Kind]:
    """The kinds a device of a loaded entry can report, in editor order."""
    from .runtime.bridge import DeviceBridge  # noqa: PLC0415 - avoid import cycle at load

    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return []
    found: set[Kind] = set()
    for entry_id in device.config_entries:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            continue
        bridge = getattr(entry, "runtime_data", None)
        if not isinstance(bridge, DeviceBridge) or not bridge.receives_events:
            continue
        profile = bridge.profile
        for channel_id, registered in bridge.device_ids.items():
            if registered != device_id:
                continue
            if channel_id is None:
                if profile.intercom is not None and profile.intercom.has_call_status:
                    found.add(Kind.DOORBELL)
                if profile.inputs:
                    found.add(Kind.IO)
            elif (channel := profile.channels.get(channel_id)) is not None:
                found |= channel.kinds
    return [kind for kind in (*CHANNEL_KINDS, *DEVICE_KINDS) if kind in found]


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, str]]:
    return [
        {
            CONF_PLATFORM: "device",
            CONF_DOMAIN: DOMAIN,
            CONF_DEVICE_ID: device_id,
            CONF_TYPE: kind.value,
        }
        for kind in _kinds_of(hass, device_id)
    ]


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    """Fire on the start of the detection: the bus event repeats its end as inactive."""
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            event_trigger.CONF_PLATFORM: "event",
            event_trigger.CONF_EVENT_TYPE: BUS_EVENT,
            event_trigger.CONF_EVENT_DATA: {
                "device_id": config[CONF_DEVICE_ID],
                "kind": config[CONF_TYPE],
                "state": "active",
            },
        }
    )
    return await event_trigger.async_attach_trigger(
        hass, event_config, action, trigger_info, platform_type="device"
    )
