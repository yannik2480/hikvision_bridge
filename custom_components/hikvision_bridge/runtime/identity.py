"""Stable identifiers and the device tree."""

from __future__ import annotations

import re
from typing import Any

from aiohikvision.isapi.model.inventory import ChannelProfile, DeviceProfile
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from ..const import DOMAIN

VENDOR = "Hikvision"
_UNSAFE = re.compile(r"[^a-z0-9]+")


def safe_key(value: str) -> str:
    return _UNSAFE.sub("_", value.lower()).strip("_")


def device_key(profile: DeviceProfile) -> str:
    """Key of the entry device: its serial number (MAC as fallback)."""
    return profile.identity.stable_id


def uses_channel_devices(profile: DeviceProfile) -> bool:
    """Recorders and multi-sensor cameras get one HA device per channel."""
    return profile.shape.records or len(profile.channels) > 1


def channel_key(profile: DeviceProfile, channel_id: str) -> str:
    """Channel devices are bound to the slot, never to the attached camera's serial.

    This keeps them distinct from a separately configured camera with the same serial and
    stable when a camera is replaced.
    """
    return f"{device_key(profile)}_ch{safe_key(channel_id)}"


def entity_uid(profile: DeviceProfile, channel_id: str | None, feature: str) -> str:
    scope = f"ch{safe_key(channel_id)}" if channel_id is not None else "device"
    return f"{device_key(profile)}_{scope}_{safe_key(feature)}"


def main_device_fields(profile: DeviceProfile, base_url: str) -> dict[str, Any]:
    """Registry fields of the entry device.

    A plain dict for ``async_get_or_create``: since HA 2026.12 ``DeviceInfo`` is a dataclass,
    and setting or reading its keys like a dict is deprecated (#102).
    """
    identity = profile.identity
    fields: dict[str, Any] = {
        "identifiers": {(DOMAIN, device_key(profile))},
        "manufacturer": VENDOR,
        "model": identity.model,
        "name": identity.name,
        "serial_number": identity.serial or None,
        "sw_version": " ".join(p for p in (identity.firmware, identity.firmware_build) if p),
        "hw_version": identity.hardware,
        "configuration_url": base_url,
    }
    if identity.mac:
        fields["connections"] = {("mac", identity.mac.lower())}
    return fields


def channel_device_fields(
    profile: DeviceProfile, channel: ChannelProfile, parent_device_id: str
) -> dict[str, Any]:
    """Registry fields of a channel device, a plain dict like ``main_device_fields``."""
    return {
        "identifiers": {(DOMAIN, channel_key(profile, channel.channel_id))},
        "manufacturer": VENDOR,
        "model": channel.camera_model or "Video channel",
        "name": channel.name,
        "sw_version": channel.camera_firmware,
        "via_device_id": parent_device_id,
    }


def entity_device_identifier(profile: DeviceProfile, channel_id: str | None) -> tuple[str, str]:
    """The registry identifier an entity of this channel attaches to."""
    if channel_id is not None and uses_channel_devices(profile):
        return (DOMAIN, channel_key(profile, channel_id))
    return (DOMAIN, device_key(profile))


def channel_name(
    hass: HomeAssistant, entry_id: str, profile: DeviceProfile, channel: ChannelProfile
) -> str:
    """The name the user gave the channel in Home Assistant, else the hardware name.

    Read on every call, so renames apply without a restart. The device name comes first, then
    the name set on the channel's camera entity.
    """
    device = dr.async_get(hass).async_get_device_by_identifier(
        entity_device_identifier(profile, channel.channel_id), entry_id
    )
    if device is not None and device.name_by_user:
        return device.name_by_user
    entities = er.async_get(hass)
    for feature in ("stream_1", "stream_2"):
        entity_id = entities.async_get_entity_id(
            Platform.CAMERA, DOMAIN, entity_uid(profile, channel.channel_id, feature)
        )
        entry = entities.async_get(entity_id) if entity_id else None
        if entry is not None and entry.name:
            return entry.name
    return channel.name
