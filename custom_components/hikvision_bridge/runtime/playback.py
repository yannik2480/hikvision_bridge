"""Where a channel's recordings come from, and turning downloads into playable files.

Downloads are streamed: recorded files are often hundreds of megabytes. Conversion runs
ffmpeg with the download on stdin; copying the video into MP4 or MPEG-TS costs almost
nothing, converting it to H.264 decodes and encodes every frame. Recordings made with
stream encryption on are decrypted on the way, with the device's verification code.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime
import struct
from urllib.parse import quote, urlsplit
from weakref import WeakKeyDictionary

from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.isapi.wire.scrub import LOG_SCRUBBER, scrubbed_logger
from aiohikvision.media.program_stream import MediaHead
from aiohikvision.services import crypto
from aiohikvision.services.crypto import ProgramStream
from aiohttp import ClientResponse
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from ..const import (
    OPT_RTSP_PORT,
    OPT_STREAM_KEY,
    PLAYBACK_H264,
    PLAYBACK_MP4,
    RTSP_PORT_DEFAULT,
    SUBENTRY_CHANNEL_LINK,
)
from . import recordings
from .bridge import DeviceBridge
from .discovery import CLOUD_PATH
from .faults import BridgeFault
from .recordings import Recording
from .sound_sync import in_sync

_LOGGER = scrubbed_logger(__name__)

SOURCE_RECORDER = "recorder"
SOURCE_CARD = "card"
SOURCE_AUTO = "auto"

FORMAT_MP4 = PLAYBACK_MP4
FORMAT_H264 = PLAYBACK_H264
FORMAT_TS = "ts"
FORMAT_ORIGINAL = "original"
FORMATS = (FORMAT_MP4, FORMAT_H264, FORMAT_TS, FORMAT_ORIGINAL)

MIME = {
    FORMAT_MP4: "video/mp4",
    FORMAT_H264: "video/mp4",
    FORMAT_TS: "video/mp2t",
    FORMAT_ORIGINAL: "video/mp2p",
}
EXTENSION = {FORMAT_MP4: "mp4", FORMAT_H264: "mp4", FORMAT_TS: "ts", FORMAT_ORIGINAL: "ps"}
HEAD_BYTES = 256 * 1024
CHUNK = 64 * 1024
H264_MAX_WIDTH = 1920
THUMBNAIL_WIDTH = 320
# A video time stamp further than this from the one before is a jump in the recording's clock,
# not playing time. ffmpeg, which makes the video, smooths over jumps from the same size on
# (its dts_delta_threshold).
PTS_JUMP = 10 * 90000
# A time stamp this little before the one before is frame order, not a jump back.
PTS_REORDER = 90000
# A step this long between frames is a gap in the video (logged, it still counts as playing).
PTS_GAP = 90000
# Download searched for its first key frame; without one it plays from its start.
KEY_SEARCH_BYTES = 8 * 1024 * 1024
# NAL unit types an H.265 stream starts with: slices, parameter sets, delimiter, SEI.
_HEVC_STARTS = frozenset({0, 1, *range(16, 22), *range(32, 36), 39})


class TimedStream(ProgramStream):
    """A ProgramStream whose playing time runs on over jumps in the time stamps (#82).

    ProgramStream counts from the first time stamp to the latest. Some recorded files jump in
    their time stamps partway through, mostly back: the difference then wraps to about a day,
    and a download read only up to the end of its span stopped right there, mid-clip, every
    time that file played. Here only steps of normal size add up; a jump starts a new count
    from where it landed. ``jumps`` counts those jumps, ``gaps`` the steps over a second that
    did count (no frame for that long), ``backs`` the frames up to a second behind the latest
    one (frame order in streams with B-frames, a clock stepping back otherwise) and ``back`` the
    furthest of those, in seconds, for the debug log (#91).
    """

    def __init__(self, key: bytes | None = None, codec: str | None = None) -> None:
        self._latest: int | None = None
        self._played = 0
        self.jumps = 0
        self.gaps = 0
        self.backs = 0
        self.back = 0.0
        super().__init__(key, codec)

    @property
    def _pts(self) -> int:
        return self._latest or 0

    @_pts.setter
    def _pts(self, value: int) -> None:
        if self._first_pts is None:
            return  # the reset before the first time stamp
        if self._latest is None:
            self._latest = value
            return
        step = (value - self._latest) % crypto.PTS_WRAP
        if step <= PTS_JUMP:
            self._played += step
            self._latest = value
            if step > PTS_GAP:
                self.gaps += 1
        elif crypto.PTS_WRAP - step > PTS_REORDER:
            self._latest = value
            self.jumps += 1
        else:
            self.backs += 1
            self.back = max(self.back, (crypto.PTS_WRAP - step) / 90000)

    @property
    def seconds(self) -> float:
        return self._played / 90000


class RecordingEncrypted(Exception):
    """The recording is encrypted and no known verification code fits."""


class NoRecording(Exception):
    """The download contained no video."""


@dataclass(frozen=True, slots=True)
class PlaybackSource:
    """One place that stores recordings of a channel."""

    key: str
    link: IsapiLink
    track: str
    credentials: dict
    rtsp_port: int
    # Verification code entered in the options, tried before the one the device reports.
    code: str | None = None
    # False if the channel records no audio: RTSP playback then leaves the audio track out.
    audio: bool | None = None
    # True if the device cannot download a time span: its recorded files are read instead, and
    # RTSP is the fallback.
    rtsp_first: bool = False


def sources(bridge: DeviceBridge, channel_id: str) -> list[PlaybackSource]:
    """Recorder first, then the memory card of the camera itself."""
    found: list[PlaybackSource] = []
    profile = bridge.profile
    entry_data = dict(bridge.entry.data)
    main_port = int(
        bridge.entry.options.get(OPT_RTSP_PORT) or profile.rtsp_port or RTSP_PORT_DEFAULT
    )
    code = bridge.entry.options.get(OPT_STREAM_KEY) or None
    channel = profile.channels.get(channel_id)
    main = channel.main_stream if channel is not None else None
    audio = main.audio if main is not None else None
    rtsp_first = profile.download_by_time is False
    if profile.shape.records:
        found.append(
            PlaybackSource(
                SOURCE_RECORDER,
                bridge.link,
                recordings.track_of(channel_id),
                entry_data,
                main_port,
                code,
                audio,
                rtsp_first,
            )
        )
        route = bridge.routes.get(channel_id)
        if route is not None and route.healthy and channel is not None and channel.storage:
            sub = bridge.entry.subentries.get(route.subentry_id)
            if sub is not None and sub.subentry_type == SUBENTRY_CHANNEL_LINK:
                found.append(
                    PlaybackSource(
                        SOURCE_CARD,
                        route.link,
                        recordings.track_of(route.remote_channel),
                        dict(sub.data),
                        route.rtsp_port,
                    )
                )
    elif profile.storage:
        found.append(
            PlaybackSource(
                SOURCE_CARD,
                bridge.link,
                recordings.track_of(channel_id),
                entry_data,
                main_port,
                code,
                audio,
                rtsp_first,
            )
        )
    return found


def pick_source(bridge: DeviceBridge, channel_id: str, key: str) -> PlaybackSource | None:
    available = sources(bridge, channel_id)
    if key == SOURCE_AUTO:
        return available[0] if available else None
    return next((s for s in available if s.key == key), None)


def rtsp_url(source: PlaybackSource, playback_uri: str) -> str:
    """The playback URI with this integration's address, port and credentials."""
    parts = urlsplit(playback_uri)
    user = quote(source.credentials[CONF_USERNAME], safe="")
    password = quote(source.credentials[CONF_PASSWORD], safe="")
    host = source.link.endpoint.base.split("://", 1)[1].rsplit(":", 1)[0]
    query = f"?{parts.query}" if parts.query else ""
    return f"rtsp://{user}:{password}@{host}:{source.rtsp_port}{parts.path}{query}"


def ffmpeg_binary(hass: HomeAssistant) -> str:
    """The ffmpeg configured in Home Assistant, else the one on the search path."""
    manager = hass.data.get("ffmpeg")
    return getattr(manager, "binary", None) or "ffmpeg"


def ffmpeg_args(
    fmt: str,
    codec: str | None,
    *,
    target: str = "pipe:1",
    offset: float | None = None,
    duration: float | None = None,
) -> list[str]:
    """Arguments converting a program stream on stdin to ``fmt`` (not for the original)."""
    args = ["-hide_banner", "-loglevel", "error", "-f", "mpeg"]
    args += ["-fflags", "+genpts", "-i", "pipe:0"]
    if offset:
        args += ["-ss", f"{offset:.3f}"]
    if duration:
        args += ["-t", f"{duration:.3f}"]
    args += ["-map", "0:v:0", "-map", "0:a:0?"]
    if fmt == FORMAT_H264:
        args += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-vf",
            f"scale='min({H264_MAX_WIDTH},iw)':-2",
        ]
    else:
        args += ["-c:v", "copy"]
        if codec == "hevc" and fmt == FORMAT_MP4:
            args += ["-tag:v", "hvc1"]  # Safari and Apple devices only play hvc1
    args += ["-c:a", "aac", "-b:a", "64k"]
    if fmt == FORMAT_TS:
        args += ["-f", "mpegts"]
    else:
        streaming = target == "pipe:1"
        flags = "frag_keyframe+empty_moov+default_base_moof" if streaming else "+faststart"
        args += ["-movflags", flags, "-f", "mp4"]
    return [*args, "-y", target]


# Longest header (ftyp and moov) waited for before the output passes unchanged.
HEADER_LIMIT = 1024 * 1024


def with_duration(header: bytes, seconds: float) -> bytes:
    """The ftyp and moov of a fragmented MP4 with its length set to ``seconds``.

    A streamed MP4 is written before its length is known, so its header says 0 and players
    show a length that grows while the video loads. The movie (mvhd), its tracks (tkhd) and
    their media (mdhd) get the length; fragments longer than it still play on.
    """
    out = bytearray(header)
    movie_scale = 0

    def put(at: int, version: int, units: float) -> None:
        if version == 1:
            struct.pack_into(">Q", out, at, min(int(units), 2**64 - 1))
        else:
            struct.pack_into(">I", out, at, min(int(units), 2**32 - 1))

    def walk(start: int, end: int) -> None:
        nonlocal movie_scale
        position = start
        while position + 8 <= end:
            size, kind = struct.unpack_from(">I4s", out, position)
            if size < 8 or position + size > end:
                return
            body = position + 8
            if kind in (b"moov", b"trak", b"mdia"):
                walk(body, position + size)
            elif kind in (b"mvhd", b"mdhd") and size >= 32:
                version = out[body]
                # Creation and change times are 8 bytes each in version 1, else 4.
                at = body + (20 if version == 1 else 12)
                scale = struct.unpack_from(">I", out, at)[0]
                if kind == b"mvhd":
                    movie_scale = scale
                put(at + 4, version, seconds * scale)
            elif kind == b"tkhd" and size >= 32 and movie_scale:
                version = out[body]
                # After the times, the track id and 4 reserved bytes.
                put(body + (28 if version == 1 else 20), version, seconds * movie_scale)
            position += size

    walk(0, len(out))
    return bytes(out)


def header_end(data: bytes | bytearray) -> int | None:
    """Where the moov of a fragmented MP4 ends; None while it is incomplete, 0 if there is none."""
    position = 0
    while position + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, position)
        if size < 8 or kind not in (b"ftyp", b"moov", b"free"):
            return 0
        if position + size > len(data):
            return None
        position += size
        if kind == b"moov":
            return position
    return None


class DurationStamp:
    """Sets the length into the header of a streamed MP4 as it passes (see ``with_duration``)."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._held = bytearray()
        self._done = False

    def feed(self, data: bytes) -> bytes:
        """What to send on; the start is held back until the header is complete."""
        if self._done:
            return data
        self._held += data
        end = header_end(self._held)
        if end is None and len(self._held) <= HEADER_LIMIT:
            return b""
        self._done = True
        held, self._held = bytes(self._held), bytearray()
        if not end:
            return held
        return with_duration(held[:end], self.seconds) + held[end:]

    def flush(self) -> bytes:
        """What is still held back once the output ended."""
        self._done = True
        held, self._held = bytes(self._held), bytearray()
        return held


def thumbnail_args() -> list[str]:
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "mpeg",
        "-i",
        "pipe:0",
        "-map",
        "0:v:0",
        "-frames:v",
        "1",
        "-vf",
        f"scale={THUMBNAIL_WIDTH}:-2",
        "-f",
        "image2",
        "-c:v",
        "mjpeg",
        "pipe:1",
    ]


_codes: WeakKeyDictionary[IsapiLink, str | None] = WeakKeyDictionary()


async def device_code(link: IsapiLink, *, fresh: bool = False) -> str | None:
    """The verification code the device reports; cameras often leave it blank."""
    if not fresh and link in _codes:
        return _codes[link]
    try:
        reply = await link.call("GET", CLOUD_PATH)
        code = (reply.xml().text("verificationCode") or "").strip() or None
    except BridgeFault:
        code = None
    if code:
        LOG_SCRUBBER.remember(code)
    _codes[link] = code
    return code


async def unscrambler(source: PlaybackSource, head: bytes, codec: str | None) -> ProgramStream:
    """A pass-through decrypting with the first verification code that fits the recording.

    The code is checked on the first encrypted parameter set in ``head``; one that cannot be
    checked there is used as it is. Raises RecordingEncrypted if none fits.
    """
    tried: set[str] = set()
    for fresh in (False, True):
        for code in (source.code, await device_code(source.link, fresh=fresh)):
            if not code or code in tried:
                continue
            tried.add(code)
            key = crypto.cipher_key(code)
            probe = ProgramStream(key, codec)
            probe.feed(head)
            if probe.key_fits is not False:
                return TimedStream(key, codec)
    raise RecordingEncrypted


async def read_head(response: ClientResponse) -> bytes:
    head = b""
    while len(head) < HEAD_BYTES:
        chunk = await response.content.read(HEAD_BYTES - len(head))
        if not chunk:
            break
        head += chunk
    return head


def codec_at(head: bytes) -> str | None:
    """The video codec told from the first NAL unit in ``head``; None without one.

    ``inspect_head`` knows it from the parameter sets, which come with a key frame. A download
    that starts between two key frames has none at first (#134).
    """
    video = head.find(b"\x00\x00\x01\xe0")
    if video < 0 or video + 9 > len(head):
        return None
    unit = head.find(b"\x00\x00\x01", video + 9 + head[video + 8])
    if unit < 0 or unit + 5 > len(head):
        return None
    first, second = head[unit + 3], head[unit + 4]
    # The second header byte of H.265 is 1 (base layer, lowest temporal layer).
    if second == 1 and not first & 0x81 and first >> 1 in _HEVC_STARTS:
        return "hevc"
    return "h264"


async def from_picture(stream: ProgramStream, chunks: AsyncIterator[bytes]) -> tuple[bytes, float]:
    """Read ``chunks`` up to the first key frame and drop what lies before it.

    Nothing before it can be shown, but its sound would play over a black picture (#134).
    Returns the bytes from that key frame on and its playing time. Without a key frame in the
    first KEY_SEARCH_BYTES, or with one at the very start, that is all that was read, and 0.
    """
    stream.key_frames = []
    kept = bytearray()
    try:
        async for data in chunks:
            kept += data
            if stream.key_frames:
                at, seconds = stream.key_frames[0]
                if seconds > 0:
                    _LOGGER.debug("The first key frame comes %.1f s into the download", seconds)
                    return bytes(kept[at:]), seconds
                break
            if len(kept) > KEY_SEARCH_BYTES:
                break
    finally:
        stream.key_frames = None
    return bytes(kept), 0.0


async def prepare(source: PlaybackSource, head: bytes) -> tuple[MediaHead, ProgramStream]:
    """What a download is, and the pass-through for its bytes (decrypting if needed)."""
    info = recordings.inspect_head(head)
    if info.codec is None and recordings.PACK_START not in head[:4096]:
        raise NoRecording
    if info.codec is None:
        info = replace(info, codec=codec_at(head))
    if info.scrambled:
        return info, await unscrambler(source, head, info.codec)
    return info, TimedStream(codec=info.codec)


async def passed(
    stream: ProgramStream, head: bytes, response: ClientResponse
) -> AsyncIterator[bytes]:
    """All bytes of a download through ``stream``."""
    yield stream.feed(head)
    async for chunk in response.content.iter_chunked(CHUNK):
        if data := stream.feed(chunk):
            yield data
    if data := stream.flush():
        yield data


async def playable(
    stream: ProgramStream, head: bytes, response: ClientResponse, *, whole: bool
) -> AsyncIterator[bytes]:
    """A download for ffmpeg: from its first key frame on, with sound and picture in step.

    ``whole`` keeps what lies before the key frame, where a part is cut out by its time in the
    file.
    """
    chunks = passed(stream, head, response)
    if not whole:
        first, cut = await from_picture(stream, chunks)
        yield recordings.file_header(head) + first if cut else first
    async for data in chunks:
        yield data


async def headed(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """``chunks`` from the file header on, where ffmpeg looks for it."""
    first = True
    async for chunk in chunks:
        yield recordings.for_ffmpeg(chunk) if first else chunk
        first = False


@asynccontextmanager
async def open_recording(
    source: PlaybackSource, playback_uri: str, *, convert: bool = False, trimmed: bool = False
) -> AsyncIterator[tuple[MediaHead, AsyncIterator[bytes]]]:
    """Download one recorded file: what its start looks like, and all of its bytes.

    With ``convert`` the bytes are for ffmpeg to make a video of (see ``playable``); ``trimmed``
    if it cuts out a part by its time in the file.
    Raises RecordingEncrypted before any data is handed out if the recording is encrypted
    and no verification code fits.
    """
    async with recordings.open_download(source.link, playback_uri) as response:
        head = await read_head(response)
        info, stream = await prepare(source, head)
        if convert:
            yield info, in_sync(playable(stream, head, response, whole=trimmed))
        else:
            yield info, passed(stream, head, response)


async def run_ffmpeg(
    binary: str,
    args: list[str],
    chunks: AsyncIterator[bytes],
    sink: Callable[[bytes], object] | None = None,
) -> bytes:
    """Feed ``chunks`` (from the file header on) to ffmpeg and pass its output to ``sink``.

    Without a sink the output is collected and returned. The process is killed if the
    caller goes away (for example a closed browser tab).
    """
    process = await asyncio.create_subprocess_exec(
        binary,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdin is not None
    assert process.stdout is not None
    assert process.stderr is not None

    async def feed() -> None:
        try:
            async for chunk in headed(chunks):
                process.stdin.write(chunk)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # ffmpeg has what it needs (a thumbnail) or gave up
        finally:
            with suppress(BrokenPipeError, ConnectionResetError, OSError):
                process.stdin.close()

    feeder = asyncio.create_task(feed())
    collected = bytearray()
    try:
        while data := await process.stdout.read(CHUNK):
            if sink is None:
                collected += data
            else:
                result = sink(data)
                if asyncio.iscoroutine(result):
                    await result
        errors = await process.stderr.read()
        await process.wait()
        if process.returncode:
            _LOGGER.debug("ffmpeg ended with %s: %s", process.returncode, errors[-500:])
            raise NoRecording
    finally:
        feeder.cancel()
        with suppress(asyncio.CancelledError):
            await feeder
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return bytes(collected)


def trim(recording: Recording, start: datetime | None, end: datetime | None) -> tuple:
    """Offset and duration (seconds) of the wanted part within one recorded file."""
    offset = (start - recording.start).total_seconds() if start else 0.0
    offset = max(0.0, offset)
    stop = (end - recording.start).total_seconds() if end else None
    duration = stop - offset if stop is not None else None
    if duration is not None and duration >= recording.duration.total_seconds() - offset:
        duration = None
    return (offset or None), duration
