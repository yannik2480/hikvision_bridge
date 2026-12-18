"""Camera entities: RTSP stream source and ISAPI snapshots per channel stream."""

from __future__ import annotations

from urllib.parse import quote

from aiohikvision.isapi.wire.faults import DeviceRejected, Unsupported, detail
from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.isapi.wire.scrub import scrubbed_logger
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    OPT_RTSP_PORT,
    OPT_RTSP_TRANSPORT,
    OPT_STREAM_KEY,
    OPT_TRY_ENCRYPTED_STREAM,
    RTSP_PORT_DEFAULT,
    RTSP_TCP,
    SUBENTRY_CHANNEL_LINK,
)
from .entity import BridgeEntity, add_entities
from .runtime import identity
from .runtime.bridge import DeviceBridge
from .runtime.faults import BridgeFault
from .runtime.live import LiveRelay
from .runtime.profile import StreamSpec

_LOGGER = scrubbed_logger(__name__)
PARALLEL_UPDATES = 0
# The main stream of a recorder's zero channel, all its cameras in one picture.
ZERO_STREAM = "001"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    bridge: DeviceBridge = entry.runtime_data
    entities = []
    for channel in bridge.profile.channels.values():
        streams = channel.streams
        if not streams and channel.channel_id.isdigit():
            streams = [StreamSpec(f"{int(channel.channel_id) * 100 + 1}")]
        for stream in streams:
            if stream.rank > 3:
                continue
            entities.append(ChannelCamera(bridge, channel.channel_id, stream))
    if bridge.profile.zero_channel:
        entities.append(ZeroChannelCamera(bridge))
    add_entities(bridge, async_add_entities, entities)


class ChannelCamera(BridgeEntity, Camera):
    _needs_video = True

    def __init__(self, bridge: DeviceBridge, channel_id: str | None, stream: StreamSpec) -> None:
        BridgeEntity.__init__(self, bridge, channel_id, f"stream_{stream.rank}")
        Camera.__init__(self)
        self._stream = stream
        self._attr_translation_key = {1: "main_stream", 2: "sub_stream"}.get(
            stream.rank, "third_stream"
        )
        # Main and sub stream are both useful (full view, light live view); the third is rare.
        self._attr_entity_registry_enabled_default = stream.rank <= 2
        transport = bridge.entry.options.get(OPT_RTSP_TRANSPORT, RTSP_TCP)
        self.stream_options["rtsp_transport"] = transport
        self._was_playable = self._playable
        # Where the last stream source pointed (address and stream id), to follow a change.
        self._source_used: tuple[str, str] | None = None

    @property
    def _decryption_code(self) -> str | None:
        """Only an explicit code for a known H.264 stream opts into decryption."""
        codec = (self._stream.codec or "").lower().replace(".", "")
        return self.bridge.entry.options.get(OPT_STREAM_KEY) if codec == "h264" else None

    @property
    def _blocked_by_encryption(self) -> bool:
        """Hik-Connect stream encryption is on and no direct camera link avoids it.

        A saved verification code enables the local H.264 decryption relay. Direct
        camera links and the explicit live-stream override retain their usual behavior.
        """
        if self._decryption_code or self.bridge.entry.options.get(OPT_TRY_ENCRYPTED_STREAM, False):
            return False
        cloud = self.bridge.profile.cloud
        route = self.bridge.routes.get(self.channel_id)
        direct = route is not None and route.healthy
        return bool(cloud and cloud.stream_encrypted) and not direct

    @property
    def _playable(self) -> bool:
        return not self._blocked_by_encryption

    @property
    def supported_features(self) -> CameraEntityFeature:
        return CameraEntityFeature.STREAM if self._playable else CameraEntityFeature(0)

    @property
    def extra_state_attributes(self) -> dict:
        stream = self._stream
        cloud = self.bridge.profile.cloud
        return {
            "codec": stream.codec,
            "resolution": f"{stream.width}x{stream.height}" if stream.width else None,
            "stream_encrypted": cloud.stream_encrypted if cloud else False,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # The encryption setting is re-read while running; follow it without a reload.
        self.async_on_remove(self.bridge.refresher.async_add_listener(self._on_refresh))

    @callback
    def _on_refresh(self) -> None:
        if self._playable != self._was_playable:
            self._was_playable = self._playable
            self.hass.async_create_task(self._async_playable_changed())
        elif self._source_moved():
            self.hass.async_create_task(self._async_follow_source())

    async def _async_playable_changed(self) -> None:
        if not self._playable and self.stream is not None:
            # Its source is gone (the direct link failed, the recorder's stream is encrypted).
            stream, self.stream = self.stream, None
            self._source_used = None
            await stream.stop()
        await self.async_refresh_providers(write_state=False)
        self.async_write_ha_state()

    def _source_key(self) -> tuple[str, str]:
        link, stream_id, _ = self._live_source()
        return link.endpoint.base, stream_id

    def _source_moved(self) -> bool:
        """A running stream still reads a source the channel no longer uses.

        Home Assistant asks for the source once, when it opens the stream, and keeps retrying
        that address. When the direct camera link fails later, the channel moves to the
        recorder, but the stream would stay on the camera that does not answer.
        """
        if self.stream is None or self._source_used is None or not self._playable:
            return False
        return self._source_key() != self._source_used

    async def _async_follow_source(self) -> None:
        self._source_used = self._source_key()  # a refresh before the source is ready: once
        source = await self.stream_source()
        if source and self.stream is not None:
            _LOGGER.debug("Stream of channel %s moves to its new source", self.channel_id)
            self.stream.update_source(source)

    def _source(self) -> tuple[IsapiLink, str, dict]:
        """Link, stream id and credentials to use (direct camera link if configured)."""
        route = self.bridge.routes.get(self.channel_id)
        if route is not None and route.healthy:
            sub = next(
                s
                for s in self.bridge.entry.subentries.values()
                if s.subentry_type == SUBENTRY_CHANNEL_LINK and s.subentry_id == route.subentry_id
            )
            remote_stream = f"{int(route.remote_channel) * 100 + self._stream.rank}"
            return route.link, remote_stream, dict(sub.data)
        return self.bridge.link, self._stream.stream_id, dict(self.bridge.entry.data)

    def _live_source(self) -> tuple[IsapiLink, str, dict]:
        """Like ``_source``, but a direct link may leave the live stream on the recorder."""
        route = self.bridge.routes.get(self.channel_id)
        if route is not None and route.stream_from_recorder:
            return self.bridge.link, self._stream.stream_id, dict(self.bridge.entry.data)
        return self._source()

    async def stream_source(self) -> str | None:
        if not self._playable:
            return None
        link, stream_id, data = self._live_source()
        self._source_used = (link.endpoint.base, stream_id)
        if link is self.bridge.link:
            port = (
                self.bridge.entry.options.get(OPT_RTSP_PORT)
                or self.bridge.profile.rtsp_port
                or RTSP_PORT_DEFAULT
            )
        else:
            port = self.bridge.routes[self.channel_id].rtsp_port
        cloud = self.bridge.profile.cloud
        code = self._decryption_code
        if (
            link is self.bridge.link
            and code
            and (cloud is None or cloud.stream_encrypted is not False)
        ):
            # The relay only accepts TCP, irrespective of the normal RTSP preference.
            self.stream_options["rtsp_transport"] = RTSP_TCP
            relay = self.bridge.live_relays.get(stream_id)
            if relay is None:
                # A fresh relay (after a reload) gets a fresh chance; drop the old repair.
                self.bridge.clear_live_failure()
                relay = LiveRelay(
                    link.endpoint.host,
                    int(port),
                    stream_id,
                    data[CONF_USERNAME],
                    data[CONF_PASSWORD],
                    code,
                    on_failure=self.bridge.report_live_failure,
                )
                self.bridge.live_relays[stream_id] = relay
            if relay.failure:
                return None  # Rejected code or login: no reconnect loop until a reload.
            return await relay.start()
        user = quote(data[CONF_USERNAME], safe="")
        password = quote(data[CONF_PASSWORD], safe="")
        host = link.endpoint.base.split("://", 1)[1].rsplit(":", 1)[0]
        return f"rtsp://{user}:{password}@{host}:{port}/Streaming/Channels/{stream_id}"

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        link, stream_id, _ = self._source()
        query = (
            f"?videoResolutionWidth={self._stream.width}&videoResolutionHeight={self._stream.height}"
            if self._stream.width and self._stream.height
            else ""
        )
        paths = []
        if link is self.bridge.link and self.bridge.profile.shape.records:
            if query:
                paths.append(
                    f"/ISAPI/ContentMgmt/StreamingProxy/channels/{stream_id}/picture{query}"
                )
            paths.append(f"/ISAPI/ContentMgmt/StreamingProxy/channels/{stream_id}/picture")
        if query:
            paths.append(f"/ISAPI/Streaming/channels/{stream_id}/picture{query}")
        paths.append(f"/ISAPI/Streaming/channels/{stream_id}/picture")
        refused: DeviceRejected | None = None
        for path in paths:
            if path in link.unsupported:
                continue
            try:
                reply = await link.read_bytes(path)
            except Unsupported:
                continue
            except DeviceRejected as err:
                refused = err
                if "?" in path:
                    # The device refuses the size parameters: use its default size from now on.
                    link.unsupported.add(path)
                continue
            except BridgeFault as err:
                _LOGGER.debug("Snapshot of channel %s failed: %s", self.channel_id, detail(err))
                return None
            if reply.content_type.startswith("image/"):
                return reply.body
        if refused is not None:
            _LOGGER.debug(
                "Snapshot of channel %s (stream %s) failed: %s",
                self.channel_id,
                stream_id,
                detail(refused),
            )
        return None


class ZeroChannelCamera(ChannelCamera):
    """The zero channel of a recorder: several of its cameras in one picture (#119).

    Stills come from the stream: the recorder this was checked on refuses snapshots of the zero
    channel (it was switched off there). Disabled by default, as many will not need it.
    """

    def __init__(self, bridge: DeviceBridge) -> None:
        super().__init__(bridge, None, StreamSpec(ZERO_STREAM))
        self._attr_unique_id = identity.entity_uid(bridge.profile, None, "zero_channel")
        self._attr_translation_key = "zero_channel"
        self._attr_entity_registry_enabled_default = False

    @property
    def use_stream_for_stills(self) -> bool:
        return True
