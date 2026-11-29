"""Build the Bridge view from aiohikvision's device and service APIs."""

from __future__ import annotations

from collections import defaultdict

from aiohikvision.device import Device
from aiohikvision.models.io import PortKind
from aiohikvision.models.system import Disk
from aiohikvision.parsers.vocabulary import Kind, canonical
from aiohikvision.patterns.hikvision import Hikvision
from aiohikvision.services.intercom.capabilities import read_capabilities
from aiohikvision.services.intercom.talk import read as read_talk
from aiohikvision.services.linkage import parse_triggers
from aiohikvision.services.privacy import Privacy
from aiohikvision.services.system import System

from .profile import (
    BridgePort,
    ChannelProfile,
    ChannelSource,
    CloudLinkState,
    DeviceProfile,
    DeviceShape,
    StorageUnit,
    StreamSpec,
)

_RECORDER_TYPES = {"nvr", "dvr", "hvr", "dvs", "hybridnvr", "netvideorecorder"}
CLOUD_PATH = "/ISAPI/System/Network/EZVIZ"
_VIDEO_CODECS = {"h264": "H.264", "h265": "H.265", "mjpeg": "MJPEG"}


def _shape(device: Device, proxy_count: int, local_count: int) -> DeviceShape:
    device_type = (device.identity.device_type or "").replace(" ", "").lower()
    if device_type in _RECORDER_TYPES:
        return DeviceShape.RECORDER
    if proxy_count and local_count:
        return DeviceShape.HYBRID_RECORDER
    if proxy_count or device_type in _RECORDER_TYPES:
        return DeviceShape.RECORDER
    if "intercom" in device_type or device_type in {"vis", "villa", "doorstation"}:
        return DeviceShape.INTERCOM
    if "securitycp" in device_type or "axpro" in device_type:
        return DeviceShape.ALARM_PANEL
    if local_count > 1:
        return DeviceShape.MULTI_CAMERA
    if local_count == 1 or device_type in {"ipcamera", "ipdome", "ipzoom", "ptz"}:
        return DeviceShape.CAMERA
    return DeviceShape.UNKNOWN


def cloud_state(document) -> CloudLinkState | None:
    if document is None:
        return None
    flags = (document.flag("streamEncrypteEnabled"), document.flag("streamEncryptEnabled"))
    encrypted = any(flags) if any(value is not None for value in flags) else None
    return CloudLinkState(
        enabled=bool(document.flag("enabled", False)),
        registered=bool(document.flag("registerStatus", False)),
        stream_encrypted=encrypted,
    )


def _streams(hik: Hikvision) -> dict[str, list[StreamSpec]]:
    result: dict[str, list[StreamSpec]] = defaultdict(list)
    for camera in hik.cameras:
        for stream in camera.streams:
            video = stream.video
            result[str(camera.channel)].append(
                StreamSpec(
                    stream.id.isapi,
                    _VIDEO_CODECS.get(video.codec.value, video.codec.value)
                    if video is not None
                    else None,
                    video.width if video is not None else None,
                    video.height if video is not None else None,
                    stream.audio is not None,
                    stream.audio.value if stream.audio is not None else None,
                )
            )
    return result


def _storage(disks: tuple[Disk, ...]) -> list[StorageUnit]:
    return [
        StorageUnit(
            str(disk.id),
            disk.name or f"Disk {disk.id}",
            "nas" if disk.nas else "local",
            disk.status or "unknown",
            disk.capacity_mb,
            disk.free_mb,
            disk.nas,
        )
        for disk in disks
    ]


async def discover(device: Device, *, probe_switches: bool = True) -> DeviceProfile:
    """Read the Bridge-specific channel details using the new level-2 and level-3 APIs."""
    hik = await Hikvision.from_device(device)
    stream_map = _streams(hik)
    local = {
        str(camera.channel): ChannelProfile(
            str(camera.channel),
            camera.name or device.identity.name,
            ChannelSource.LOCAL,
            online=True,
            streams=stream_map.get(str(camera.channel), []),
        )
        for camera in hik.cameras
    }
    proxy_channels = await device.system.proxy_channels()
    shape = _shape(device, len(proxy_channels), len(local))
    for proxy in proxy_channels:
        channel_id = str(proxy.id)
        channel = local.get(channel_id)
        if channel is None:
            channel = ChannelProfile(
                channel_id, proxy.name or f"Camera {channel_id}", ChannelSource.PROXY
            )
            local[channel_id] = channel
        channel.name = proxy.name or channel.name
        channel.source = ChannelSource.PROXY
        channel.camera_address = proxy.address
        channel.camera_model = proxy.model
        channel.camera_serial = proxy.serial
        channel.camera_firmware = proxy.firmware
    if not local and shape in (DeviceShape.CAMERA, DeviceShape.INTERCOM):
        local["1"] = ChannelProfile(
            "1",
            device.identity.name,
            ChannelSource.LOCAL,
            online=True,
            streams=stream_map.get("1", []),
        )

    triggers = parse_triggers(await device.link.read_xml("/ISAPI/Event/triggers", optional=True))
    for channel in local.values():
        channel.raw_kinds = {
            trigger.raw_type for trigger in triggers if trigger.channel_id == channel.channel_id
        }
        channel.kinds = {
            trigger.kind for trigger in triggers if trigger.channel_id == channel.channel_id
        }
    if device.events is not None:
        for channel_id, event_types in (await device.events.channel_capabilities()).items():
            if any(canonical(event_type) is Kind.ANPR for event_type in event_types):
                local.setdefault(
                    str(channel_id),
                    ChannelProfile(str(channel_id), f"Camera {channel_id}", ChannelSource.PROXY),
                ).kinds.add(Kind.ANPR)

    ports = await device.io.ports() if device.io is not None else ()
    inputs: dict[str, BridgePort] = {}
    outputs: dict[str, BridgePort] = {}
    for port in ports:
        found = BridgePort(
            str(port.id), port.kind is PortKind.OUTPUT, port.name, proxied=port.proxy
        )
        (outputs if found.output else inputs)[found.port_id] = found

    system = System(device.link)
    protocols = await system.protocols()
    rtsp_port = next((protocol.port for protocol in protocols if protocol.name == "rtsp"), None)
    https_enabled = next(
        (protocol.enabled for protocol in protocols if protocol.name == "https"), None
    )
    cloud = cloud_state(await device.link.read_xml(CLOUD_PATH, optional=True))
    download_caps = await device.link.read_xml(
        "/ISAPI/ContentMgmt/download/capabilities", optional=True
    )
    health = await device.link.read_xml("/ISAPI/System/status", optional=True)
    user_check = await device.link.read_xml("/ISAPI/Security/userCheck", optional=True)

    profile = DeviceProfile(
        identity=device.identity,
        shape=shape,
        channels=local,
        inputs=inputs,
        outputs=outputs,
        storage=_storage(await device.storage.disks()),
        triggers=triggers,
        cloud=cloud,
        rtsp_port=rtsp_port,
        https_enabled=https_enabled,
        download_by_time=download_caps.flag("isSupportDownloadbyTime") if download_caps else None,
        default_password=bool(user_check.flag("isDefaultPassword", False)) if user_check else False,
        risky_password=bool(user_check.flag("isRiskPassword", False)) if user_check else False,
        health=health is not None,
        recording=bool(await device.link.read_json("/ISAPI/Streaming/status", optional=True)),
    )
    profile.intercom = await read_capabilities(device.link)
    if not shape.records:
        profile.talk = await read_talk(device.link)

    if probe_switches:
        await _probe_switches(device, profile)
        await _probe_privacy(device, profile)
    return profile


async def _probe_switches(device: Device, profile: DeviceProfile) -> None:
    for channel in profile.channels.values():
        if channel.online is False or not channel.channel_id.isdigit():
            continue
        states = await device.detections.states(int(channel.channel_id))
        channel.switchable = {
            Kind(state.value) for state in states if state.value in Kind._value2member_map_
        }


async def _probe_privacy(device: Device, profile: DeviceProfile) -> None:
    """Expose a switch only when the device has a full-frame mask."""
    for channel in profile.channels.values():
        if channel.online is False or not channel.channel_id.isdigit():
            continue
        state = await Privacy(device.link).read(int(channel.channel_id))
        channel.privacy_mask = state is not None and state.full_frame
