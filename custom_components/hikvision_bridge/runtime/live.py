"""Loopback RTSP relay for Hikvision-encrypted H.264 video and quick playback starts, over TCP.

Only marked NAL units are decrypted. RTP timestamps and sequence numbers are kept;
Home Assistant's normal stream worker handles playback, without transcoding here.
Protocol references (MIT): dsameendra/sentinel-eye tools/NOTES.md and
matthewdeaves/homebridge-hikvision-dvr lib/hikcrypt.js. No vendor SDK is loaded.

Recorded video comes in real time over RTSP, so a player waits for the whole stretch up to the
next key frame before it has anything to show (#133). With a ``QuickStart`` the relay asks the
device to send as fast as it can (``Rate-Control: no``, from ONVIF replay) and, once the video
is QUICK_LEAD ahead, lets it go on in real time with a second PLAY. Devices that do not know
the header play in real time from the start. A recorder ends a playback whose reader falls
behind, so the relay takes the data at once and holds what ffmpeg has not read yet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
import re
import secrets
import time
from urllib.parse import urlsplit, urlunsplit

from aiohikvision.auth.digest import Signer, build_signer, parse_challenges, pick
from aiohikvision.isapi.wire.scrub import LOG_SCRUBBER, scrubbed_logger
from aiohikvision.services.crypto import cipher_key
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_LOGGER = scrubbed_logger(__name__)
TIMEOUT = 20
MAX_NAL = 4 * 1024 * 1024
MAX_BODY = 64 * 1024
# Seconds of video a quick start fetches ahead of real time.
QUICK_LEAD = 20.0
# Lead at which a device that was asked to slow down evidently did not.
QUICK_LIMIT = 60.0
# A device sending as fast as it can that falls silent for this long ended the playback.
QUICK_IDLE = 4.0
# How close to its end a playback counts as complete.
QUICK_END = 3.0
# Video of a quick start held back for ffmpeg, in bytes.
QUICK_HELD = 64 * 1024 * 1024
# CSeq of the relay's own request, far above those ffmpeg counts up to.
OWN_CSEQ = "900001"
RTCP_SENDER_REPORT = 200
_STREAM_URL = re.compile(r'(?:rtsp://[^\s/;,"<>]+)?/Streaming/[^\s;,"<>]*', re.IGNORECASE)


class LiveError(Exception):
    """A protocol error with a message containing no device-supplied text."""


class LiveRejected(LiveError):
    """The code, the login or its scheme cannot work; retrying would only risk a lockout."""


class LoginRefused(LiveRejected):
    """The device refused the login itself."""


class QuickStart:
    """How the quick start of one playback of ``expected`` seconds goes.

    ``broke`` once the device did not cope with it: it stopped early, refused to go on in real
    time or started over. ``on_broke`` hears of it; the playback has to start again without.
    """

    def __init__(self, expected: float, on_broke: Callable[[], None] | None = None) -> None:
        self.expected = expected
        self.on_broke = on_broke
        self.broke = False
        self.media = 0.0  # seconds of video received
        self.slowed: float | None = None  # ``media`` when asked to go on in real time
        self._began: float | None = None
        self._first = 0
        self._played = 0.0

    def fail(self) -> None:
        if not self.broke:
            self.broke = True
            if self.on_broke is not None:
                self.on_broke()

    def began(self) -> None:
        """PLAY was sent."""
        self._played = time.monotonic()

    @property
    def fetching(self) -> bool:
        """Whether video came and the device may still be sending as fast as it can."""
        return self._began is not None and self.slowed is None

    @property
    def complete(self) -> bool:
        return self.media >= self.expected - QUICK_END

    def video(self, stamp: int) -> bool:
        """Note the RTP time stamp of a video packet; True when it is time to slow down."""
        now = time.monotonic()
        if self._began is None:
            self._began, self._first = now, stamp
            _LOGGER.debug("Playback over RTSP: first video after %.1f s", now - self._played)
            return False
        ticks = (stamp - self._first) & 0xFFFFFFFF
        media = (ticks - 0x100000000 if ticks & 0x80000000 else ticks) / 90000
        if self.slowed is None:
            self.media = max(self.media, media)
            if self.media - (now - self._began) < QUICK_LEAD:
                return False
            self.slowed = self.media
            _LOGGER.debug(
                "Playback over RTSP: %.1f s of video in %.1f s, going on in real time",
                self.media,
                now - self._began,
            )
            return True
        if self.media < self.slowed + 1 and media < self.slowed - 2:
            raise LiveError("The device started the playback over")
        self.media = max(self.media, media)
        if self.media - (now - self._began) > QUICK_LIMIT:
            raise LiveError("The device did not go on in real time")
        return False


@dataclass
class Message:
    line: str
    headers: list[tuple[str, str]]
    body: bytes = b""

    def get(self, name: str) -> str:
        return next((v for k, v in self.headers if k.lower() == name.lower()), "")

    def encode(self) -> bytes:
        headers = [(k, v) for k, v in self.headers if k.lower() != "content-length"]
        headers.append(("Content-Length", str(len(self.body))))
        return (
            self.line + "\r\n" + "\r\n".join(f"{k}: {v}" for k, v in headers) + "\r\n\r\n"
        ).encode() + self.body


async def read_message(
    reader: asyncio.StreamReader, idle_seconds: float = TIMEOUT
) -> Message | bytes:
    """One bounded RTSP message or one complete interleaved RTP/RTCP frame."""
    async with asyncio.timeout(idle_seconds):
        first = await reader.readexactly(1)
        if first == b"$":
            head = await reader.readexactly(3)
            return first + head + await reader.readexactly(int.from_bytes(head[1:], "big"))
        head = first + await reader.readuntil(b"\r\n\r\n")
        lines = head.decode("utf-8").split("\r\n")
        headers = [tuple(line.split(":", 1)) for line in lines[1:] if line]
        headers = [(k.strip(), v.strip()) for k, v in headers]
        msg = Message(lines[0], headers)
        size = int(msg.get("Content-Length") or 0)
        if not 0 <= size <= MAX_BODY:
            raise LiveError("RTSP body exceeds limit")
        msg.body = await reader.readexactly(size)
        return msg


def without_sender_reports(frame: bytes) -> bytes | None:
    """An interleaved RTCP frame without its sender reports; None if nothing else is in it.

    They tie the video to the clock on the wall, which does not run along with video sent
    faster, and ffmpeg would move its time stamps by them. The goodbye at the end stays.
    """
    packets, kept, at = frame[4:], b"", 0
    while at + 4 <= len(packets):
        size = (int.from_bytes(packets[at + 2 : at + 4], "big") + 1) * 4
        if packets[at + 1] != RTCP_SENDER_REPORT:
            kept += packets[at : at + size]
        at += size
    return frame[:2] + len(kept).to_bytes(2, "big") + kept if kept else None


class H264Decryptor:
    """Reassemble encrypted FU-A NALs, decrypt, then retain their RTP packetization."""

    def __init__(self, code: str) -> None:
        # ECB is the device's existing wire format, not a choice of encryption for new data.
        self.cipher = Cipher(algorithms.AES(cipher_key(code)), modes.ECB())  # noqa: S305
        self.parts: list[tuple[bytes, int, int]] = []
        self.size = 0
        self.identity: bytes | None = None
        self.sequence = 0
        self.header = 0
        self.encrypted = False

    def nal(self, data: bytes) -> bytes:
        # H.264 encrypted wrapper: copied header + AES(original NAL) + clear tail.
        count = min(4096, (len(data) - 1) // 16 * 16)
        if count < 16:
            # No full AES block, so nothing is encrypted (#112). If the wrapper still puts its
            # copy of the header in front, the header is there twice (a PPS as 68 68 ..) and
            # no frame decodes ("No dts"); drop the copy. A unit without it stays as it is.
            if len(data) > 1 and data[0] == data[1]:
                return data[1:]
            return data
        plain = self.cipher.decryptor().update(data[1 : 1 + count])
        if plain[0] != data[0]:
            raise LiveRejected("Live verification code does not fit the encrypted stream")
        return plain + data[1 + count :]

    def feed(self, frame: bytes) -> list[bytes]:
        packet = frame[4:]
        if len(packet) < 12 or packet[0] >> 6 != 2:
            raise LiveError("Invalid RTP packet")
        offset = 12 + (packet[0] & 15) * 4
        flagged = False
        if packet[0] & 16:
            if offset + 4 > len(packet):
                raise LiveError("Invalid RTP extension")
            flagged = packet[offset : offset + 2] == b"\x40\x00"
            offset += 4 + int.from_bytes(packet[offset + 2 : offset + 4], "big") * 4
        end = len(packet)
        if packet[0] & 32:
            padding = packet[-1]
            if not padding or padding > end - offset:
                raise LiveError("Invalid RTP padding")
            end -= padding
        if offset > end:
            raise LiveError("Invalid RTP payload offset")
        if offset == end:
            return [frame]  # Some DVRs send empty RTP packets during recorded playback.
        kind = packet[offset] & 31
        if kind != 28:
            self.parts.clear()
            if not flagged:
                return [frame]
            payload = packet[offset:end]
            if 1 <= kind <= 23:
                payload = self.nal(payload)
            elif kind == 24:  # STAP-A: each NAL has its own length and wrapper.
                result = bytearray(payload[:1])
                at = 1
                while at < len(payload):
                    if at + 2 > len(payload):
                        raise LiveError("Truncated H.264 aggregation")
                    size = int.from_bytes(payload[at : at + 2], "big")
                    at += 2
                    if not size or at + size > len(payload):
                        raise LiveError("Invalid H.264 aggregation")
                    nal = self.nal(payload[at : at + size])
                    result += len(nal).to_bytes(2, "big") + nal
                    at += size
                payload = bytes(result)
            else:
                raise LiveError("Unsupported encrypted H.264 packetization")
            return [self._frame(frame, offset, end, payload)]
        if end - offset < 3:
            raise LiveError("Truncated H.264 fragment")
        start, finish = packet[offset + 1] & 128, packet[offset + 1] & 64
        sequence = int.from_bytes(packet[2:4], "big")
        identity = packet[4:12]  # timestamp + SSRC
        if start:
            self.parts.clear()
            self.size = 1
            self.header = (packet[offset] & 224) | (packet[offset + 1] & 31)
            self.encrypted = flagged
            self.identity = identity
        elif not self.parts or identity != self.identity or sequence != (self.sequence + 1) % 65536:
            self.parts.clear()
            return []  # Drop incomplete NAL, resume at the next start fragment.
        self.sequence = sequence
        self.parts.append((frame, offset, end))
        self.size += end - offset - 2
        if self.size > MAX_NAL or len(self.parts) > 8192:
            self.parts.clear()
            raise LiveError("Live H.264 unit exceeds limit")
        if not finish:
            return []
        parts, self.parts = self.parts, []
        if not self.encrypted:
            return [part[0] for part in parts]
        data = bytes([self.header]) + b"".join(f[4 + at + 2 : 4 + end] for f, at, end in parts)
        # FU headers already contain the reconstructed NAL header.
        data = self.nal(data)[1:]
        result = []
        at = 0
        for f, offset, end in parts:
            count = min(end - offset - 2, len(data) - at)
            if count <= 0:
                raise LiveError("Invalid encrypted H.264 fragmentation")
            payload = f[4 + offset : 4 + offset + 2] + data[at : at + count]
            result.append(self._frame(f, offset, end, payload))
            at += count
        return result

    @staticmethod
    def _frame(frame: bytes, offset: int, end: int, payload: bytes) -> bytes:
        packet = frame[4 : 4 + offset] + payload + frame[4 + end :]
        return frame[:2] + len(packet).to_bytes(2, "big") + packet


class LiveRelay:
    """One fixed upstream stream, reachable only on loopback with a random path token."""

    def __init__(
        self,
        host: str,
        port: int,
        stream_id: str,
        username: str,
        password: str,
        code: str | None,
        *,
        resource_path: str | None = None,
        on_failure: Callable[[], None] | None = None,
        quick: QuickStart | None = None,
    ) -> None:
        self.host, self.port = host, port
        address = f"[{host}]" if ":" in host else host
        resource = (
            resource_path if resource_path is not None else f"/Streaming/Channels/{stream_id}"
        )
        self.upstream = f"rtsp://{address}:{port}{resource}"
        self.username, self.password, self.code = username, password, code
        self.token = secrets.token_urlsafe(32)
        LOG_SCRUBBER.remember(*filter(None, (code, self.token)))
        self.quick = quick
        self.denied = False  # the device refused the login
        self.server: asyncio.Server | None = None
        self.tasks: set[asyncio.Task] = set()
        self.url = ""
        self.failure: str | None = None
        self.on_failure = on_failure
        self.lock = asyncio.Lock()
        self.closing = False

    async def start(self) -> str:
        async with self.lock:
            if self.closing:
                raise LiveError("Live relay has been unloaded")
            if self.server is None:
                self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
                port = self.server.sockets[0].getsockname()[1]
                self.url = f"rtsp://127.0.0.1:{port}/{self.token}"
        return self.url

    async def close(self) -> None:
        self.closing = True
        server, self.server = self.server, None
        if server:
            server.close()
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if server:
            await server.wait_closed()

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if self.closing or self.failure or len(self.tasks) >= 2:
            writer.close()
            return
        self.tasks.add(task)
        remote: asyncio.StreamWriter | None = None
        pumps: list[asyncio.Task] = []
        try:
            # Authenticate the local path before opening any DVR connection.
            first = await read_message(reader)
            if not isinstance(first, Message) or not self._valid_uri(first.line.split()[1]):
                raise LiveError("Invalid local live-stream URL")
            async with asyncio.timeout(TIMEOUT):
                upstream_reader, remote = await asyncio.open_connection(self.host, self.port)
            if self.quick is not None:
                # Above this ffmpeg's pace holds the device back, as without a relay.
                writer.transport.set_write_buffer_limits(high=QUICK_HELD)
            state = _Session(self, writer, remote)
            await state.request(first)
            pumps = [
                asyncio.create_task(state.requests(reader)),
                asyncio.create_task(state.responses(upstream_reader)),
            ]
            done, _ = await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
            for finished in done:
                finished.result()
        except LiveRejected as err:
            # Terminal: refuse further connections until the entry reloads, so a wrong
            # login is not retried into a lockout. The callback raises a repair issue.
            first_failure = self.failure is None
            self.failure = str(err)
            self.denied = isinstance(err, LoginRefused)
            self._stopped(err)
            if first_failure and self.on_failure is not None:
                self.on_failure()
        except LiveError as err:
            if self.quick is not None:
                self.quick.fail()
            self._stopped(err)
        except (
            OSError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            UnicodeError,
            ValueError,
            IndexError,
        ):
            _LOGGER.debug("Relayed RTSP connection closed")
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            for connection in (remote, writer):
                if connection:
                    connection.close()
                    with suppress(OSError):
                        await connection.wait_closed()
            self.tasks.discard(task)

    def _stopped(self, err: LiveError) -> None:
        if self.quick is not None:
            # The playback starts again without the quick start.
            _LOGGER.debug("Quick start of a playback stopped: %s", err)
        else:
            _LOGGER.warning("Encrypted live stream stopped: %s", err)

    def rewrite_urls(self, text: str) -> str:
        """Map only this stream's path, independent of the device's advertised authority."""
        scope = urlsplit(self.upstream).path.rstrip("/")

        def local(match: re.Match[str]) -> str:
            parts = urlsplit(match[0])
            if parts.path.lower() != scope.lower() and not parts.path.lower().startswith(
                scope.lower() + "/"
            ):
                return match[0]
            suffix = parts.path[len(scope) :]
            return self.url + suffix + (f"?{parts.query}" if parts.query else "")

        return _STREAM_URL.sub(local, text)

    def target(self, uri: str) -> str:
        """Keep configured host/port and append track paths before the time query."""
        upstream, local = urlsplit(self.upstream), urlsplit(uri)
        suffix = local.path[len(urlsplit(self.url).path) :]
        path = upstream.path.rstrip("/") + suffix if suffix else upstream.path
        return urlunsplit(
            (upstream.scheme, upstream.netloc, path, local.query or upstream.query, "")
        )

    def _valid_uri(self, uri: str) -> bool:
        return uri == self.url or uri.startswith((self.url + "/", self.url + "?"))


class _Session:
    def __init__(
        self,
        relay: LiveRelay,
        local: asyncio.StreamWriter,
        remote: asyncio.StreamWriter,
    ) -> None:
        self.relay, self.local, self.remote = relay, local, remote
        self.signer: Signer | None = None
        self.pending: dict[str, tuple[Message, bool, bool]] = {}
        self.video_channel: int | None = None
        self.video_type: int | None = None  # RTP payload type of the video
        self.play: Message | None = None
        self.leaving = False  # ffmpeg ended the playback
        self.decryptor: H264Decryptor | None = None

    async def request(self, msg: Message, *, stale_retry: bool = False) -> None:
        method, uri, version = msg.line.split()
        if version != "RTSP/1.0" or not self.relay._valid_uri(uri):
            raise LiveError("Invalid local RTSP request")
        if method not in {
            "OPTIONS",
            "DESCRIBE",
            "SETUP",
            "PLAY",
            "PAUSE",
            "GET_PARAMETER",
            "TEARDOWN",
        }:
            raise LiveError("Unsupported RTSP method")
        if method == "SETUP" and "RTP/AVP/TCP" not in msg.get("Transport").upper():
            # 461 lets clients that try UDP first (ffmpeg, e.g. HomeKit) retry over TCP.
            reply = Message("RTSP/1.0 461 Unsupported Transport", [("CSeq", msg.get("CSeq"))])
            self.local.write(reply.encode())
            await self.local.drain()
            return
        target = self.relay.target(uri)
        headers = [(k, v) for k, v in msg.headers if k.lower() not in {"authorization", "host"}]
        self.leaving = self.leaving or method == "TEARDOWN"
        quick = self.relay.quick
        if method == "PLAY" and quick is not None and msg.get("CSeq") != OWN_CSEQ:
            headers.append(("Rate-Control", "no"))
            self.play = msg
            quick.began()
        if self.signer:
            headers.append(("Authorization", self.signer.authorization(method, target)))
        self.pending[msg.get("CSeq")] = (msg, self.signer is not None, stale_retry)
        if len(self.pending) > 8:
            raise LiveError("Too many pending RTSP requests")
        self.remote.write(Message(f"{method} {target} RTSP/1.0", headers, msg.body).encode())
        await self.remote.drain()

    async def requests(self, reader: asyncio.StreamReader) -> None:
        while True:
            msg = await read_message(reader, idle_seconds=120)
            if isinstance(msg, bytes):
                self.remote.write(msg)  # Receiver reports / RTCP.
                await self.remote.drain()
            else:
                await self.request(msg)

    async def _slow_down(self) -> None:
        """Let the playback go on in real time from where it is: PLAY without a range."""
        assert self.play is not None
        headers = [(k, v) for k, v in self.play.headers if k.lower() not in {"cseq", "range"}]
        await self.request(Message(self.play.line, [("CSeq", OWN_CSEQ), *headers]))

    async def _next(self, reader: asyncio.StreamReader) -> Message | bytes:
        """The next message of the device; one ending a quick start early is noted."""
        quick = self.relay.quick
        fetching = quick is not None and quick.fetching
        try:
            return await read_message(reader, QUICK_IDLE if fetching else TIMEOUT)
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            if quick is not None and fetching and not quick.complete and not self.leaving:
                _LOGGER.debug("The device ended a quick start after %.1f s of video", quick.media)
                quick.fail()
            raise

    async def _paced(self, quick: QuickStart, frame: bytes) -> bytes | None:
        """Follow the pace of a quick start; returns ``frame`` as ffmpeg gets it."""
        if frame[1] & 1:
            return without_sender_reports(frame)
        if (
            len(frame) >= 16
            and frame[5] & 127 == self.video_type
            and quick.video(int.from_bytes(frame[8:12], "big"))
        ):
            await self._slow_down()
        return frame

    async def responses(self, reader: asyncio.StreamReader) -> None:
        quick = self.relay.quick
        while True:
            msg = await self._next(reader)
            if isinstance(msg, bytes):
                if quick is not None:
                    paced = await self._paced(quick, msg)
                    if paced is None:
                        continue
                    msg = paced
                frames = (
                    self.decryptor.feed(msg)
                    if self.decryptor is not None and msg[1] == self.video_channel
                    else [msg]
                )
                for frame in frames:
                    self.local.write(frame)
                await self.local.drain()
                continue
            request, signed, stale_retry = self.pending.pop(msg.get("CSeq"), (None, False, False))
            status = msg.line.split()[1]
            if status == "401":
                challenge = pick(
                    parse_challenges([v for k, v in msg.headers if k.lower() == "www-authenticate"])
                )
                if signed and not (
                    challenge
                    and challenge.scheme == "digest"
                    and challenge.stale
                    and not stale_retry
                ):
                    raise LoginRefused(
                        "DVR rejected live-stream credentials; reload after correcting them"
                    )
                if challenge is None or request is None:
                    raise LiveError("Unsupported RTSP authentication challenge")
                if challenge.scheme != "digest":
                    # RTSP is plain text: Basic would send the password readable on the network.
                    raise LiveRejected("DVR offered only Basic authentication over plain RTSP")
                self.signer = build_signer(self.relay.username, self.relay.password, challenge)
                await self.request(request, stale_retry=signed)
                continue
            if msg.get("CSeq") == OWN_CSEQ:
                if status != "200":
                    raise LiveError("The device refused to go on in real time")
                continue  # ffmpeg did not ask for this.
            if status.startswith("3"):
                raise LiveError("RTSP redirects are not supported")
            if request and request.line.startswith("DESCRIBE ") and status == "200":
                sdp = msg.body.decode()
                # Only H.264 is decrypted. Other codecs retain their original RTP/SDP,
                # so clear H.265 still plays if metadata described the codec incorrectly.
                session, *tracks = sdp.split("m=")
                video = next((t for t in tracks if t.startswith("video ")), None)
                if video is None:
                    raise LiveError("No live video track")
                if match := re.match(r"video \d+ RTP/AVP (\d+)", video):
                    self.video_type = int(match[1])
                if self.relay.code and "H264/90000" in video.upper():
                    self.decryptor = H264Decryptor(self.relay.code)
                    # Encrypted audio is outside this implementation.
                    msg.body = (session + "m=" + video).encode()
                else:
                    self.decryptor = None
            if request and request.line.startswith("SETUP ") and status == "200":
                match = re.search(r"interleaved=(\d+)-(\d+)", msg.get("Transport"))
                if not match:
                    raise LiveError("DVR did not accept interleaved TCP transport")
                self.video_channel = int(match[1])
            # Absolute track URLs, Content-Base and RTP-Info must point back at this relay.
            msg.headers = [(k, self.relay.rewrite_urls(v)) for k, v in msg.headers]
            msg.body = self.relay.rewrite_urls(msg.body.decode()).encode()
            self.local.write(msg.encode())
            await self.local.drain()
