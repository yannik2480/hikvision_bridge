"""Recordings start with picture and sound together (#134)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import random

from aiohikvision.services.crypto import PTS_WRAP, ProgramStream
from homeassistant.core import HomeAssistant
import pytest

from custom_components.hikvision_bridge.runtime import playback, sessions
from custom_components.hikvision_bridge.runtime.sound_sync import SLACK, SoundSync, _ahead, _read
from custom_components.hikvision_bridge.views import recording_url
from tests.model.test_crypto import PACK, SPS, VPS
from tests.test_panel import HLS_PIPE, _script
from tests.test_playback import START, _setup, fake_ffmpeg  # noqa: F401

PPS = b"\x44\x01\xc1"
HEADER = b"IMKH" + bytes(36)
SECOND = 90000
FRAME = 3600


def _stamp(pts: int) -> bytes:
    pts %= PTS_WRAP
    return bytes(
        [
            0x21 | (pts >> 29) & 0x0E,
            pts >> 22 & 0xFF,
            0x01 | (pts >> 14) & 0xFE,
            pts >> 7 & 0xFF,
            0x01 | (pts << 1) & 0xFE,
        ]
    )


def _pes(kind: int, payload: bytes, pts: int) -> bytes:
    body = b"\x80\x80\x05" + _stamp(pts) + payload
    return b"\x00\x00\x01" + bytes([kind]) + len(body).to_bytes(2, "big") + body


def _file(frames: int, *, key_at: int = 0, off: float = 0.0, base: int = SECOND) -> bytes:
    """Frames of video with a sound packet after each, whose clock is ``off`` seconds ahead."""
    out = HEADER
    for number in range(frames):
        pts = base + number * FRAME
        nals = [VPS, SPS, PPS, b"\x26\x01key!"] if number == key_at else [b"\x02\x01next"]
        frame = b"".join(b"\x00\x00\x00\x01" + nal for nal in nals)
        out += (
            PACK + _pes(0xE0, frame, pts) + _pes(0xC0, bytes([0x55]) * 40, pts + int(off * SECOND))
        )
    return out


def _stamps(data: bytes, kind: int) -> list[int]:
    found = []
    at = data.find(PACK)
    while at < len(data):
        if data[at + 3] == 0xBA:
            at += len(PACK)
            continue
        if data[at + 3] == kind:
            found.append(_read(bytearray(data), at + 9))
        at += 6 + int.from_bytes(data[at + 4 : at + 6], "big")
    return found


def _through(data: bytes, seed: int = 1) -> bytes:
    rnd = random.Random(seed)
    sync = SoundSync()
    out = b""
    while data:
        size = rnd.randint(1, 90)
        out += sync.feed(data[:size])
        data = data[size:]
    return out + sync.flush()


@pytest.mark.parametrize("off", [0.0, -0.9, 0.9])
def test_a_recording_in_step_stays_as_it_is(off: float) -> None:
    data = _file(60, off=off)
    assert _through(data) == data


@pytest.mark.parametrize("off", [-3.5, -8.0, 8.0, -4000.0])
@pytest.mark.parametrize("base", [SECOND, PTS_WRAP - 10 * FRAME])
def test_sound_on_another_clock_moves_to_the_picture(off: float, base: int) -> None:
    data = _file(60, off=off, base=base)
    out = _through(data)
    assert len(out) == len(data)
    pictures = _stamps(out, 0xE0)
    assert pictures == _stamps(data, 0xE0)
    assert _stamps(out, 0xC0) == pictures


def test_sound_stored_in_batches_is_not_another_clock() -> None:
    """Sound written after seconds of video lies behind the latest picture, not off it."""
    video = b"".join(
        PACK + _pes(0xE0, b"\x00\x00\x00\x01\x02\x01next", n * FRAME) for n in range(125)
    )
    sound = b"".join(_pes(0xC0, bytes(40), n * FRAME) for n in range(125))
    data = HEADER + video + sound
    assert _through(data) == data


def test_sound_follows_a_jump_of_the_file_clock() -> None:
    """The clock of the file jumps back partway (#82): the sound beside it stays beside it."""
    data = _file(30, off=-8.0, base=9000 * SECOND) + _file(30, off=-8.0)[len(HEADER) :]
    out = _through(data)
    apart = [_ahead(s, p) for p, s in zip(_stamps(out, 0xE0), _stamps(out, 0xC0), strict=True)]
    assert max(abs(a) for a in apart) <= SLACK


def test_damaged_data_passes_unchanged() -> None:
    data = _file(5)[:-7] + bytes(range(256)) + b"\x00\x00\x01" + _file(5)
    assert _through(data) == data
    assert _through(b"\x00\x00") == b"\x00\x00"


def test_codec_without_parameter_sets() -> None:
    assert playback.codec_at(_file(3, key_at=2)) == "hevc"
    h264 = PACK + _pes(0xE0, b"\x00\x00\x00\x01\x41\x9a\x24", 0)
    assert playback.codec_at(h264) == "h264"
    assert playback.codec_at(PACK) is None
    assert playback.codec_at(PACK + b"\x00\x00\x01\xe0\x00") is None


async def _pieces(data: bytes, size: int = 700):
    for at in range(0, len(data), size):
        yield data[at : at + size]


async def test_starts_at_the_first_key_frame() -> None:
    stream = ProgramStream(codec="hevc")

    async def passed():
        async for piece in _pieces(_file(60, key_at=50)):
            yield stream.feed(piece)

    first, cut = await playback.from_picture(stream, passed())
    assert cut == 2.0
    assert first.startswith(PACK)
    assert VPS in first[:60]
    assert stream.key_frames is None


@pytest.mark.parametrize("key_at", [0, 99])
async def test_nothing_is_dropped_without_a_later_key_frame(key_at: int) -> None:
    data = _file(20, key_at=key_at)
    stream = ProgramStream(codec="hevc")

    async def passed():
        async for piece in _pieces(data, len(data)):
            yield stream.feed(piece)

    assert await playback.from_picture(stream, passed()) == (data, 0.0)


async def test_converted_download_starts_with_the_picture(
    hass: HomeAssistant,
    serve,
    hass_client,
    fake_ffmpeg: Path,  # noqa: F811
) -> None:
    data = _file(60, key_at=50, off=-8.0)
    _, entry = await _setup(hass, serve, data)
    uri = "rtsp://192.0.2.10:554/Streaming/tracks/101/?starttime=20261021T170000Z&endtime=20261021T171000Z&name=a&size=1000"
    client = await hass_client()

    async def got(fmt: str) -> bytes:
        reply = await client.get(recording_url(entry.entry_id, "1", "card", fmt, uri))
        assert reply.status == 200
        return await reply.read()

    converted = await got("ts")
    assert converted.startswith(HEADER + PACK)
    assert len(_stamps(converted, 0xE0)) == 10
    assert _stamps(converted, 0xC0) == _stamps(converted, 0xE0)
    # The original is the device's file, byte for byte.
    assert await got("original") == data


async def test_session_starts_at_the_first_key_frame(
    hass: HomeAssistant, serve, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _script(tmp_path, monkeypatch, HLS_PIPE)
    _, entry = await _setup(hass, serve, _file(75, key_at=50, off=-8.0))
    source = playback.pick_source(entry.runtime_data, "1", "auto")
    manager = sessions.manager(hass)
    session = await manager.start(
        source,
        (entry.entry_id, "1", "card"),
        START,
        START + timedelta(seconds=3),
        sessions.QUALITY_ORIGINAL,
        "H.265",
    )
    # The position in the video keeps pointing at the recorded time.
    assert session.start == START + timedelta(seconds=2)
    fed = (session.folder / "input").read_bytes()
    assert fed.startswith(HEADER + PACK)
    assert VPS in fed[:110]
    assert _stamps(fed, 0xC0) == _stamps(fed, 0xE0)
    await manager.stop_all()
