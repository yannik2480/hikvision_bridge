"""Sound and picture of a recording on one clock (#134).

A recorded program stream carries time stamps for its pictures and its sound. Where a camera
counts them on two clocks they drift apart while it runs: after days the sound of a file lies
seconds before the picture recorded with it. Played by these time stamps the sound starts alone
and the picture follows seconds later. ffmpeg only evens out differences from 10 s on.

Packets lie in the file in the order they were recorded, so sound far away in time from the
picture next to it is on another clock. It is moved to the picture; anything else stays as it is.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from aiohikvision.isapi.wire.scrub import scrubbed_logger
from aiohikvision.services.crypto import PTS_WRAP

_LOGGER = scrubbed_logger(__name__)

_START_CODE = b"\x00\x00\x01"
# Sound this far (90 kHz) outside the pictures so far is on another clock.
SLACK = 135000  # 1.5 s


def _read(raw: bytearray, at: int) -> int:
    return (
        ((raw[at] >> 1) & 0x07) << 30
        | raw[at + 1] << 22
        | (raw[at + 2] >> 1) << 15
        | raw[at + 3] << 7
        | raw[at + 4] >> 1
    )


def _write(raw: bytearray, at: int, value: int) -> None:
    """Set a time stamp; its marker bits and the four bits before it stay."""
    raw[at] = raw[at] & 0xF1 | (value >> 29) & 0x0E
    raw[at + 1] = value >> 22 & 0xFF
    raw[at + 2] = (value >> 14) & 0xFE | raw[at + 2] & 0x01
    raw[at + 3] = value >> 7 & 0xFF
    raw[at + 4] = (value << 1) & 0xFE | raw[at + 4] & 0x01


def _ahead(value: int, base: int) -> int:
    """How far ``value`` lies after ``base``, negative before it (time stamps wrap)."""
    return (value - base + PTS_WRAP // 2) % PTS_WRAP - PTS_WRAP // 2


class SoundSync:
    """Passes a decrypted program stream through, with sound on another clock moved.

    Every byte comes out again, in order; only time stamps of sound packets change. ``shift``
    is what is added to them now (90 kHz).
    """

    def __init__(self) -> None:
        self.shift = 0
        self._buffer = bytearray()
        self._latest: int | None = None  # time stamp of the picture before
        self._span = 0  # playing time of the pictures so far

    def feed(self, data: bytes) -> bytes:
        self._buffer += data
        done = self._walk()
        out = bytes(self._buffer[:done])
        del self._buffer[:done]
        return out

    def flush(self) -> bytes:
        out = bytes(self._buffer)
        self._buffer.clear()
        return out

    def _walk(self) -> int:
        """Look at the whole packets buffered; returns where the first incomplete one starts."""
        buffer = self._buffer
        at = 0
        while len(buffer) - at >= 6:
            kind = buffer[at + 3]
            if buffer[at : at + 3] != _START_CODE or kind < 0xB9:
                # Not a packet (the file header, damaged data): on to the next start code.
                found = buffer.find(_START_CODE, at + 1)
                at = found if found >= 0 else len(buffer) - 2
                continue
            if kind == 0xB9:
                size = 4
            elif kind == 0xBA:
                if len(buffer) - at < 14:
                    break
                size = 14 + (buffer[at + 13] & 0x07) if buffer[at + 4] >> 6 == 1 else 12
            else:
                size = 6 + int.from_bytes(buffer[at + 4 : at + 6], "big")
            if len(buffer) - at < size:
                break
            media = 0xC0 <= kind <= 0xEF and size >= 14 and buffer[at + 6] >> 6 == 2
            if media and buffer[at + 7] & 0x80:
                if kind >= 0xE0:
                    self._picture(_read(buffer, at + 9))
                else:
                    self._sound(at + 9)
            at += size
        return min(at, len(buffer))

    def _picture(self, pts: int) -> None:
        step = _ahead(pts, self._latest) if self._latest is not None else 0
        # Frame order steps back a little; the clock of the file jumping starts a new count (#82).
        if step >= 0:
            self._span += step
        elif step < -SLACK:
            self._span = 0
        self._latest = pts

    def _sound(self, at: int) -> None:
        if self._latest is None:
            return
        pts = _read(self._buffer, at)
        ahead = _ahead((pts + self.shift) % PTS_WRAP, self._latest)
        if not -self._span - SLACK <= ahead <= SLACK:
            self.shift = _ahead(self._latest, pts)
            _LOGGER.debug(
                "The sound of this recording lies %.1f s off its picture; moved to it",
                -self.shift / 90000,
            )
        if self.shift:
            _write(self._buffer, at, (pts + self.shift) % PTS_WRAP)


async def in_sync(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """``chunks`` of a decrypted program stream, with their sound on the clock of the picture."""
    sync = SoundSync()
    async for chunk in chunks:
        if data := sync.feed(chunk):
            yield data
    if data := sync.flush():
        yield data
