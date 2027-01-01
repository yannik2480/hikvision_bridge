"""Build the Bridge view from aiohikvision's device and service APIs."""

from __future__ import annotations

import asyncio
from collections import defaultdict

from aiohikvision.device import Device
from aiohikvision.models.detections import Detection
from aiohikvision.models.io import Port, PortKind
from aiohikvision.models.streaming import Stream
from aiohikvision.parsers.io import SYSTEM_IO, parse_state, parse_states, port_path
from aiohikvision.parsers.streaming import parse_streams
from aiohikvision.parsers.vocabulary import SWITCHABLE, Kind, canonical
from aiohikvision.services.intercom.capabilities import IntercomCapabilities, read_capabilities
from aiohikvision.services.intercom.door_mode import HOLD_OPEN, RESUME
from aiohikvision.services.intercom.talk import read as read_talk
from aiohikvision.services.linkage import parse_triggers
from aiohikvision.services.privacy import Privacy
from aiohikvision.services.streaming import STREAMING_PROXY
from aiohikvision.services.system import System

from . import door_contacts
from .faults import BadCredentials, BridgeFault, LockedOut
from .profile import (
    BridgePort,
    ChannelProfile,
    ChannelSource,
    CloudLinkState,
    DeviceProfile,
    DeviceShape,
    StreamSpec,
    storage_units,
)

_RECORDER_TYPES = {"nvr", "dvr", "hvr", "dvs", "hybridnvr", "netvideorecorder"}
CLOUD_PATH = "/ISAPI/System/Network/EZVIZ"
PROXY_STATUS = "/ISAPI/ContentMgmt/InputProxy/channels/status"
ZERO_CHANNELS = "/ISAPI/ContentMgmt/ZeroVideo/channels"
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


def _stream_spec(stream: Stream) -> StreamSpec:
    video = stream.video
    return StreamSpec(
        stream.id.isapi,
        _VIDEO_CODECS.get(video.codec.value, video.codec.value) if video is not None else None,
        video.width if video is not None else None,
        video.height if video is not None else None,
        stream.audio is not None,
        stream.audio.value if stream.audio is not None else None,
    )


async def _listed_streams(device: Device) -> dict[str, list[Stream]]:
    """The streams of each channel the device lists; channel 1 alone when it lists none.

    Read here, not through the library's ``Hikvision`` object: for a door station that one also
    reads its touch screen, call buttons, outputs and door names. Nothing here uses them, and
    one such read the door station fails or leaves unanswered failed the whole setup (#127).
    """
    if device.streaming is None:
        return {}
    result: dict[str, list[Stream]] = defaultdict(list)
    for stream in await device.streaming.streams():
        result[str(stream.id.channel)].append(stream)
    return dict(sorted(result.items(), key=lambda item: int(item[0]))) or {"1": []}


async def _add_relayed_streams(
    device: Device, proxy_ids: list[str], stream_map: dict[str, list[StreamSpec]]
) -> None:
    """Older recorder firmware lists the streams of its IP cameras only through the proxy."""
    if all(len(stream_map.get(channel_id, [])) >= 2 for channel_id in proxy_ids):
        return
    relayed = parse_streams(await device.link.read_xml(STREAMING_PROXY, optional=True))
    for stream in relayed:
        channel_id = str(stream.id.channel)
        known = {spec.stream_id for spec in stream_map.get(channel_id, [])}
        if channel_id in proxy_ids and len(known) < 2 and stream.id.isapi not in known:
            stream_map.setdefault(channel_id, []).append(_stream_spec(stream))


async def _read_proxy_online(device: Device, local: dict[str, ChannelProfile]) -> None:
    """Whether each camera of a recorder is connected: offline ones are not probed."""
    status = await device.link.read_xml(PROXY_STATUS, optional=True)
    if status is None:
        return
    for node in status.children("InputProxyChannelStatus"):
        channel = local.get(node.text("id") or "")
        if channel is not None and channel.source is ChannelSource.PROXY:
            channel.online = node.flag("online")


async def discover(device: Device, *, probe_switches: bool = True) -> DeviceProfile:
    """Read the Bridge-specific channel details using the new level-2 and level-3 APIs."""
    listed = await _listed_streams(device)
    stream_map = {
        channel_id: [_stream_spec(stream) for stream in streams]
        for channel_id, streams in listed.items()
    }
    local = {
        channel_id: ChannelProfile(
            channel_id,
            next((stream.name for stream in streams if stream.name), None) or device.identity.name,
            ChannelSource.LOCAL,
            online=True,
            streams=stream_map[channel_id],
        )
        for channel_id, streams in listed.items()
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
    proxy_ids = [str(proxy.id) for proxy in proxy_channels]
    if proxy_ids:
        await _read_proxy_online(device, local)
        await _add_relayed_streams(device, proxy_ids, stream_map)
        for channel_id in proxy_ids:
            local[channel_id].streams = stream_map.get(channel_id, [])
    if not local and shape in (DeviceShape.CAMERA, DeviceShape.INTERCOM):
        local["1"] = ChannelProfile(
            "1",
            device.identity.name,
            ChannelSource.LOCAL,
            online=True,
            streams=stream_map.get("1", []),
        )

    triggers = parse_triggers(await device.link.read_xml("/ISAPI/Event/triggers", optional=True))
    advertised = (
        {
            str(channel_id): set(event_types)
            for channel_id, event_types in (await device.events.channel_capabilities()).items()
        }
        if device.events is not None
        else {}
    )
    for channel in local.values():
        if triggers:
            channel.raw_kinds = {
                trigger.raw_type for trigger in triggers if trigger.channel_id == channel.channel_id
            }
            channel.kinds = {
                trigger.kind for trigger in triggers if trigger.channel_id == channel.channel_id
            }
        else:
            # Some cameras without storage fail on the trigger list (HTTP 500) and still say
            # which events each channel has, which is where 0.9.26 read them from (#128).
            channel.raw_kinds = advertised.get(channel.channel_id, set())
            channel.kinds = {canonical(raw) for raw in channel.raw_kinds} - {Kind.OTHER}
        if shape is DeviceShape.MULTI_CAMERA and not channel.kinds:
            # A camera with two views (DS-2SE4C425MWG) may list triggers for the first one only;
            # the events of the other are the ones its channel advertises (#136).
            channel.raw_kinds = advertised.get(channel.channel_id, set())
            channel.kinds = {canonical(raw) for raw in channel.raw_kinds} - {Kind.OTHER}
    for channel_id, event_types in advertised.items():
        if any(canonical(event_type) is Kind.ANPR for event_type in event_types):
            local.setdefault(
                channel_id, ChannelProfile(channel_id, f"Camera {channel_id}", ChannelSource.PROXY)
            ).kinds.add(Kind.ANPR)

    ports = await device.io.ports() if device.io is not None else ()
    inputs: dict[str, BridgePort] = {}
    outputs: dict[str, BridgePort] = {}
    for port in ports:
        found = BridgePort(
            str(port.id),
            port.kind is PortKind.OUTPUT,
            port.name,
            channel_id=port.channel,
            proxied=port.proxy,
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
        storage=storage_units(await device.storage.disks()),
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
    if profile.intercom and profile.intercom.doors:
        await _read_doors(device, profile, profile.intercom)
        await _hide_silent_ports(device, profile)
        if camera := local.get("1"):
            # A door station logs its camera's motion in the access log, which arrives as
            # motion of channel 1, also where its event triggers list no motion (#109).
            camera.kinds.add(Kind.MOTION)
    if shape.records:
        profile.zero_channel = await _zero_channel(device)
    else:
        profile.talk = await read_talk(device.link)

    if probe_switches:
        await _probe_switches(device, profile)
        await _probe_privacy(device, profile)
    return profile


async def _zero_channel(device: Device) -> bool:
    """Whether the recorder's zero channel (its cameras in one picture) is switched on (#119)."""
    try:
        listing = await device.link.read_xml(ZERO_CHANNELS, optional=True)
    except (BadCredentials, LockedOut):
        raise
    except BridgeFault:
        return False
    if listing is None:
        return False
    return any(
        node.text("id") == "1" and node.flag("enabled")
        for node in listing.children("ZeroVideoChannel")
    )


async def _read_doors(
    device: Device, profile: DeviceProfile, intercom: IntercomCapabilities
) -> None:
    """Doors whose contact the door station reports, and those it can hold open.

    Holding open needs both commands, as a door held open stays unlocked until it is brought
    back, and a status that shows it.
    """
    try:
        status = await door_contacts.read(device.link)
    except BridgeFault:
        return
    values = door_contacts.parse(status) or ()
    profile.door_contacts = tuple(
        door for door in intercom.doors if door <= len(values) and values[door - 1] is not None
    )
    if {HOLD_OPEN, RESUME} <= set(intercom.door_commands):
        modes = door_contacts.parse_modes(status)
        profile.hold_doors = tuple(door for door in intercom.doors if door in modes)


async def _hide_silent_ports(device: Device, profile: DeviceProfile) -> None:
    """Leave out the ports of a door station that serves no state for any of them (#109).

    A DS-KD8003 lists four inputs and two outputs, but its inputs are door contacts and exit
    buttons and its outputs the locks of its doors: it answers every ``IO/status`` read with
    notSupport. The door contacts and unlock buttons cover them; as alarm ports they would
    only show unknown.
    """
    ports = [*profile.inputs.values(), *profile.outputs.values()]
    if not ports:
        return
    try:
        if parse_states(await device.link.read_xml(f"{SYSTEM_IO}/status", optional=True)):
            return
        for port in ports:
            path = port_path(
                Port(
                    PortKind.OUTPUT if port.output else PortKind.INPUT,
                    int(port.port_id),
                    port.name,
                    port.proxied,
                    port.channel_id,
                )
            )
            if parse_state(await device.link.read_xml(f"{path}/status", optional=True)) is not None:
                return
    except (BridgeFault, ValueError):
        return  # not sure: keep them
    profile.silent_ports = ports
    profile.inputs = {}
    profile.outputs = {}


async def _probe_switches(device: Device, profile: DeviceProfile) -> None:
    """Find which detections each channel can switch, all channels at once.

    Only the kinds a channel's triggers name are asked (motion when it names none), as
    before 0.2: asking every kind of every camera costs a large recorder many requests.
    """

    async def check(channel: ChannelProfile, kind: Kind) -> None:
        state = await device.detections.read(Detection(kind.value), int(channel.channel_id))
        if state is not None:
            channel.switchable.add(kind)

    jobs = []
    for channel in _probed(profile):
        channel.switchable = set()
        wanted = [kind for kind in SWITCHABLE if kind in channel.kinds] or [Kind.MOTION]
        jobs.extend(check(channel, kind) for kind in wanted)
    await asyncio.gather(*jobs)


async def _probe_privacy(device: Device, profile: DeviceProfile) -> None:
    """Expose a switch only when the device has a full-frame mask."""

    async def check(channel: ChannelProfile) -> None:
        state = await Privacy(device.link).read(int(channel.channel_id))
        channel.privacy_mask = state is not None and state.full_frame

    await asyncio.gather(*(check(channel) for channel in _probed(profile)))


def _probed(profile: DeviceProfile) -> list[ChannelProfile]:
    """The channels worth asking: those not known to be offline."""
    return [
        channel
        for channel in profile.channels.values()
        if channel.online is not False and channel.channel_id.isdigit()
    ]
