"""Quick start of recorded playback: fast at first, then on in real time (#133)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import struct

import pytest

from custom_components.hikvision_bridge.runtime import live
from custom_components.hikvision_bridge.runtime.live import (
    LiveRelay,
    Message,
    QuickStart,
    read_message,
    without_sender_reports,
)

BYE = struct.pack("!BBHI", 0x81, 203, 1, 7)
REPORT = struct.pack("!BBH", 0x80, 200, 6) + bytes(24)


def interleaved(channel: int, packet: bytes) -> bytes:
    return b"$" + bytes([channel]) + len(packet).to_bytes(2, "big") + packet


def video(seconds: float, kind: int = 96) -> bytes:
    stamp = (0xFFFF0000 + int(seconds * 90000)) & 0xFFFFFFFF  # wraps soon after the start
    return interleaved(0, struct.pack("!BBHII", 0x80, kind, 1, stamp, 7) + b"\x02\x01video")


@asynccontextmanager
async def recorder(on_play, expected: float = 600, login: bool = True):
    """A recorder whose ``on_play(number, writer)`` sends the video; yields a playing relay."""
    requests: list[Message] = []
    tasks: set[asyncio.Task] = set()
    broke: list[bool] = []

    async def handle(reader, writer):
        tasks.add(asyncio.current_task())
        plays = 0
        sending = None
        try:
            while True:
                msg = await read_message(reader)
                requests.append(msg)
                headers = [("CSeq", msg.get("CSeq")), ("Session", "test")]
                method, body, line = msg.line.split()[0], b"", "RTSP/1.0 200 OK"
                if not login:
                    line = "RTSP/1.0 401 Unauthorized"
                    headers.append(("WWW-Authenticate", 'Digest realm="DVR", nonce="abc"'))
                elif method == "DESCRIBE":
                    body = (
                        b"v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
                        b"a=control:trackID=1\r\nm=audio 0 RTP/AVP 0\r\na=control:trackID=2\r\n"
                    )
                elif method == "SETUP":
                    headers.append(("Transport", msg.get("Transport")))
                writer.write(Message(line, headers, body).encode())
                if method == "PLAY" and login:
                    plays += 1
                    if sending is not None:
                        sending.cancel()
                    sending = asyncio.create_task(on_play(plays, writer))
                    tasks.add(sending)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    quick = QuickStart(expected, lambda: broke.append(True))
    port = server.sockets[0].getsockname()[1]
    relay = LiveRelay("127.0.0.1", port, "101", "user", "pass", None, quick=quick)
    url = await relay.start()
    local = relay.server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", local)
    try:
        yield relay, quick, url, reader, writer, requests, broke
    finally:
        writer.close()
        await relay.close()
        server.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def ask(reader, writer, number: int, line: str, *headers) -> Message:
    writer.write(Message(f"{line} RTSP/1.0", [("CSeq", str(number)), *headers]).encode())
    reply = await asyncio.wait_for(read_message(reader), 5)
    assert isinstance(reply, Message)
    return reply


async def play(url, reader, writer) -> Message:
    described = await ask(reader, writer, 1, f"DESCRIBE {url}")
    assert b"m=audio" in described.body  # only decrypting leaves the sound out
    transport = ("Transport", "RTP/AVP/TCP;unicast;interleaved=0-1")
    await ask(reader, writer, 2, f"SETUP {url}/trackID=1", transport)
    transport = ("Transport", "RTP/AVP/TCP;unicast;interleaved=2-3")
    await ask(reader, writer, 3, f"SETUP {url}/trackID=2", transport)
    headers = [("Range", "npt=0.000-"), ("Session", "test")]
    return await ask(reader, writer, 4, f"PLAY {url}/", *headers)


async def rest(reader) -> list:
    """All that comes until the relay ends the connection."""
    found = []
    try:
        while True:
            found.append(await asyncio.wait_for(read_message(reader), 5))
    except (asyncio.IncompleteReadError, ConnectionError):
        return found


async def test_fast_until_the_lead_then_real_time(socket_enabled) -> None:
    done = asyncio.Event()

    async def on_play(number, writer):
        if number == 1:
            for second in range(int(live.QUICK_LEAD) + 5):
                writer.write(interleaved(1, REPORT) + video(second))
                writer.write(video(9000, kind=112))  # metadata runs on a clock of its own
        else:
            writer.write(video(live.QUICK_LEAD + 5) + interleaved(1, REPORT + BYE))
            await writer.drain()
            done.set()
            writer.close()

    async with recorder(on_play) as (_, quick, url, reader, writer, requests, broke):
        await play(url, reader, writer)
        got = await rest(reader)
        assert done.is_set()
        plays = [r for r in requests if r.line.startswith("PLAY")]
        assert [p.get("Rate-Control") for p in plays] == ["no", ""]
        assert [p.get("Range") for p in plays] == ["npt=0.000-", ""]
        assert plays[1].get("Session") == "test"
        # Neither the answer to the relay's own request nor sender reports reach ffmpeg.
        assert all(isinstance(item, bytes) for item in got)
        assert [item[4:] for item in got if item[1] == 1] == [BYE]
        assert [i for i in got if i[5] == 96] == [
            video(second) for second in range(int(live.QUICK_LEAD) + 6)
        ]
        assert live.QUICK_LEAD <= quick.slowed <= live.QUICK_LEAD + 2  # one second per frame
        assert not broke


async def test_device_playing_in_real_time_is_left_alone(socket_enabled) -> None:
    async def on_play(number, writer):
        for tenth in range(8):
            writer.write(video(tenth / 10))
            await asyncio.sleep(0.05)
        writer.close()

    async with recorder(on_play, expected=1) as (_, quick, url, reader, writer, requests, broke):
        await play(url, reader, writer)
        assert len(await rest(reader)) == 8
        assert len([r for r in requests if r.line.startswith("PLAY")]) == 1
        assert quick.slowed is None
        assert not broke  # it was near its end


@pytest.mark.parametrize("how", ["closes", "falls silent", "starts over", "stays fast"])
async def test_device_that_does_not_cope(socket_enabled, monkeypatch, caplog, how) -> None:
    monkeypatch.setattr(live, "QUICK_IDLE", 0.3)

    async def on_play(number, writer):
        if how in ("closes", "falls silent"):
            writer.write(video(0) + video(1))
            if how == "closes":
                await writer.drain()
                writer.close()
        elif number == 1:
            for second in range(int(live.QUICK_LEAD) + 2):
                writer.write(video(second))
        elif how == "starts over":
            writer.write(video(0))
        else:
            for second in range(int(live.QUICK_LEAD), int(live.QUICK_LIMIT) + 5):
                writer.write(video(second))

    caplog.set_level(logging.WARNING)
    async with recorder(on_play) as (_, quick, url, reader, writer, _requests, broke):
        await play(url, reader, writer)
        await rest(reader)
        assert quick.broke
        assert broke == [True]
    assert not caplog.records  # the playback starts again without it


async def test_a_viewer_leaving_says_nothing_about_the_device(socket_enabled) -> None:
    async def on_play(number, writer):
        writer.write(video(0) + video(1))

    async with recorder(on_play) as (relay, _, url, reader, writer, _requests, broke):
        await play(url, reader, writer)
        await read_message(reader)
        writer.close()
        for _ in range(100):
            if not relay.tasks:
                break
            await asyncio.sleep(0.02)
        assert not relay.tasks
        assert not broke


async def test_refused_login_is_told_apart(socket_enabled) -> None:
    async def on_play(number, writer):
        raise AssertionError

    async with recorder(on_play, login=False) as (relay, _, url, reader, writer, requests, broke):
        writer.write(Message(f"DESCRIBE {url} RTSP/1.0", [("CSeq", "1")]).encode())
        assert await rest(reader) == []
        assert relay.denied
        assert len(requests) == 2
        assert not broke


async def test_a_slow_reader_does_not_hold_the_device_back(socket_enabled) -> None:
    """A recorder ends a playback whose data is not taken at once."""
    sent = asyncio.Event()
    size = 60000

    async def on_play(number, writer):
        for part in range(400):  # 24 MB, far more than the sockets hold
            head = struct.pack("!BBHII", 0x80, 96, part, 90000 + part * 900, 7)
            writer.write(interleaved(0, head + bytes(size)))
            await writer.drain()
        sent.set()

    async with recorder(on_play) as (_, _quick, url, reader, writer, _requests, broke):
        await play(url, reader, writer)
        await asyncio.wait_for(sent.wait(), 10)  # nothing was read here meanwhile
        assert len(await asyncio.wait_for(read_message(reader), 5)) == size + 16
        assert not broke


def test_sender_reports_are_cut_out() -> None:
    assert without_sender_reports(interleaved(1, REPORT)) is None
    assert without_sender_reports(interleaved(1, REPORT + BYE)) == interleaved(1, BYE)
    assert without_sender_reports(interleaved(1, BYE)) == interleaved(1, BYE)
