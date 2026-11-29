"""Recording search, day overview, download inspection and conversion arguments."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import re

from custom_components.hikvision_bridge.runtime import recordings
from custom_components.hikvision_bridge.runtime.faults import BridgeFault
from aiohikvision.isapi.wire.link import Endpoint, IsapiLink
from aiohikvision.isapi.wire.xmlview import parse
import aiohttp
from aiohttp import web
import pytest

from custom_components.hikvision_bridge.runtime import playback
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
    found, more = recordings.parse_results(parse(result(CLIPS, "MORE")), "101")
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


def test_parse_days() -> None:
    document = parse(
        "<trackDailyDistribution><dayList>"
        "<day><id>1</id><dayOfMonth>1</dayOfMonth><record>true</record></day>"
        "<day><id>2</id><dayOfMonth>2</dayOfMonth><record>false</record></day>"
        "<day><id>3</id><dayOfMonth>3</dayOfMonth><record>true</record>"
        "<recordType>time</recordType></day>"
        "</dayList></trackDailyDistribution>"
    )
    assert recordings.parse_days(document) == [1, 3]
    # A bare status answer is no calendar.
    status = parse("<ResponseStatus><statusCode>1</statusCode></ResponseStatus>")
    assert recordings.parse_days(status) is None


@pytest.mark.parametrize("page", [1, 2, None])
async def test_search_pages(serve, page: int | None) -> None:
    device = FakeDevice("camera_g3")
    device.responders[recordings.SEARCH_PATH] = searcher(CLIPS, page)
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
    searches = [w for w in device.writes if w[1] == recordings.SEARCH_PATH]
    assert "<trackID>101</trackID>" in searches[0][2]
    assert "<startTime>2026-03-01T08:00:00Z</startTime>" in searches[0][2]


def test_wall_offset_of() -> None:
    now = datetime(2026, 10, 22, 14, 27, 46, tzinfo=UTC)
    # Summer time on the wall clock although the stated zone says +01:00.
    assert recordings.wall_offset_of("2026-10-22T16:27:44+01:00", now) == timedelta(hours=2)
    assert recordings.wall_offset_of("2026-10-22T14:27:40Z", now) == timedelta(0)
    assert recordings.wall_offset_of("2026-10-22T19:57:50", now) == timedelta(hours=5, minutes=30)
    assert recordings.wall_offset_of(None, now) == timedelta(0)
    assert recordings.wall_offset_of("garbage", now) == timedelta(0)


def test_times_on_the_wall_clock() -> None:
    wall = timedelta(hours=2)
    assert recordings.parse_time("20260301T100000Z", wall) == T0
    assert recordings.parse_time("2026-03-01T10:00:00Z", wall) == T0
    # A stated offset is taken as it is.
    assert recordings.parse_time("2026-03-01T09:00:00+01:00", wall) == T0
    assert recordings.compact(T0, wall) == "20260301T100000Z"
    found, _ = recordings.parse_results(parse(result(CLIPS, "OK")), "101", wall)
    assert found[0].start == T0 - wall


async def test_search_on_the_wall_clock(serve) -> None:
    """The device takes and gives times on its wall clock, two hours ahead of UTC here."""
    device = FakeDevice("camera_g3")
    device.responders[recordings.SEARCH_PATH] = searcher(CLIPS, None)
    wall_now = datetime.now(UTC) + timedelta(hours=2)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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
    searches = [w for w in device.writes if w[1] == recordings.SEARCH_PATH]
    # The first search looks for recent recordings; without any the wall clock stays.
    assert "<startTime>2026-03-01T08:00:00Z</startTime>" in searches[-1][2]
    assert [r.start for r in found][:1] == [T0 - timedelta(hours=2)]


def test_basis_of() -> None:
    now = datetime(2026, 11, 1, 15, 48, tzinfo=UTC)
    ahead, behind = timedelta(hours=2), timedelta(hours=-5)
    # Ahead of UTC: an end in the "future" of UTC is on the wall clock, one at UTC's present
    # is a real UTC recording in progress.
    assert recordings.basis_of(now + ahead, now, ahead) is False
    assert recordings.basis_of(now - timedelta(minutes=1), now, ahead) is True
    assert recordings.basis_of(now - timedelta(hours=1), now, ahead) is None
    # Behind UTC it's the other way round.
    assert recordings.basis_of(now, now, behind) is True
    assert recordings.basis_of(now + behind, now, behind) is False
    assert recordings.basis_of(now + behind - timedelta(hours=1), now, behind) is None
    assert recordings.basis_of(None, now, ahead) is None
    assert recordings.basis_of(now, now, timedelta(0)) is None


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
    device.responders[recordings.SEARCH_PATH] = recording_now(now)
    wall_now = now + timedelta(hours=wall_hours)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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
    searches = [w for w in device.writes if w[1] == recordings.SEARCH_PATH]
    assert f"<endTime>{now:%Y-%m-%dT%H:%M:%SZ}</endTime>" in searches[-1][2]


async def test_search_on_the_wall_clock_while_recording(serve) -> None:
    """A device recording right now on its wall clock keeps the wall clock offset."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    wall = timedelta(hours=2)
    device.responders[recordings.SEARCH_PATH] = recording_now(now + wall)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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
    header = recordings.HEADER_MAGIC + b"\x01\x02" + bytes(34)
    return header + b"\x00\x00\x01\xba" + bytes(10) + (packet + nal + bytes(16)) * 3


def test_inspect_head() -> None:
    clean = recordings.inspect_head(program_stream())
    assert clean == recordings.MediaHead(header=True, codec="hevc", scrambled=False)
    assert recordings.inspect_head(program_stream(codec="h264")).codec == "h264"
    assert recordings.inspect_head(program_stream(scrambled=True)).scrambled
    assert recordings.strip_header(program_stream())[:4] == b"\x00\x00\x01\xba"
    # Downloads by time put 24 more bytes before the header.
    wrapped = b"\x00\x00\x00\x40" + bytes(16) + b"\x00\x00\x00\x28" + program_stream()
    assert recordings.inspect_head(wrapped).header
    assert recordings.strip_header(wrapped) == recordings.strip_header(program_stream())
    assert recordings.strip_header(b"\x00\x00\x01\xba") == b"\x00\x00\x01\xba"
    # ffmpeg gets the header first: it tells the audio format.
    assert recordings.file_header(wrapped) == program_stream()[:40]
    assert recordings.for_ffmpeg(wrapped) == program_stream()
    assert recordings.for_ffmpeg(program_stream()) == program_stream()
    assert recordings.file_header(b"\x00\x00\x01\xba") == b""
    assert recordings.for_ffmpeg(b"\x00\x00\x01\xba") == b"\x00\x00\x01\xba"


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
    found, _ = recordings.parse_results(parse(result(CLIPS, "OK")), "101")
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


def test_basis_from_events() -> None:
    wall = timedelta(hours=2)
    event = datetime(2026, 11, 1, 15, 48, 45, tzinfo=UTC)

    def clip(start: datetime) -> recordings.Recording:
        return recordings.Recording("101", start, start + timedelta(seconds=40), "motion", "u")

    # The clip holds the event at its real time: real UTC; shifted by the offset: wall clock.
    assert recordings.basis_from_events([clip(event - timedelta(seconds=5))], [event], wall)
    assert (
        recordings.basis_from_events([clip(event + wall - timedelta(seconds=5))], [event], wall)
        is False
    )
    # Unrelated clips or long files that hold it both ways tell nothing.
    assert recordings.basis_from_events([clip(event - timedelta(hours=1))], [event], wall) is None
    long = recordings.Recording("101", event - wall, event + wall + wall, "continuous", "u")
    assert recordings.basis_from_events([long], [event], wall) is None
    assert recordings.basis_from_events([clip(event)], [], wall) is None


def test_basis_from_events_with_many_clips() -> None:
    """Busy motion cameras: some events fit the wrong way by chance; the clear majority wins."""
    wall = timedelta(hours=2)
    events = [datetime(2026, 11, 1, 10, tzinfo=UTC) + timedelta(minutes=17 * i) for i in range(6)]

    def clip(start: datetime) -> recordings.Recording:
        return recordings.Recording("101", start, start + timedelta(seconds=20), "motion", "u")

    real = [clip(moment - timedelta(seconds=5)) for moment in events]
    # One clip happens to lie where the first event would be on the wall clock.
    chance = clip(events[0] + wall - timedelta(seconds=5))
    assert recordings.basis_from_events([*real, chance], events, wall)
    shifted = [clip(moment + wall - timedelta(seconds=5)) for moment in events]
    assert recordings.basis_from_events([*shifted, clip(events[1])], events, wall) is False
    # Evenly split: no answer.
    assert recordings.basis_from_events([*real[:3], *shifted[3:]], events, wall) is None


async def test_fixed_basis_is_not_learned(serve) -> None:
    """The clock set in the options wins over what the recordings suggest."""
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    wall = timedelta(hours=2)
    device.responders[recordings.SEARCH_PATH] = recording_now(now)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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

    device.responders[recordings.SEARCH_PATH] = respond
    wall_now = now + timedelta(hours=2)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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
    device.responders[recordings.SEARCH_PATH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)

    def searches() -> int:
        return len([w for w in device.writes if w[1] == recordings.SEARCH_PATH])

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
    device.responders[recordings.SEARCH_PATH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        await recordings.learn_basis(link, "101")
        asked = len([w for w in device.writes if w[1] == recordings.SEARCH_PATH])
        day, within = await asyncio.gather(
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
            recordings.recent_search(
                link, "101", T0 + timedelta(minutes=15), T0 + timedelta(minutes=20)
            ),
        )
    assert len([w for w in device.writes if w[1] == recordings.SEARCH_PATH]) == asked + 1
    assert [r.name for r in within] == ["b"]
    assert len(day) == 3


async def test_recent_search_shares_a_fresh_search_still_running(serve) -> None:
    """The minute refresh while the day is still searched waits for that search (issue 18)."""
    device = FakeDevice("camera_g3")
    device.responders[recordings.SEARCH_PATH] = searcher(CLIPS, len(CLIPS))
    server = await serve(device)
    async with aiohttp.ClientSession() as session:
        link = IsapiLink(
            session, Endpoint(server.host, server.port), device.username, device.password
        )
        await recordings.learn_basis(link, "101")
        asked = len([w for w in device.writes if w[1] == recordings.SEARCH_PATH])
        first, second = await asyncio.gather(
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
            recordings.recent_search(link, "101", T0, T0 + timedelta(hours=2), fresh=True),
        )
    assert len([w for w in device.writes if w[1] == recordings.SEARCH_PATH]) == asked + 1
    assert first == second
    assert len(first) == 3


async def test_recent_search_while_the_clock_is_looked_for(serve) -> None:
    """A seek during the first timeline search joins it, on the clock found (issue 18).

    It searched on its own before, and on the wall clock not yet ruled out.
    """
    device = FakeDevice("camera_g3")
    now = datetime.now(UTC).replace(microsecond=0)
    device.responders[recordings.SEARCH_PATH] = recording_now(now)
    device.responders[recordings.TIME_PATH] = lambda _m, _b: web.Response(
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
    assert len([w for w in device.writes if w[1] == recordings.SEARCH_PATH]) == 2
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
        await recordings.learn_basis(link, "101")
        device.responders[recordings.SEARCH_PATH] = flaky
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
    device.responders[recordings.SEARCH_PATH] = searcher(clips, 10)
    server = await serve(device)

    def asked() -> list[str]:
        return [w[2] for w in device.writes if w[1] == recordings.SEARCH_PATH]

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
        # Only the last minutes were asked for.
        assert f"<startTime>{now - timedelta(minutes=5):%Y-%m-%dT%H:%M:%SZ}" in asked()[-1]
        # After a while the whole day is searched again.
        monkeypatch.setattr(recordings, "FULL_SEARCH_SECONDS", 0)
        await recordings.recent_search(link, "101", day_start, day_end, fresh=True)
        assert f"<startTime>{day_start:%Y-%m-%dT%H:%M:%SZ}" in asked()[-1]
