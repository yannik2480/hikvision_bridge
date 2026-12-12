"""Recording search, day overview, download inspection and conversion arguments."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import re

from aiohikvision.isapi.wire.link import Endpoint, IsapiLink
from aiohikvision.isapi.wire.xmlview import XmlNode, parse
from aiohikvision.media.program_stream import HEADER_MAGIC
from aiohikvision.parsers.media import SEARCH, TIME, parse_search
import aiohttp
from aiohttp import web
import pytest

from custom_components.hikvision_bridge.runtime import playback, recordings
from custom_components.hikvision_bridge.runtime.faults import BridgeFault
from tests.fakedevice import FakeDevice

T0 = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)


def match(start: datetime, minutes: int, kind: str, name: str, track: str = "101") -> str:
    end = start + timedelta(minutes=minutes)
    uri = (
        f"rtsp://192.0.2.10:554/Streaming/tracks/{track}/?starttime={recordings.compact(start)}"
        f"&amp;endtime={recordings.compact(end)}&amp;name={name}&amp;size=1000"
    )
    return (
        f"<searchMatchItem><trackID>{track}</trackID><timeSpan>"
        f"<startTime>{start:%Y-%m-%dT%H:%M:%SZ}</startTime>"
        f"<endTime>{end:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan>"
        "<mediaSegmentDescriptor><contentType>video</contentType><codecType>H.264-BP</codecType>"
        f"<playbackURI>{uri}</playbackURI><lockStatus>unlock</lockStatus><name>{name}</name>"
        "</mediaSegmentDescriptor><metadataMatches>"
        f"<metadataDescriptor>recordType.meta.hikvision.com/{kind}</metadataDescriptor>"
        "</metadataMatches></searchMatchItem>"
    )


def result(items: list[str], status: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<CMSearchResult version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
        f"<responseStatus>true</responseStatus><responseStatusStrg>{status}</responseStatusStrg>"
        f"<numOfMatches>{len(items)}</numOfMatches><matchList>{''.join(items)}</matchList>"
        "</CMSearchResult>"
    )


def parse_results(
    document: XmlNode, wall: timedelta = timedelta(0)
) -> tuple[list[recordings.Recording], bool]:
    """A page of a search as the Bridge sees its recordings, and whether more follow."""
    found, more = parse_search(document, wall)
    return [recordings.from_library(item, "101") for item in found], more


CLIPS = [
    match(T0, 10, "timing", "a"),
    match(T0 + timedelta(minutes=10), 10, "timing", "b"),
    match(T0 + timedelta(minutes=25), 1, "motion", "c"),
]


def searcher(items: list[str], page: int | None) -> callable:
    """Search answers paging by position, or everything at once (page None) with MORE."""

    def respond(_method: str, body: str) -> web.Response:
        if page is None:
            return web.Response(text=result(items, "MORE"), content_type="application/xml")
        position = int(re.search(r"<searchResultPostion>(\d+)", body)[1])
        chunk = items[position : position + page]
        more = position + page < len(items)
        return web.Response(
            text=result(chunk, "MORE" if more else "OK"), content_type="application/xml"
        )

    return respond


def test_parse_results() -> None:
    found, more = parse_results(parse(result(CLIPS, "MORE")))
    assert more
    assert [r.kind for r in found] == ["continuous", "continuous", "motion"]
    first = found[0]
    assert first.start == T0
    assert first.duration == timedelta(minutes=10)
    assert first.name == "a"
    assert first.size == 1000
    assert "&endtime=" in first.playback_uri


def test_kinds_and_times() -> None:
    assert recordings.kind_of("recordType.meta.std-cgi.com/VMD") == "motion"
    assert recordings.kind_of("recordType.meta.hikvision.com/AlarmInput") == "alarm"
    assert recordings.kind_of("recordType.meta.hikvision.com/lineDetection") == "event"
    assert recordings.kind_of("continuous") == "continuous"
    assert recordings.kind_of("recordType.meta.hikvision.com/unheard") == "other"
    assert recordings.kind_of(None) == "other"
    assert recordings.parse_time("20260301T080000Z") == T0
    assert recordings.parse_time("2026-03-01T09:00:00+01:00") == T0
    assert recordings.parse_time("2026-03-01T08:00:00") == T0
    assert recordings.parse_time("garbage") is None
    assert recordings.track_of("2") == "201"


@pytest.mark.parametrize("page", [1, 2, None])
async def test_search_pages(serve, page: int | None) -> None:
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(CLIPS, page)
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        found = await recordings.search(link, "101", T0, T0 + timedelta(hours=1))
        # Only recordings overlapping the period.
        later = await recordings.search(
            link, "101", T0 + timedelta(minutes=15), T0 + timedelta(minutes=20)
        )
    assert [r.name for r in found] == ["a", "b", "c"]
    assert [r.name for r in later] == ["b"]
    searches = [w for w in device.writes if w[1] == SEARCH]
    assert "<trackID>101</trackID>" in searches[0][2]
    assert "<startTime>2026-03-01T08:00:00Z</startTime>" in searches[0][2]


def test_times_on_the_wall_clock() -> None:
    wall = timedelta(hours=2)
    assert recordings.parse_time("20260301T100000Z", wall) == T0
    assert recordings.parse_time("2026-03-01T10:00:00Z", wall) == T0
    # A stated offset is taken as it is.
    assert recordings.parse_time("2026-03-01T09:00:00+01:00", wall) == T0
    assert recordings.compact(T0, wall) == "20260301T100000Z"
    found, _ = parse_results(parse(result(CLIPS, "OK")), wall)
    assert found[0].start == T0 - wall


async def test_search_on_the_wall_clock(serve) -> None:
    """The device takes and gives times on its wall clock, two hours ahead of UTC here."""
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(CLIPS, None)
    wall_now = datetime.now(UTC) + timedelta(hours=2)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{wall_now:%Y-%m-%dT%H:%M:%S}+01:00</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        start = T0 - timedelta(hours=2)
        found = await recordings.search(link, "101", start, start + timedelta(hours=1))
    searches = [w for w in device.writes if w[1] == SEARCH]
    # The first search looks for recent recordings; without any the wall clock stays.
    assert "<startTime>2026-03-01T08:00:00Z</startTime>" in searches[-1][2]
    assert [r.start for r in found][:1] == [T0 - timedelta(hours=2)]


def recording_now(now: datetime) -> callable:
    """Search answers of a device that records continuously, with times literally in UTC."""
    items = [match(now - timedelta(minutes=10 * (n + 1)), 10, "timing", f"r{n}") for n in range(6)]

    def respond(_method: str, body: str) -> web.Response:
        start = datetime.strptime(re.search(r"<startTime>([^<]+)", body)[1], "%Y-%m-%dT%H:%M:%SZ")
        end = datetime.strptime(re.search(r"<endTime>([^<]+)", body)[1], "%Y-%m-%dT%H:%M:%SZ")
        start, end = start.replace(tzinfo=UTC), end.replace(tzinfo=UTC)
        chosen = [
            item
            for n, item in enumerate(items)
            if now - timedelta(minutes=10 * (n + 1)) < end
            and now - timedelta(minutes=10 * n) > start
        ]
        return web.Response(text=result(chosen, "OK"), content_type="application/xml")

    return respond


@pytest.mark.parametrize("wall_hours", [2, -5])
async def test_search_in_real_utc(serve, wall_hours: int) -> None:
    """Older cameras give real UTC although their wall clock is ahead or behind (issue 19)."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    device.responders[SEARCH] = recording_now(now)
    wall_now = now + timedelta(hours=wall_hours)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{wall_now:%Y-%m-%dT%H:%M:%S}</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        found = await recordings.search(link, "101", now - timedelta(minutes=30), now)
        assert await recordings.wall_offset(link) == timedelta(0)
    assert [r.end for r in found] == [now - timedelta(minutes=20), now - timedelta(minutes=10), now]
    searches = [w for w in device.writes if w[1] == SEARCH]
    assert f"<endTime>{now:%Y-%m-%dT%H:%M:%SZ}</endTime>" in searches[-1][2]


async def test_search_on_the_wall_clock_while_recording(serve) -> None:
    """A device recording right now on its wall clock keeps the wall clock offset."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    wall = timedelta(hours=2)
    device.responders[SEARCH] = recording_now(now + wall)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{now + wall:%Y-%m-%dT%H:%M:%S}</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        found = await recordings.search(link, "101", now - timedelta(minutes=30), now)
        assert await recordings.wall_offset(link) == wall
    assert found[-1].end == now


def program_stream(*, scrambled: bool = False, codec: str = "hevc") -> bytes:
    """IMKH header, a pack header and video packets as the devices write them."""
    flags = 0xAC if scrambled else 0x8C
    nal = b"\x00\x00\x00\x01\x40\x01" if codec == "hevc" else b"\x00\x00\x00\x01\x67\x64"
    packet = b"\x00\x00\x01\xe0\x00\x20" + bytes([flags, 0x80, 0x05]) + b"\x21\x00\x01\x00\x01"
    header = HEADER_MAGIC + b"\x01\x02" + bytes(34)
    return header + b"\x00\x00\x01\xba" + bytes(10) + (packet + nal + bytes(16)) * 3


def test_ffmpeg_args() -> None:
    copy = playback.ffmpeg_args("mp4", "hevc")
    assert copy[copy.index("-c:v") + 1] == "copy"
    assert "hvc1" in copy
    assert "frag_keyframe+empty_moov+default_base_moof" in copy
    assert copy[-1] == "pipe:1"
    assert "hvc1" not in playback.ffmpeg_args("mp4", "h264")
    # Program streams from the recorder may lack time stamps on some packets.
    assert copy[copy.index("-fflags") + 1] == "+genpts"
    assert copy.index("-fflags") < copy.index("-i")
    saved = playback.ffmpeg_args("mp4", "hevc", target="/media/x.mp4", offset=5, duration=10)
    assert "+faststart" in saved
    assert saved[saved.index("-ss") + 1] == "5.000"
    assert saved[saved.index("-t") + 1] == "10.000"
    assert saved[-1] == "/media/x.mp4"
    h264 = playback.ffmpeg_args("h264", "hevc")
    assert h264[h264.index("-c:v") + 1] == "libx264"
    assert "hvc1" not in h264
    ts = playback.ffmpeg_args("ts", "hevc")
    assert ts[ts.index("-f", ts.index("-c:v")) + 1] == "mpegts"


def test_trim() -> None:
    found, _ = parse_results(parse(result(CLIPS, "OK")))
    first = found[0]
    assert playback.trim(first, T0 + timedelta(minutes=2), T0 + timedelta(minutes=5)) == (
        120.0,
        180.0,
    )
    # A period covering the whole file needs no cut.
    assert playback.trim(first, T0 - timedelta(minutes=1), T0 + timedelta(hours=1)) == (
        None,
        None,
    )


async def test_fixed_basis_is_not_learned(serve) -> None:
    """The clock set in the options wins over what the recordings suggest."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    wall = timedelta(hours=2)
    device.responders[SEARCH] = recording_now(now)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{now + wall:%Y-%m-%dT%H:%M:%S}</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        recordings.fix_basis(link, False)
        await recordings.search(link, "101", now - timedelta(minutes=30), now)
        assert await recordings.wall_offset(link) == wall
        recordings.fix_basis(link, None)
        await recordings.search(link, "101", now - timedelta(minutes=30), now)
        assert await recordings.wall_offset(link) == timedelta(0)
        recordings.fix_basis(link, False)
        assert await recordings.wall_offset(link) == wall


async def test_motion_recordings_in_real_utc(serve) -> None:
    """A camera recording only on motion, in real UTC, learns it from the motion events."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    event = now - timedelta(hours=1)
    clip = match(event - timedelta(seconds=5), 1, "VMD", "m")

    def respond(_method: str, body: str) -> web.Response:
        start = re.search(r"<startTime>([^<]+)", body)[1]
        end = re.search(r"<endTime>([^<]+)", body)[1]
        wanted = f"{event - timedelta(seconds=5):%Y-%m-%dT%H:%M:%SZ}"
        chosen = [clip] if start <= wanted <= end else []
        return web.Response(text=result(chosen, "OK"), content_type="application/xml")

    device.responders[SEARCH] = respond
    wall_now = now + timedelta(hours=2)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{wall_now:%Y-%m-%dT%H:%M:%S}+02:00</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        recordings.note_event(link, event)
        found = await recordings.search(link, "101", now - timedelta(hours=2), now)
        assert await recordings.wall_offset(link) == timedelta(0)
    assert [r.start for r in found] == [event - timedelta(seconds=5)]


async def test_recent_search_reuses_a_search_of_the_span(serve) -> None:
    """A seek after the timeline search of its day asks the device no more."""
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)

    def searches() -> int:
        return len([w for w in device.writes if w[1] == SEARCH])

    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        day = await recordings.recent_search(
            link, "101", T0 - timedelta(hours=8), T0 + timedelta(hours=16), fresh=True
        )
        asked = searches()
        within = await recordings.recent_search(
            link, "101", T0 + timedelta(minutes=15), T0 + timedelta(minutes=20)
        )
        assert searches() == asked
        # Only the recordings of the span, as the device would have answered.
        assert [r.name for r in within] == ["b"]
        assert [r.name for r in day] == ["a", "b", "c"]
        # A span reaching beyond the one searched, and a fresh search, ask the device.
        await recordings.recent_search(link, "101", T0, T0 + timedelta(days=2))
        assert searches() == asked + 1
        await recordings.recent_search(
            link, "101", T0 + timedelta(minutes=15), T0 + timedelta(minutes=20), fresh=True
        )
        assert searches() == asked + 2
        # Another track is searched on its own.
        await recordings.recent_search(link, "201", T0, T0 + timedelta(minutes=5))
        assert searches() == asked + 3


async def test_recent_search_shares_a_running_search(serve) -> None:
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        await recordings._service(link).learn_basis("101")
        asked = len([w for w in device.writes if w[1] == SEARCH])
        day, within = await asyncio.gather(
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
            recordings.recent_search(
                link, "101", T0 + timedelta(minutes=15), T0 + timedelta(minutes=20)
            ),
        )
    assert len([w for w in device.writes if w[1] == SEARCH]) == asked + 1
    assert [r.name for r in within] == ["b"]
    assert len(day) == 3


async def test_recent_search_shares_a_fresh_search_still_running(serve) -> None:
    """The minute refresh while the day is still searched waits for that search (issue 18)."""
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        await recordings._service(link).learn_basis("101")
        asked = len([w for w in device.writes if w[1] == SEARCH])
        first, second = await asyncio.gather(
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
        )
    assert len([w for w in device.writes if w[1] == SEARCH]) == asked + 1
    assert first == second
    assert len(first) == 3


async def test_recent_search_while_the_clock_is_looked_for(serve) -> None:
    """A seek during the first timeline search joins it, on the clock found (issue 18).

    It searched on its own before, and on the wall clock not yet ruled out.
    """
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    device.responders[SEARCH] = recording_now(now)
    device.responders[TIME] = lambda _m, _b: web.Response(
        text=f"<Time><localTime>{now + timedelta(hours=2):%Y-%m-%dT%H:%M:%S}</localTime></Time>",
        content_type="application/xml",
    )
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        day, seek = await asyncio.gather(
            recordings.recent_search(
                link, "101", now - timedelta(hours=2), now + timedelta(hours=22), fresh=True
            ),
            recordings.recent_search(
                link, "101", now - timedelta(minutes=25), now - timedelta(minutes=15)
            ),
        )
        assert await recordings.wall_offset(link) == timedelta(0)
    # One search to find the clock, one of the day.
    assert len([w for w in device.writes if w[1] == SEARCH]) == 2
    assert len(day) == 6
    assert [r.name for r in seek] == ["r2", "r1"]


async def test_recent_search_forgets_a_failed_search(serve) -> None:
    device = FakeDevice("camera_g3")
    calls = 0

    def flaky(method: str, body: str) -> web.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return web.Response(status=500, text="busy")
        return searcher(CLIPS, len(CLIPS))(method, body)

    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        await recordings._service(link).learn_basis("101")
        device.responders[SEARCH] = flaky
        with pytest.raises(BridgeFault):
            await recordings.recent_search(link, "101", T0, T0 + timedelta(hours=1))
        found = await recordings.recent_search(link, "101", T0, T0 + timedelta(hours=1))
    assert len(found) == 3


async def test_recent_search_of_today_asks_only_for_its_last_minutes(
    serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The minute refresh of today's timeline adds the newest recordings to the day's."""
    now = datetime.now(UTC).replace(microsecond=0)
    day_start, day_end = now - timedelta(hours=2), now + timedelta(hours=22)
    clips = [
        match(now - timedelta(minutes=90), 10, "motion", "a"),
        match(now - timedelta(minutes=3), 5, "motion", "b"),
    ]
    device = FakeDevice("camera_g3")
    device.responders[SEARCH] = searcher(clips, 10)
    server = await serve(device)

    def asked() -> list[str]:
        return [w[2] for w in device.writes if w[1] == SEARCH]

    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        first = await recordings.recent_search(link, "101", day_start, day_end, fresh=True)
        assert [r.name for r in first] == ["a", "b"]
        # A new recording, and the one in progress got longer.
        clips[1] = match(now - timedelta(minutes=3), 7, "motion", "b")
        clips.append(match(now + timedelta(minutes=1), 1, "motion", "c"))
        updated = await recordings.recent_search(link, "101", day_start, day_end, fresh=True)
        assert [r.name for r in updated] == ["a", "b", "c"]
        assert updated[1].end == now + timedelta(minutes=4)
        # Only the last minutes were asked for, counted from the search (a little after ``now``).
        start = asked()[-1].split("<startTime>")[1].split("<")[0]
        late = datetime.fromisoformat(start) - (now - timedelta(minutes=5))
        assert timedelta(0) <= late < timedelta(seconds=30)
        # After a while the whole day is searched again.
        monkeypatch.setattr(recordings, "FULL_SEARCH_SECONDS", 0)
        await recordings.recent_search(link, "101", day_start, day_end, fresh=True)
        assert f"<startTime>{day_start:%Y-%m-%dT%H:%M:%SZ}" in asked()[-1]


@pytest.mark.parametrize(
    ("descriptor", "kind"),
    [
        ("CMR", "continuous"),
        ("http://www.hikvision.com/2026/VMD", "motion"),
        ("faceDetection", "event"),
        ("humanRecognition", "event"),
        ("vehicleDetection", "event"),
        ("eventTrigger", "event"),
        ("unknownThing", "other"),
        (None, "other"),
    ],
)
def test_the_kind_of_a_recording(descriptor: str | None, kind: str) -> None:
    assert recordings.kind_of(descriptor) == kind
