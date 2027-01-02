"""Panel and card backend: camera list, timeline, playback sessions and their files."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
import logging
from pathlib import Path
import re
import stat

from aiohikvision.isapi.wire.xmlview import parse
from aiohikvision.parsers.media import DAYS, DOWNLOAD
from aiohikvision.services.crypto import ProgramStream
from aiohttp import web
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest

from custom_components.hikvision_bridge.const import DOMAIN, OPT_HIDDEN_CHANNELS
from custom_components.hikvision_bridge.runtime import identity, playback, recordings, sessions
from custom_components.hikvision_bridge.runtime.discovery import CLOUD_PATH
from tests.conftest import device_entry
from tests.fakedevice import FakeDevice
from tests.model.test_crypto import CODE, PACK, VPS, _packets, recording
from tests.model.test_recordings import CLIPS as MODEL_CLIPS, T0, parse_results, result
from tests.test_playback import START, ezviz, recorded

HLS = (
    '#!/bin/sh\nfor last; do :; done\necho "$@" > "$(dirname "$last")/args"\n'
    'printf x > "$(dirname "$last")/seg0.m4s"\n'
    "printf '#EXTM3U\\n#EXTINF:2.0,\\nseg0.m4s\\n' > \"$last\"\nexec sleep 30\n"
)
PANEL_SCRIPT = (
    Path(__file__).parent.parent / "custom_components" / "hikvision_bridge" / "frontend"
) / "hikvision-bridge.js"
BUSY = '#!/bin/sh\necho "method PLAY failed: 453 Not Enough Bandwidth" >&2\nexit 1\n'
# Keeps what arrives on stdin, then writes one segment.
HLS_PIPE = (
    '#!/bin/sh\nfor last; do :; done\ndir="$(dirname "$last")"\necho "$@" > "$dir/args"\n'
    'cat > "$dir/input"\nprintf x > "$dir/seg00000.m4s"\n'
    "printf '#EXTM3U\\n#EXTINF:2.0,\\nseg00000.m4s\\n' > \"$last\"\nexec sleep 30\n"
)


def _script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    script = tmp_path / "ffmpeg"
    script.write_text(body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(playback, "ffmpeg_binary", lambda _hass: str(script))


def _over_rtsp(hass: HomeAssistant, args: str) -> bool:
    """Whether ffmpeg plays from the relay, and the relay the recorder's track at a time."""
    (session,) = sessions.manager(hass).sessions.values()
    return (
        "rtsp://127.0.0.1:" in args
        and session.relay is not None
        and "/Streaming/tracks/101/?starttime=" in session.relay.upstream
    )


def _found() -> list[recordings.Recording]:
    return parse_results(parse(result(MODEL_CLIPS, "OK")))[0]


def test_stretches_join_adjacent_recordings() -> None:
    joined = sessions.stretches(_found())
    assert [(s.start, s.end) for s in joined] == [
        (T0, T0 + timedelta(minutes=20)),
        (T0 + timedelta(minutes=25), T0 + timedelta(minutes=26)),
    ]
    assert joined[1].kinds == {"motion"}


def test_locate() -> None:
    found = _found()
    inside = T0 + timedelta(minutes=5)
    assert sessions.locate(found, inside) == (inside, T0 + timedelta(minutes=20))
    # In a gap playback continues with the next recording.
    assert sessions.locate(found, T0 + timedelta(minutes=21)) == (
        T0 + timedelta(minutes=25),
        T0 + timedelta(minutes=26),
    )
    assert sessions.locate(found, T0 + timedelta(hours=1)) is None


def test_hls_args(tmp_path: Path) -> None:
    original = sessions.hls_args("rtsp://x", sessions.QUALITY_ORIGINAL, "H.265", tmp_path)
    assert original[original.index("-c:v") + 1] == "copy"
    assert "hvc1" in original
    # A connection that sends nothing ends ffmpeg instead of waiting without a message.
    assert original[original.index("-timeout") + 1] == str(sessions.RTSP_TIMEOUT)
    assert original[-1] == str(tmp_path / sessions.PLAYLIST)
    compatible = sessions.hls_args("rtsp://x", sessions.QUALITY_COMPATIBLE, "H.265", tmp_path)
    assert compatible[compatible.index("-c:v") + 1] == "libx264"
    assert "hvc1" not in compatible
    piped = sessions.hls_args(sessions.PIPE, sessions.QUALITY_ORIGINAL, "hevc", tmp_path)
    assert piped[piped.index("-i") - 5 : piped.index("-i") + 2] == [
        "mpeg",
        "-fflags",
        "+genpts",
        "-analyzeduration",
        "2000000",
        "-i",
        sessions.PIPE,
    ]
    # RTSP streams carry their time stamps: nothing is made up for them.
    assert "+genpts" not in original
    assert "hvc1" in piped
    assert "-rtsp_transport" not in piped
    assert piped[piped.index("-hls_segment_filename") + 1] == str(tmp_path / "seg%05d.m4s")
    assert "-ss" not in piped
    # A channel with audio off still announces an audio track over RTSP that sends nothing.
    assert "-allowed_media_types" not in original
    silent = sessions.hls_args("rtsp://x", sessions.QUALITY_ORIGINAL, "H.264", tmp_path, False)
    assert silent[silent.index("-allowed_media_types") + 1] == "video"
    assert silent.index("-allowed_media_types") < silent.index("-i")
    assert "-allowed_media_types" not in sessions.hls_args(
        sessions.PIPE, sessions.QUALITY_ORIGINAL, "h264", tmp_path, False
    )


def _keyed(parameters: bytes, key: bytes, other: bytes) -> tuple[bytes, dict[int, int]]:
    """A recorded file with a frame every 2 s and a key frame every 4 s, and where they start."""
    data = b"IMKH" + bytes(36)
    keys: dict[int, int] = {}
    for second in range(0, 16, 2):
        if second % 4 == 0:
            keys[second] = len(data)
            frame = b"\x00\x00\x00\x01" + parameters + b"\x00\x00\x00\x01" + key
        else:
            frame = b"\x00\x00\x00\x01" + other
        data += PACK + _packets(frame + bytes(range(1, 200)), False, 90000 * second)
    return data, keys


async def _fed(stream: ProgramStream, data: bytes):
    for at in range(0, len(data), 333):
        yield stream.feed(data[at : at + 333])
    yield stream.flush()


@pytest.mark.parametrize(
    ("codec", "parameters", "key", "other"),
    [
        ("hevc", VPS, b"\x26\x01", b"\x02\x01"),
        ("h264", b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a"),
    ],
)
async def test_skipped_starts_at_key_frame(
    codec: str, parameters: bytes, key: bytes, other: bytes
) -> None:
    """The part before the last key frame ahead of the wanted time never reaches ffmpeg."""
    data, keys = _keyed(parameters, key, other)
    stream = ProgramStream(codec=codec)
    chunks = _fed(stream, data)
    first, cut = await sessions.skipped(stream, chunks, 10)
    assert cut == 8
    rest = b"".join([chunk async for chunk in chunks])
    assert first + rest == data[keys[8] :]
    assert stream.key_frames is None

    # Wanted before the first key frame: the file plays from that frame.
    stream = ProgramStream(codec=codec)
    first, cut = await sessions.skipped(stream, _fed(stream, data[: keys[4]]), 1)
    assert cut == 0
    assert first.startswith(data[keys[0] : keys[0] + 50])


async def test_skipped_without_key_frames() -> None:
    data = (
        b"IMKH"
        + bytes(36)
        + PACK
        + _packets(b"\x00\x00\x00\x01\x02\x01" + bytes(range(1, 99)), False, 0)
    )
    stream = ProgramStream(codec="hevc")
    first, cut = await sessions.skipped(stream, _fed(stream, data), 10)
    assert cut == 0
    assert first == recordings.strip_header(data)


def test_covering() -> None:
    found = _found()
    assert sessions.covering(found, T0 + timedelta(minutes=15)).name == "b"
    assert sessions.covering(found, T0 + timedelta(minutes=10)).name == "b"
    # In a gap, the next file.
    assert sessions.covering(found, T0 + timedelta(minutes=21)).name == "c"
    assert sessions.covering(found, T0 + timedelta(hours=1)) is None


def test_covering_overlapping_files() -> None:
    """#86: back-to-back events record overlapping files; the later one is not cut short."""

    def file(name: str, start: int, end: int) -> recordings.Recording:
        at = T0 + timedelta(seconds=start), T0 + timedelta(seconds=end)
        return recordings.Recording("101", *at, "event", f"rtsp://x/{name}", name)

    found = [file("one", 0, 28), file("two", 25, 44), file("three", 60, 70)]
    # The start of the second file lies in the first: the second plays, to its end.
    assert sessions.covering(found, T0 + timedelta(seconds=25)).name == "two"
    assert sessions.covering(found, T0 + timedelta(seconds=10)).name == "one"
    assert sessions.covering(found, T0 + timedelta(seconds=28)).name == "two"
    assert sessions.covering(found, T0 + timedelta(seconds=50)).name == "three"


def test_played_seconds() -> None:
    playlist = "#EXTM3U\n#EXTINF:4.0,\nseg00000.m4s\n#EXTINF:3.5,\nseg00001.m4s\n#EXTINF:4,\nseg00002.m4s\n"
    assert sessions.played_seconds(playlist, -1) == 0
    assert sessions.played_seconds(playlist, 1) == 7.5
    assert sessions.played_seconds(playlist, 9) == 11.5


@pytest.mark.parametrize(
    ("errors", "scrambled", "reason"),
    [
        ("Could not find codec parameters (dimensions not set)", True, "playback_encrypted"),
        ("Could not find codec parameters (dimensions not set)", False, "playback_unreadable"),
        ("pipe:0: Invalid data found when processing input", False, "playback_unreadable"),
        ("method PLAY failed: 453 Not Enough Bandwidth", False, "playback_busy"),
        ("method SETUP failed: 500 (Internal Server Error)", False, "playback_busy"),
        ("method DESCRIBE failed: 401 Unauthorized", False, "playback_auth"),
        ("Connection refused", False, "playback_failed"),
    ],
)
def test_reason(errors: str, scrambled: bool, reason: str) -> None:
    assert sessions._reason(errors, scrambled) == reason


async def _setup(hass: HomeAssistant, serve, data: bytes = b"", overrides: dict | None = None):
    """Without data the device refuses nothing but sends no video: playback uses RTSP."""
    device = FakeDevice("camera_g3")
    recorded(device, data)
    device.overrides.update(overrides or {})
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "media_source", {})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return device, entry


async def test_cameras_and_timeline(hass: HomeAssistant, serve, hass_ws_client) -> None:
    _, entry = await _setup(hass, serve)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/cameras"})
    answer = await client.receive_json()
    assert answer["success"]
    [camera] = answer["result"]["cameras"]
    assert camera["entry_id"] == entry.entry_id
    assert camera["channel_id"] == "1"
    assert camera["sources"] == ["card"]
    assert camera["live"]
    # The detection sensors with their kinds, for the symbols on the preview (#140).
    assert "motion" in camera["events"].values()
    assert all(hass.states.get(entity_id) is not None for entity_id in camera["events"])

    period = {"start": (START - timedelta(minutes=5)).isoformat(), "end": START.isoformat()}
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/timeline",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "start": (START - timedelta(minutes=5)).isoformat(),
            "end": (START + timedelta(hours=1)).isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"]
    timeline = answer["result"]
    assert timeline["source"] == "card"
    assert [r["kind"] for r in timeline["recordings"]] == ["continuous", "motion"]
    assert all(r["token"] for r in timeline["recordings"])
    # No detection sensor has fired; the motion file of the recorder still marks its cause.
    [marker] = timeline["events"]
    assert marker["kind"] == "motion"
    assert marker["entity_id"] == "recorder:motion"
    assert marker["read"] is True
    assert marker["start"] == timeline["recordings"][1]["start"]

    # Detection sensors map to their plain kind, so the panel finds a colour and symbol for each.
    from custom_components.hikvision_bridge.websocket import _event_entities  # noqa: PLC0415

    kinds = set(_event_entities(hass, entry.runtime_data, "1").values())
    assert kinds
    assert not any(k.startswith("_") or "__" in k for k in kinds)
    assert "motion" in kinds

    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/timeline", "entry_id": "nope", "channel_id": "1", "source": "auto"}
        | period
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"

    # The device calendar lists only today.
    today = dt_util.now()
    days = {"type": f"{DOMAIN}/days", "channel_id": "1", "source": "auto", "year": today.year}
    await client.send_json_auto_id(days | {"entry_id": entry.entry_id, "month": today.month})
    answer = await client.receive_json()
    assert answer["success"]
    assert answer["result"] == {"days": [today.day]}
    await client.send_json_auto_id(
        days | {"entry_id": entry.entry_id, "channel_id": "9", "month": 1}
    )
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_timeline_markers_from_the_recorder_log(
    hass: HomeAssistant, serve, hass_ws_client
) -> None:
    """A recorder that records around the clock has its detections in the log only."""
    from tests.test_event_log import item  # noqa: PLC0415

    def stamp(minutes: int) -> str:
        return f"{START + timedelta(minutes=minutes):%Y-%m-%dT%H:%M:%SZ}"

    answer = (
        '<CMSearchResult version="1.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
        "<responseStatus>true</responseStatus><responseStatusStrg>OK</responseStatusStrg>"
        "<matchList>"
        + item("Alarm/motionStart/1", stamp(10))
        + item("Alarm/motionStop/1", stamp(11))
        + item("Alarm/motionStart/2", stamp(10))
        + item("Alarm/motionStop/2", stamp(12))
        + "</matchList></CMSearchResult>"
    )
    seen: list[str] = []

    def log(_method: str, body: str) -> web.Response:
        seen.append(body)
        return web.Response(text=answer, content_type="application/xml")

    device, entry = await _setup(hass, serve)
    device.responders["/ISAPI/ContentMgmt/logSearch"] = log
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/timeline",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "start": (START - timedelta(minutes=5)).isoformat(),
            "end": (START + timedelta(hours=1)).isoformat(),
        }
    )
    answer_ws = await client.receive_json()
    assert answer_ws["success"]
    events = answer_ws["result"]["events"]
    # Channel 1 only; the person the log names wins over the plain motion file at 30 min.
    assert [(e["kind"], e["entity_id"], e["read"]) for e in events if e["start"] < stamp(20)] == [
        ("target_human", "recorder:target_human", True)
    ]
    assert seen
    assert "log.std-cgi.com/Alarm" in seen[0]


async def _nvr(hass: HomeAssistant, serve):
    device = FakeDevice("nvr")
    server = await serve(device)
    entry = device_entry(server, device)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_cameras_use_the_names_given_in_home_assistant(
    hass: HomeAssistant, serve, hass_ws_client
) -> None:
    entry = await _nvr(hass, serve)
    profile = entry.runtime_data.profile
    client = await hass_ws_client(hass)

    async def names() -> dict[str, str]:
        await client.send_json_auto_id({"type": f"{DOMAIN}/cameras"})
        answer = await client.receive_json()
        assert answer["success"]
        return {c["channel_id"]: c["name"] for c in answer["result"]["cameras"]}

    hardware = profile.channels["1"].name
    assert (await names())["1"] == hardware

    # A name given to the channel's device wins; renames apply without a restart.
    devices = dr.async_get(hass)
    device = devices.async_get_device_by_identifier(
        identity.entity_device_identifier(profile, "1"), entry.entry_id
    )
    devices.async_update_device(device.id, name_by_user="Porteiro")
    assert (await names())["1"] == "Porteiro"

    # Without one, the name of the camera entity counts.
    devices.async_update_device(device.id, name_by_user=None)
    entities = er.async_get(hass)
    entity_id = entities.async_get_entity_id(
        Platform.CAMERA, DOMAIN, identity.entity_uid(profile, "1", "stream_1")
    )
    assert entity_id is not None
    entities.async_update_entity(entity_id, name="Rua")
    assert (await names())["1"] == "Rua"

    entities.async_update_entity(entity_id, name=None)
    assert (await names())["1"] == hardware


async def test_hidden_cameras_leave_the_panel_list(
    hass: HomeAssistant, serve, hass_ws_client
) -> None:
    entry = await _nvr(hass, serve)
    client = await hass_ws_client(hass)

    async def cameras(**extra) -> list[str]:
        await client.send_json_auto_id({"type": f"{DOMAIN}/cameras"} | extra)
        answer = await client.receive_json()
        assert answer["success"]
        return [c["channel_id"] for c in answer["result"]["cameras"]]

    all_channels = await cameras()
    assert "2" in all_channels

    form = await hass.config_entries.options.async_init(entry.entry_id)
    field = next(v for k, v in form["data_schema"].schema.items() if k == OPT_HIDDEN_CHANNELS)
    labels = [o["label"] for o in field.config["options"]]
    assert f"2: {entry.runtime_data.profile.channels['2'].name}" in labels
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {OPT_HIDDEN_CHANNELS: ["2"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[OPT_HIDDEN_CHANNELS] == ["2"]

    assert await cameras() == [c for c in all_channels if c != "2"]
    # The dashboard card still finds the hidden camera.
    assert await cameras(include_hidden=True) == all_channels

    # A cleared selection comes back empty, and the browser may leave the field out.
    form = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(form["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[OPT_HIDDEN_CHANNELS] == []
    assert await cameras() == all_channels


async def test_recorded_days_while_device_busy(hass: HomeAssistant, serve, hass_ws_client) -> None:
    """An error 500 leaves the calendar out this time only; a refusal for good."""
    device, entry = await _setup(hass, serve)
    path = DAYS.format(track="101")
    answers = [500, 200, 400, 200]

    def days(_method: str, _body: str) -> web.Response:
        if (status := answers.pop(0)) != 200:
            return web.Response(
                status=status, text="<ResponseStatus/>", content_type="application/xml"
            )
        return web.Response(
            text="<trackDailyDistribution><dayList><day><dayOfMonth>3</dayOfMonth>"
            "<record>true</record></day></dayList></trackDailyDistribution>",
            content_type="application/xml",
        )

    device.responders[path] = days
    client = await hass_ws_client(hass)

    async def ask() -> list[int] | None:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/days",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "year": 2026,
                "month": 1,
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]["days"]

    assert await ask() is None
    assert await ask() == [3]
    assert await ask() is None
    assert await ask() is None
    assert answers == [200]


async def test_playback_session(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    hass_client_no_auth,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, entry = await _setup(hass, serve)
    _script(tmp_path, monkeypatch, HLS)
    client = await hass_ws_client(hass)
    moment = START + timedelta(minutes=5)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": moment.isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    started = answer["result"]
    assert started["start"] == moment.isoformat()
    assert started["end"] == (START + timedelta(minutes=10)).isoformat()
    assert started["quality"] == sessions.QUALITY_ORIGINAL

    session = sessions.manager(hass).sessions[started["session_id"]]
    args = await hass.async_add_executor_job((session.folder / "args").read_text)
    assert _over_rtsp(hass, args)
    assert args.startswith("-hide_banner")

    web = await hass_client_no_auth()
    playlist = await web.get(started["url"])
    assert playlist.status == 200
    assert "#EXTINF" in await playlist.text()
    segment = await web.get(started["url"].replace(sessions.PLAYLIST, "seg0.m4s"))
    assert await segment.read() == b"x"
    assert (await web.get(started["url"].replace(sessions.PLAYLIST, "args"))).status == 404
    assert (await web.get(f"/api/{DOMAIN}/session/unknown/{sessions.PLAYLIST}")).status == 404

    # Where the panel's video ended goes to the debug log (#91).
    caplog.set_level(logging.DEBUG, logger="custom_components.hikvision_bridge.websocket")
    ended = {
        "type": f"{DOMAIN}/playback/ended",
        "at": (START + timedelta(minutes=5, seconds=12)).isoformat(),
        "time": 12.04,
        "base": 0.1,
        "buffered": "0.1-37.0",
        "then": "next",
    }
    await client.send_json_auto_id({**ended, "session_id": started["session_id"]})
    assert (await client.receive_json())["success"]
    assert "(video at 12.0 s, starts at 0.1, buffered 0.1-37.0); then: next" in caplog.text
    await client.send_json_auto_id({**ended, "session_id": "unknown"})
    assert (await client.receive_json())["error"]["code"] == "not_found"

    # Seeking replaces the session; the camera plays one recording at a time.
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(minutes=30, seconds=30)).isoformat(),
            "quality": sessions.QUALITY_COMPATIBLE,
            "replace": started["session_id"],
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    second = answer["result"]
    assert list(sessions.manager(hass).sessions) == [second["session_id"]]
    assert not await hass.async_add_executor_job(session.folder.exists)

    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/playback/stop", "session_id": second["session_id"]}
    )
    assert (await client.receive_json())["success"]
    assert not sessions.manager(hass).sessions

    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(hours=1)).isoformat(),
        }
    )
    assert (await client.receive_json())["error"]["code"] == "no_recording"


async def test_playback_session_from_download(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    hass_client_no_auth,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The span is downloaded, decrypted with the device's code and fed to ffmpeg."""
    device, entry = await _setup(hass, serve, recording(encrypted=True))
    device.responders[CLOUD_PATH] = ezviz(CODE)
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)
    moment = START + timedelta(minutes=5)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": moment.isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    started = answer["result"]
    session = sessions.manager(hass).sessions[started["session_id"]]
    args = await hass.async_add_executor_job((session.folder / "args").read_text)
    assert "pipe:0" in args
    assert "hvc1" in args
    fed = await hass.async_add_executor_job((session.folder / "input").read_bytes)
    assert fed == recordings.for_ffmpeg(recording(encrypted=False))
    download = [w for w in device.writes if w[1] == DOWNLOAD][-1]
    assert "starttime=" in download[2]
    assert "name=" not in download[2]

    web = await hass_client_no_auth()
    segment = await web.get(started["url"].replace(sessions.PLAYLIST, "seg00000.m4s"))
    assert await segment.read() == b"x"
    assert session.fetched == 0

    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/playback/stop", "session_id": started["session_id"]}
    )
    assert (await client.receive_json())["success"]
    assert not sessions.manager(hass).sessions


async def test_playback_session_from_recorded_file(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recorder that refuses the span but hands out its files plays the file at the time."""
    device, entry = await _setup(hass, serve)
    data = recording(encrypted=False)

    def download(_method: str, body: str) -> web.Response:
        if "name=" in body:
            return web.Response(body=data, content_type="application/binary")
        return web.Response(
            status=500,
            text="<ResponseStatus><statusCode>6</statusCode><statusString>Device Error</statusString></ResponseStatus>",
            content_type="application/xml",
        )

    device.responders[DOWNLOAD] = download
    monkeypatch.setattr(sessions, "BUSY_PAUSE", 0)
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)

    async def play(moment) -> dict:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/playback/start",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "time": moment.isoformat(),
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    started = await play(START + timedelta(minutes=5))
    # The file's only key frame is at its start, so the session starts there.
    assert started["start"] == START.isoformat()
    assert started["end"] == (START + timedelta(minutes=10)).isoformat()
    session = sessions.manager(hass).sessions[started["session_id"]]
    args = await hass.async_add_executor_job((session.folder / "args").read_text)
    assert "-ss" not in args
    fed = await hass.async_add_executor_job((session.folder / "input").read_bytes)
    assert fed == data[:40] + data[40 + len(PACK) :]
    downloads = [w[2] for w in device.writes if w[1] == DOWNLOAD]
    # The span (asked twice: an error 500 may be a device still busy), the file's start to
    # compare with, then the file asked from the time on: this device sent it from its
    # start anyway.
    assert len(downloads) == 4
    assert "name=" not in downloads[0]
    assert "name=" not in downloads[1]
    assert "name=a" in downloads[2]
    assert f"starttime={recordings.compact(START)}" in downloads[2]
    assert "name=a" in downloads[3]
    assert f"starttime={recordings.compact(START)}" not in downloads[3]

    # The device is known now: the next playback asks for the file straight away.
    started = await play(START + timedelta(minutes=30))
    assert started["end"] == (START + timedelta(minutes=31)).isoformat()
    downloads = [w[2] for w in device.writes if w[1] == DOWNLOAD]
    assert len(downloads) == 5
    assert "name=b" in downloads[4]
    await sessions.manager(hass).stop_all()


async def test_playback_while_device_still_busy(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An error 500 right after the previous playback is asked again, not taken for good."""
    device, entry = await _setup(hass, serve)
    data = recording(encrypted=False)
    busy = 1

    def download(_method: str, _body: str) -> web.Response:
        nonlocal busy
        if busy > 0:
            busy -= 1
            return web.Response(
                status=500,
                text="<ResponseStatus><statusCode>6</statusCode><statusString>Device Error</statusString><subStatusCode>deviceError</subStatusCode></ResponseStatus>",
                content_type="application/xml",
            )
        return web.Response(body=data, content_type="application/binary")

    device.responders[DOWNLOAD] = download
    monkeypatch.setattr(sessions, "BUSY_PAUSE", 0)
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)

    async def play() -> dict:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/playback/start",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "time": (START + timedelta(minutes=5)).isoformat(),
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
        return await hass.async_add_executor_job((session.folder / "args").read_text)

    # The span plays from the second try, and the device keeps its way of playing.
    assert "pipe:0" in await play()
    downloads = [w[2] for w in device.writes if w[1] == DOWNLOAD]
    assert len(downloads) == 2
    assert all("name=" not in d for d in downloads)
    manager = sessions.manager(hass)
    assert not manager._by_file
    assert not manager._rtsp_only
    busy = 1
    assert "pipe:0" in await play()
    assert len([w for w in device.writes if w[1] == DOWNLOAD]) == 4
    assert not manager._by_file
    await manager.stop_all()


async def test_playback_session_from_later_in_recorded_file(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recorder that starts a recorded file at the asked time sends only what is played."""
    monkeypatch.setattr(sessions, "LATER_START_SECONDS", 5)
    device, entry = await _setup(hass, serve)
    data, keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    later = data[:40] + data[keys[8] :]

    def download(_method: str, body: str) -> web.Response:
        if "name=" not in body:
            return web.Response(
                status=400,
                text="<ResponseStatus><statusCode>4</statusCode><statusString>Invalid XML Content</statusString></ResponseStatus>",
                content_type="application/xml",
            )
        whole = f"starttime={recordings.compact(START)}" in body
        return web.Response(body=data if whole else later, content_type="application/binary")

    device.responders[DOWNLOAD] = download
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(seconds=10)).isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    # The device started at the key frame at 8 s, found from the time stamps.
    assert answer["result"]["start"] == (START + timedelta(seconds=8)).isoformat()
    session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
    fed = await hass.async_add_executor_job((session.folder / "input").read_bytes)
    assert fed == data[:40] + data[keys[8] :]
    await sessions.manager(hass).stop_all()


async def test_playback_beyond_reach_of_recorded_file(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A time further into a file than the device sends in time plays over RTSP, if it can."""
    monkeypatch.setattr(sessions, "SKIP_SECONDS", 0)
    device, entry = await _setup(hass, serve)
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")

    def download(_method: str, body: str) -> web.Response:
        if "name=" not in body:
            return web.Response(
                status=400,
                text="<ResponseStatus><statusCode>4</statusCode><statusString>Invalid XML Content</statusString></ResponseStatus>",
                content_type="application/xml",
            )
        return web.Response(body=data, content_type="application/binary")

    device.responders[DOWNLOAD] = download
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)

    async def play(moment) -> dict:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/playback/start",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "time": moment.isoformat(),
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
        return answer["result"], await hass.async_add_executor_job(
            (session.folder / "args").read_text
        )

    # The file is read from its start and ends at its last key frame, 12 s in.
    started, args = await play(START + timedelta(minutes=5))
    assert started["start"] == (START + timedelta(seconds=12)).isoformat()
    assert "pipe:0" in args
    # Further than that: RTSP plays from the time itself.
    started, args = await play(START + timedelta(minutes=6))
    assert started["start"] == (START + timedelta(minutes=6)).isoformat()
    assert _over_rtsp(hass, args)

    # A camera still busy with the last playback: the file this time, RTSP again next time.
    _script(
        tmp_path,
        monkeypatch,
        '#!/bin/sh\ncase "$*" in *rtsp://*) echo "method PLAY failed: 453 Not Enough Bandwidth"'
        " >&2; exit 1;; esac\n" + HLS_PIPE.removeprefix("#!/bin/sh\n"),
    )
    started, args = await play(START + timedelta(minutes=7))
    assert "pipe:0" in args
    _script(tmp_path, monkeypatch, HLS_PIPE)
    started, args = await play(START + timedelta(minutes=7))
    assert _over_rtsp(hass, args)

    # Without RTSP playback the file is read up to the time after all.
    _script(
        tmp_path,
        monkeypatch,
        '#!/bin/sh\ncase "$*" in *rtsp://*) echo "Connection refused" >&2; exit 1;; esac\n'
        + HLS_PIPE.removeprefix("#!/bin/sh\n"),
    )
    started, args = await play(START + timedelta(minutes=7))
    assert started["start"] == (START + timedelta(seconds=12)).isoformat()
    assert "pipe:0" in args
    downloads = len([w for w in device.writes if w[1] == DOWNLOAD])
    _script(tmp_path, monkeypatch, HLS)
    started, args = await play(START + timedelta(minutes=8))
    assert "pipe:0" in args
    assert len([w for w in device.writes if w[1] == DOWNLOAD]) > downloads
    await sessions.manager(hass).stop_all()


class _Clock:
    """Stands in for ``time`` in the sessions: each reading of the clock is ``step`` s later."""

    def __init__(self, step: float = 0.5) -> None:
        self.now = 0.0
        self.step = step

    def monotonic(self) -> float:
        self.now += self.step
        return self.now


async def test_skipped_gives_up_on_a_slow_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """A file sent too slowly to reach the time stops early when asked to give up."""
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    monkeypatch.setattr(sessions, "time", _Clock())
    stream = ProgramStream(codec="h264")
    with pytest.raises(sessions._TooSlow) as caught:
        await sessions.skipped(stream, _fed(stream, data), 600, give_up=True)
    assert 0 < caught.value.reach < 600
    assert stream.key_frames is None

    # Without giving up the same read goes on until its time.
    stream = ProgramStream(codec="h264")
    _first, cut = await sessions.skipped(stream, _fed(stream, data), 600)
    assert cut == 12


async def test_skipped_reads_on_while_rtsp_would_take_as_long(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A read that may take as long as RTSP needs to start does not give up as early."""
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    monkeypatch.setattr(sessions, "time", _Clock())
    stream = ProgramStream(codec="h264")
    _first, cut = await sessions.skipped(stream, _fed(stream, data), 600, True, 10_000)
    assert cut == 12


async def test_read_budget_follows_the_rtsp_start(hass: HomeAssistant) -> None:
    """Reading may take as long as RTSP takes to start, within SKIP_SECONDS."""

    class _Link:
        pass

    manager = sessions.SessionManager(hass)
    link = _Link()
    assert manager._read_budget(link) == sessions.READ_SECONDS
    manager._rtsp_seconds[link] = 4
    assert manager._read_budget(link) == sessions.READ_SECONDS
    manager._rtsp_seconds[link] = 16
    assert manager._read_budget(link) == 16
    manager._rtsp_seconds[link] = 100
    assert manager._read_budget(link) == sessions.SKIP_SECONDS


async def test_read_budget_is_short_where_rtsp_starts_quickly(hass: HomeAssistant) -> None:
    """A recorder that starts RTSP in a second is not read from for ten (#133)."""

    class _Link:
        pass

    manager = sessions.SessionManager(hass)
    link = _Link()
    manager._quick.add(link)
    manager._rtsp_seconds[link] = 1.1
    assert manager._read_budget(link) == sessions.QUICK_READ_SECONDS
    # A device that ignores the quick start still takes as long as it takes.
    manager._rtsp_seconds[link] = 5
    assert manager._read_budget(link) == 5
    # RTSP playback of an encrypted recording may not work: its file is decrypted.
    manager._rtsp_seconds[link] = 1.1
    assert manager._read_budget(link, encrypted=True) == sessions.READ_SECONDS
    # The quick start broke off later on.
    manager._no_quick.add(link)
    assert manager._read_budget(link) == sessions.READ_SECONDS


@pytest.mark.parametrize(
    ("scrambled", "within"),
    [(False, sessions.QUICK_READ_SECONDS), (True, sessions.READ_SECONDS)],
)
async def test_only_an_encrypted_file_is_read_longer_with_a_code(
    hass: HomeAssistant,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scrambled: bool,
    within: float,
) -> None:
    """A verification code is often entered where the recordings are not encrypted (#133)."""

    class _Link:
        pass

    link = _Link()
    source = playback.PlaybackSource("recorder", link, "101", {}, 554, code=CODE)
    manager = sessions.SessionManager(hass)
    manager._quick.add(link)
    budgets: list[float] = []

    async def skipped(_stream, _chunks, _skip, _give_up, budget) -> tuple[bytes, float]:
        budgets.append(budget)
        raise sessions._TooSlow(100)

    async def no_code(_link, *, fresh: bool = False) -> None:
        return None

    monkeypatch.setattr(sessions, "skipped", skipped)
    monkeypatch.setattr(playback, "device_code", no_code)
    data = recording(encrypted=scrambled)
    monkeypatch.setattr(recordings, "open_download", lambda _link, _uri: _held(data))
    end = START + timedelta(minutes=5)
    session = sessions.Session("id", ("entry", "1", "recorder"), START, end, "original", tmp_path)
    ready: asyncio.Future[None] = hass.loop.create_future()

    await manager._pump(session, source, "rtsp://nvr/file", ready, skip=196, give_up=True)

    assert isinstance(ready.exception(), sessions._TooSlow)
    assert session.scrambled is scrambled
    assert budgets == [within]


@pytest.mark.parametrize(
    ("skip", "within", "gives_up_after"),
    [
        # Far too slow (0.8 s of video per second): known after two seconds.
        (600, 10, 2.0),
        # Somewhat too slow: only once the pace was measured for PACE_SECONDS.
        (10, 10, 5.0),
        # RTSP starts quickly there: half of the time a read may take.
        (600, 3, 1.5),
    ],
)
async def test_skipped_gives_up_as_early_as_the_pace_tells(
    monkeypatch: pytest.MonkeyPatch, skip: float, within: float, gives_up_after: float
) -> None:
    clock = _Clock(step=0)
    monkeypatch.setattr(sessions, "time", clock)

    class _Stream:
        seconds = 0.0
        key_frames: list | None = None

    stream = _Stream()

    async def slow() -> AsyncIterator[bytes]:
        while True:
            clock.now += 0.25
            stream.seconds += 0.2
            yield b"x"

    with pytest.raises(sessions._TooSlow) as caught:
        await sessions.skipped(stream, slow(), skip, True, within)
    assert clock.now == gives_up_after
    assert caught.value.reach == pytest.approx(8)


async def test_skipped_keeps_a_read_that_reaches_the_time() -> None:
    """A file that reaches the time quickly is read through, also when giving up is allowed."""
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    stream = ProgramStream(codec="h264")
    _first, cut = await sessions.skipped(stream, _fed(stream, data), 10, give_up=True)
    assert cut == 8
    assert stream.key_frames is None


async def test_slow_recorded_file_plays_over_rtsp_from_the_first_seek(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recorder that sends files only from their start, slowly, is not read up to the time.

    The first seek plays over RTSP at the time asked for. Where RTSP fails, the file is read
    up to the time after all, as before.
    """
    device, entry = await _setup(hass, serve)
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")

    def download(_method: str, body: str) -> web.Response:
        if "name=" not in body:
            return web.Response(
                status=400,
                text="<ResponseStatus><statusCode>4</statusCode><statusString>Invalid XML Content</statusString></ResponseStatus>",
                content_type="application/xml",
            )
        # Every request gets the file from its start: the recorder ignores the asked time.
        return web.Response(body=data, content_type="application/binary")

    device.responders[DOWNLOAD] = download
    # The recorder reads of this file are slow: a few seconds of clock per reading.
    monkeypatch.setattr(sessions, "time", _Clock(step=3.0))
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)

    async def play(moment) -> tuple[dict, str]:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/playback/start",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "time": moment.isoformat(),
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
        args = await hass.async_add_executor_job((session.folder / "args").read_text)
        return answer["result"], args

    manager = sessions.manager(hass)
    started, args = await play(START + timedelta(minutes=5))
    assert started["start"] == (START + timedelta(minutes=5)).isoformat()
    assert _over_rtsp(hass, args)
    # The span, the head of the file and the file asked from the time; the rest is not read.
    downloads = [w[2] for w in device.writes if w[1] == DOWNLOAD]
    assert len(downloads) == 3
    assert manager._reach
    await manager.stop_all()

    def download_count() -> int:
        return len([w for w in device.writes if w[1] == DOWNLOAD])

    # Beyond the reach in READ_SECONDS: straight to RTSP, the file is not asked for.
    link = next(iter(manager._reach))
    manager._reach[link] = 150
    manager._rtsp_seconds[link] = 1
    before = download_count()
    _started, args = await play(START + timedelta(minutes=6))
    assert _over_rtsp(hass, args)
    assert download_count() == before
    await manager.stop_all()
    # RTSP that takes 30 s to start reaches no sooner than reading 150 s * 3: the file is read.
    manager._reach[link] = 150
    manager._rtsp_seconds[link] = 30
    before = download_count()
    _started, args = await play(START + timedelta(minutes=6))
    assert download_count() > before
    await manager.stop_all()

    # The RTSP playback fails: the file is read up to the time, as far as the device gets.
    _script(
        tmp_path,
        monkeypatch,
        '#!/bin/sh\ncase "$*" in *rtsp://*) echo "Connection refused" >&2; exit 1;; esac\n'
        + HLS_PIPE.removeprefix("#!/bin/sh\n"),
    )
    started, args = await play(START + timedelta(minutes=6))
    assert "pipe:0" in args
    assert started["start"] == (START + timedelta(seconds=12)).isoformat()
    await manager.stop_all()


NO_DOWNLOAD_BY_TIME = (
    200,
    '<DownloadAbility version="1.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
    "<isSupportDownloadbyTime>false</isSupportDownloadbyTime>"
    "<isSupportDownloadbyFileName>true</isSupportDownloadbyFileName></DownloadAbility>",
)


class _Held:
    """A download that sends its data and then keeps the connection open."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self.content = self

    async def read(self, size: int) -> bytes:
        chunk, self._data = self._data[:size], self._data[size:]
        return chunk

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        while self._data:
            yield await self.read(size)
        await asyncio.Event().wait()


@asynccontextmanager
async def _held(data: bytes) -> AsyncIterator[_Held]:
    yield _Held(data)


async def test_device_without_download_by_time_reads_files_first(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device that reports no download by time reads its recorded files at any time in them.

    No time span is asked for. A device that refuses its files plays over RTSP, and then goes
    over RTSP at once for the next playbacks.
    """
    device, entry = await _setup(
        hass, serve, overrides={"/ISAPI/ContentMgmt/download/capabilities": NO_DOWNLOAD_BY_TIME}
    )
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    device.responders[DOWNLOAD] = lambda _m, _b: web.Response(
        body=data, content_type="application/binary"
    )
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)

    async def play(moment) -> tuple[dict, str]:
        await client.send_json_auto_id(
            {
                "type": f"{DOMAIN}/playback/start",
                "entry_id": entry.entry_id,
                "channel_id": "1",
                "source": "auto",
                "time": moment.isoformat(),
            }
        )
        answer = await client.receive_json()
        assert answer["success"], answer
        session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
        args = await hass.async_add_executor_job((session.folder / "args").read_text)
        return answer["result"], args

    def download_count() -> int:
        return len([w for w in device.writes if w[1] == DOWNLOAD])

    manager = sessions.manager(hass)
    # Five minutes into the clip: the file, from its start; no span is asked for.
    _started, args = await play(START + timedelta(minutes=5))
    assert "pipe:0" in args
    downloads = [w[2] for w in device.writes if w[1] == DOWNLOAD]
    assert downloads
    assert all("name=" in body for body in downloads)
    await manager.stop_all()

    # A device that refuses its files plays over RTSP instead ...
    device.responders[DOWNLOAD] = lambda _m, _b: web.Response(
        status=400,
        text="<ResponseStatus><statusCode>4</statusCode><statusString>Invalid XML Content</statusString></ResponseStatus>",
        content_type="application/xml",
    )
    _started, args = await play(START + timedelta(minutes=6))
    assert _over_rtsp(hass, args)
    await manager.stop_all()

    # ... and the next playbacks go over RTSP at once, without asking for the file.
    before = download_count()
    _started, args = await play(START + timedelta(minutes=7))
    assert _over_rtsp(hass, args)
    assert download_count() == before
    await manager.stop_all()


async def test_download_ends_with_its_span(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A download ends where its recording ends, though the device keeps the connection open.

    The motion clip is a minute long: the download is cut once the video of that minute is in,
    so the playlist is complete and the player takes the video for a recording.
    """
    _device, entry = await _setup(
        hass, serve, overrides={"/ISAPI/ContentMgmt/download/capabilities": NO_DOWNLOAD_BY_TIME}
    )
    data = b"IMKH" + bytes(36)
    for number in range(1501):  # 25 frames a second, one key frame at the start
        parameters = b"\x67\x42\x00\x1f\x00\x00\x00\x01\x65\x88" if number == 0 else b"\x41\x9a"
        frame = b"\x00\x00\x00\x01" + parameters
        data += PACK + _packets(frame + bytes(range(1, 200)), False, 3600 * number)
    monkeypatch.setattr(recordings, "open_download", lambda _link, _uri: _held(data))
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(minutes=30)).isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
    assert session.end - session.start == timedelta(minutes=1)
    # The video keeps the time stamps of its recorded file (the offset is 0 at its start).
    args = await hass.async_add_executor_job((session.folder / "args").read_text)
    assert "-output_ts_offset 0.000" in args
    # The fake ffmpeg writes its playlist once its input ends, which is when the download is cut.
    assert (session.folder / "input").stat().st_size > 0
    await sessions.manager(hass).stop_all()


async def test_download_held_open_ends_when_it_stalls(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A download that stops short of its span, and sends nothing more, is ended after a stall."""
    _device, entry = await _setup(
        hass, serve, overrides={"/ISAPI/ContentMgmt/download/capabilities": NO_DOWNLOAD_BY_TIME}
    )
    data, _keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    monkeypatch.setattr(recordings, "open_download", lambda _link, _uri: _held(data))
    monkeypatch.setattr(sessions, "STALL_SECONDS", 0.2)
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": START.isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
    assert (session.folder / "input").stat().st_size > 0
    await sessions.manager(hass).stop_all()


async def test_download_ending_just_before_its_span_ends_without_a_stall(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#93: the last frame of a file can lie two seconds before the end the search lists.

    The download held open then waited STALL_SECONDS for the rest, with the end of the
    playlist held back, and fast playback hung at the last seconds of the clip.
    """
    _device, entry = await _setup(
        hass, serve, overrides={"/ISAPI/ContentMgmt/download/capabilities": NO_DOWNLOAD_BY_TIME}
    )
    data = b"IMKH" + bytes(36)
    for number in range(1451):  # 58 s at 25 fps of the minute the search lists
        parameters = b"\x67\x42\x00\x1f\x00\x00\x00\x01\x65\x88" if number == 0 else b"\x41\x9a"
        frame = b"\x00\x00\x00\x01" + parameters
        data += PACK + _packets(frame + bytes(range(1, 200)), False, 3600 * number)
    monkeypatch.setattr(recordings, "open_download", lambda _link, _uri: _held(data))
    monkeypatch.setattr(sessions, "END_PATIENCE", 0.2)
    monkeypatch.setattr(sessions, "STALL_SECONDS", 60)
    # The fake ffmpeg writes its first segment only once the download ends.
    monkeypatch.setattr(sessions, "FIRST_SEGMENT_TIMEOUT", 5)
    _script(tmp_path, monkeypatch, HLS_PIPE)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(minutes=30)).isoformat(),
        }
    )
    answer = await client.receive_json()
    assert answer["success"], answer
    session = sessions.manager(hass).sessions[answer["result"]["session_id"]]
    assert session.end - session.start == timedelta(minutes=1)
    assert (session.folder / "input").stat().st_size > 0
    await sessions.manager(hass).stop_all()


async def test_playback_start_replaced_while_starting(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A seek while the previous one is still starting drops that one instead of waiting."""
    _, entry = await _setup(hass, serve)
    marker = tmp_path / "first"
    # The first ffmpeg writes nothing; the ones after it play.
    _script(
        tmp_path,
        monkeypatch,
        f'#!/bin/sh\nif [ ! -e "{marker}" ]; then touch "{marker}"; exec sleep 30; fi\n'
        + HLS.removeprefix("#!/bin/sh\n"),
    )
    client = await hass_ws_client(hass)

    def start(minutes: int) -> dict:
        return {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(minutes=minutes)).isoformat(),
        }

    await client.send_json_auto_id(start(2))
    for _ in range(100):
        if await hass.async_add_executor_job(marker.exists):
            break
        await asyncio.sleep(0.05)
    await client.send_json_auto_id(start(4))
    answers = {}
    for _ in range(2):
        answer = await client.receive_json()
        answers[answer["id"]] = answer
    first, second = (answers[i] for i in sorted(answers))
    assert first["error"]["code"] == "playback_replaced"
    assert second["success"], second
    assert list(sessions.manager(hass).sessions) == [second["result"]["session_id"]]
    await sessions.manager(hass).stop_all()


async def test_playback_start_older_one_arriving_late(
    hass: HomeAssistant,
    serve,
    hass_ws_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A seek whose recordings search ends after the next seek's is dropped, not played."""
    _, entry = await _setup(hass, serve)
    _script(tmp_path, monkeypatch, HLS)
    search = recordings.search
    release = asyncio.Event()
    calls = 0

    async def slow_first(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            await release.wait()
        return await search(*args, **kwargs)

    monkeypatch.setattr(recordings, "search", slow_first)
    client = await hass_ws_client(hass)

    def start(minutes: int) -> dict:
        return {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "auto",
            "time": (START + timedelta(minutes=minutes)).isoformat(),
        }

    await client.send_json_auto_id(start(2))
    for _ in range(100):
        if calls:
            break
        await asyncio.sleep(0.01)
    await client.send_json_auto_id(start(4))
    second = await client.receive_json()
    assert second["success"], second
    release.set()
    first = await client.receive_json()
    assert first["error"]["code"] == "playback_replaced"
    # The newer playback goes on.
    assert list(sessions.manager(hass).sessions) == [second["result"]["session_id"]]
    await sessions.manager(hass).stop_all()


async def test_claim_drops_older_tickets(hass: HomeAssistant) -> None:
    manager = sessions.SessionManager(hass)
    key = ("entry", "1", "auto")
    first = manager.claim(key)
    manager.claim(key)
    with pytest.raises(sessions.SessionError) as err:
        await manager.start(None, key, START, START, "original", None, ticket=first)
    assert err.value.reason == "playback_replaced"
    # Other cameras keep their own order.
    assert manager.claim(("entry", "2", "auto")) == 1


def test_left_out() -> None:
    data, keys = _keyed(b"\x67\x42\x00\x1f", b"\x65\x88", b"\x41\x9a")
    header = data[:40]
    assert sessions.left_out(data, data, 10) is None
    assert sessions.left_out(data, header + data[keys[8] :], 10) == 8
    # Time stamps starting over: taken as started where asked.
    assert sessions.left_out(data, header + b"\x00\x00\x01\xba" + bytes(20), 10) == 10


def test_starting_at() -> None:
    uri = "rtsp://x/Streaming/tracks/101/?starttime=20260101T000000Z&endtime=20260101T010000Z&name=a&size=9"
    moved = recordings.starting_at(uri, T0 + timedelta(minutes=5), timedelta(hours=1))
    assert moved == uri.replace(
        "starttime=20260101T000000Z",
        f"starttime={recordings.compact(T0 + timedelta(minutes=5), timedelta(hours=1))}",
    )
    assert recordings.starting_at("rtsp://x/Streaming/tracks/101/?name=a", T0) is None


async def test_playback_busy(
    hass: HomeAssistant, serve, hass_ws_client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, entry = await _setup(hass, serve)
    _script(tmp_path, monkeypatch, BUSY)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/playback/start",
            "entry_id": entry.entry_id,
            "channel_id": "1",
            "source": "card",
            "time": (START + timedelta(minutes=5)).isoformat(),
        }
    )
    assert (await client.receive_json())["error"]["code"] == "playback_busy"
    assert not sessions.manager(hass).sessions


def test_controls_split_evenly_around_the_playback_buttons() -> None:
    """Live, the date and the quality left, sound, volume, download, full screen and speed
    right, the playback buttons centred between them (#95, #96).

    The view switch, zoom, legend and unread count follow in a second row inside the controls;
    narrow widths dissolve the panels into rows that keep the playback buttons in the middle.
    """
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    markup = script[script.index('<div class="controls">') : script.index('<div class="timeline">')]
    playback = markup[
        markup.index('class="panel playback"') : markup.index('class="panel source-bar"')
    ]
    source = markup[markup.index('class="panel source-bar"') : markup.index('class="panel tools"')]
    tools = markup[markup.index('class="panel tools"') : markup.index('class="day-bar"')]
    bar = markup[markup.index('class="day-bar"') :]
    for action in ("prev", "back", "toggle", "forward", "next"):
        assert f'data-action="{action}"' in playback
    for part in (
        'data-action="live"',
        'data-action="calendar"',
        'class="quality"',
        'class="source"',
    ):
        assert part in source
    for part in ("sound", "volume", "download", "fullscreen", "speed"):
        assert part in tools
    for part in ("view-switch", "zoom-in", 'class="legend"', 'class="unread"'):
        assert part in bar
    assert '"source playback tools" "bar bar bar"' in script
    narrow = script[script.index("@container (max-width: 860px)") :]
    assert ".day-bar { display: contents; }" in narrow[: narrow.index("\n  }\n")]


def test_ptz_buttons_on_the_live_picture() -> None:
    """The PTZ buttons sit on the picture (so also in full screen) and only while live (#101);
    a press on them is no tap or pan of the digital zoom."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    stage = script[script.index('<div class="stage">') : script.index('<div class="clip" hidden>')]
    assert '<div class="ptz" hidden></div>' in stage
    update = script[script.index("  update() {") :]
    assert "ptz.hidden = !live" in update[: update.index("\n  }\n")]
    seek = script[script.index("  async seek(date) {") :]
    assert '.ptz").hidden = true' in seek[: seek.index("\n  }\n")]
    assert 'for (const type of ["pointerdown", "pointerup", "dblclick", "wheel"])' in script
    assert 'callService("button", "press", { entity_id: entity })' in script


def test_no_day_after_today() -> None:
    """The next-day arrow is off on today and checked again on every update (#96)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    buttons = script[script.index("  _dayButtons() {") :]
    assert (
        "next.disabled = isoDay(this.day) >= isoDay(new Date())"
        in buttons[: buttons.index("\n  }\n")]
    )
    update = script[script.index("  update() {") :]
    assert "this._dayButtons();" in update[: update.index("\n  }\n")]


def test_calendar_keeps_the_cell_of_today() -> None:
    """The calendar sits in the controls, which hide their own "Today" button: its cell of
    today has another class, or it vanishes and every later day moves one place left (#104).
    """
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert ".viewer .controls .today { display: none; }" in script
    render = script[script.index("class Calendar {") :]
    render = render[: render.index("\n}\n")]
    assert 'classes.push("today")' not in render
    assert 'classes.push("cal-today")' in render
    assert ".cal-day.cal-today {" in script
    assert ".cal-day.today" not in script


def test_recorded_time_shown_stays_within_the_session() -> None:
    """Video hours past the end of its recording still shows a time within the session (#91).

    Broken time stamps put a clip's video about 13 hours further; the playhead left the
    timeline and switching cameras carried on at the next day.
    """
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    getter = script[script.index("  get position() {") :]
    getter = getter[: getter.index("\n  }\n")]
    assert "Math.min(Math.max(at, this.session.start), this.session.end)" in getter


@pytest.mark.parametrize(
    ("codec", "converted", "webrtc_first"),
    [
        ("G.711ulaw", True, True),
        ("G.711alaw", True, True),
        ("G.722.1", True, False),
        ("G.726", True, False),
        ("G.729a", True, False),
        ("PCM", True, False),
        ("ADPCM", True, False),
        ("MP2L2", True, False),
        ("AAC", False, False),
        ("MP3", False, False),
        ("OPUS", False, False),
        ("UNKOWN", False, False),
        ("UNKNOWN", False, False),
    ],
)
def test_live_sound_conversion_by_codec(codec: str, converted: bool, webrtc_first: bool) -> None:
    """Only codecs Home Assistant drops get the converted picture; "UNKOWN" (old recorders'
    AAC) tries WebRTC. G.711 is a WebRTC codec: it tries WebRTC first too (#132)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    check = script[script.index("function needsSoundConversion(") :]
    pattern = check[check.index("&& /") + 4 : check.index("/i.test(codec)")]
    assert bool(re.search(pattern, codec, re.IGNORECASE)) is converted
    keeps = script[script.index("function webrtcKeepsSound(") :]
    pattern = keeps[keeps.index("&& /") + 4 : keeps.index("/i.test(codec)")]
    assert bool(re.search(pattern, codec, re.IGNORECASE)) is webrtc_first
    live = script[script.index("  async _live(camera, level, hlsOnly = false) {") :]
    live = live[: live.index("\n  }\n")]
    assert "if (this.host.hasAudio === false) this._liveSound(token);" in live


def test_g711_tries_webrtc_before_the_converted_picture() -> None:
    """G.711 cameras open over WebRTC like silent ones; the converted picture comes only
    when WebRTC fails, and still before HLS, which drops the sound (#132)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    live = _method(script, "  async _live(camera, level, hlsOnly = false) {")
    assert "const rtcFirst = convert && !hlsOnly && webrtcKeepsSound(camera, shown);" in live
    first = live.index("if (convert && !rtcFirst && (await converted())) return;")
    webrtc = live.index("await this._webrtc(camera, level, entity, token)")
    after = live.index("if (rtcFirst && (await converted())) return;")
    hls = live.index('format: "hls"')
    assert first < webrtc < after < hls


def _method(script: str, head: str) -> str:
    body = script[script.index(head) :]
    return body[: body.index("\n  }\n")]


def test_timestamp_breaks_left_out_of_the_recorded_time() -> None:
    """Breaks of a 32-bit clock wrap neither count as played time nor stop the clip (#91, #97).

    The video of some recordings goes on hours later in media time after 12 s; the time
    shown leaves the breaks out, a seek adds them back in, and the player hops over them.
    """
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "const TIMESTAMP_JUMP = 60;" in script
    position = _method(script, "  get position() {")
    assert "for (const jump of this._jumps())" in position
    assert "media -= jump.gap" in position
    assert "if (!this.jump(time))" in _method(script, "  async seek(time) {")
    seek = _method(script, "  jump(time) {")
    assert "if (offset >= jump.from) offset += jump.gap;" in seek
    jumps = _method(script, "  _jumps() {")
    assert "if (gap <= TIMESTAMP_JUMP) continue;" in jumps
    frame = _method(script, "  _frame() {")
    assert "this.player.hopGap();" in frame
    # A new session or a stop forgets the breaks of the one before.
    for head in ("  async stop() {", "  async _play("):
        assert "this._breaks = [];" in _method(script, head)


def test_clip_stuck_at_its_end_goes_on() -> None:
    """A clip whose last piece never reaches the video counts as ended near its end (#97)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "const STALL_NEAR_END = 3000;" in script
    stall = _method(script, "  endStall(position) {")
    assert "if (session.end - position > STALL_NEAR_END) return false;" in stall
    assert "if (ahead == null || ahead > 1) return false;" in stall
    assert "return now - this._stall.since >= STALL_WAIT;" in stall
    frame = _method(script, "  _frame() {")
    assert "this.player.endStall(position)" in frame


def test_last_frame_kept_only_for_the_same_camera() -> None:
    """The picture kept between two recordings never shows another camera (#97)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    freeze = _method(script, "  _freeze() {")
    assert 'this.mode !== "playback"' in freeze
    assert "this._shownKey !== this._key()" in freeze
    assert "setTimeout(() => this._unfreeze(), 10e3)" in freeze
    assert "this._unfreeze();" in _method(script, "  async stop() {")
    assert "this._freeze();" in _method(script, "  async _attach(url, token) {")


def test_timeline_zoom_levels() -> None:
    """The timeline zooms in below 15 minutes, down to 1.875 minutes (#97)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    zooms = script[script.index("const ZOOMS = [") :]
    zooms = zooms[: zooms.index("];")]
    assert zooms.endswith("15 * 60e3, 7.5 * 60e3, 3.75 * 60e3, 1.875 * 60e3")
    assert zooms.startswith("const ZOOMS = [DAY,")


def test_previous_next_step_through_clip_and_event_starts() -> None:
    """Previous/next visit the same stops both ways: clip starts and events with video (#100).

    An event the recorder kept no video of is no stop, so previous no longer gets stuck in
    front of it, and a jump still under way counts as the playhead.
    """
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    step = _method(script, "  _stepTarget(direction, position) {")
    assert "clipsOf(this.data.recordings).map((c) => c.start)" in step
    assert "if (this._recordingAt(ev.start)) stops.push(ev.start);" in step
    assert "stops.find((t) => t > position + 1000)" in step
    assert "find((t) => t <= position - 2000)" in step
    # The viewer's click handler, not the one of the day picker before it.
    click = _method(script[script.index("  _stepTarget(") :], "  _click(e) {")
    assert "const position = this._target?.time ?? this.player.position ?? Date.now();" in click
    assert 'this._stepTarget("prev", position)' in click
    assert 'this._stepTarget("next", position)' in click
    assert "_eventCursor" not in script


def test_events_read_while_the_video_plays_them() -> None:
    """A jump no longer marks the events at the landing moment as read before they play (#100)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    frame = _method(script, "  _frame() {")
    assert (
        "!this.video.paused && this.video.readyState >= 3) this._playedThrough(position);" in frame
    )
    seek = _method(script, "  async seek(date) {")
    assert "this._opened(target.time);" not in seek
    assert "if (requested !== target.time) this._opened(requested);" in seek


def test_undecodable_part_of_a_recording_is_skipped() -> None:
    """A recording the video cannot decode starts again past the damage, then gives up (#91, #100)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "const DECODE_SKIPS = [4000, 8000];" in script
    assert "const DECODE_STUCK_WAIT = 4000;" in script
    assert "const DECODE_STUCK_AHEAD = 3;" in script
    # Errors and a stop with picture buffered ahead count; a cancelled load (code 1) does not.
    error = _method(script, "  _mediaError() {")
    assert "error.code === 1" in error
    assert "this.host.onDecodeError?.(error);" in error
    problem = _method(script, "  decodeProblem() {")
    assert "if (video.error && video.error.code !== 1) return true;" in problem
    assert "if (video.paused || video.seeking || video.ended) {" in problem
    assert "return now - this._stuck.since >= DECODE_STUCK_WAIT;" in problem
    # Each stop within 30 s takes the next, longer skip; after the last or near the end the
    # rest of the recording is given up and the next one plays.
    handler = _method(script, "  onDecodeError(error) {")
    assert "now - last.time < 30e3 ? last.level + 1 : 0" in handler
    assert "target >= session.end - 500" in handler
    assert "this.onEnded();" in handler
    assert "this.player.play(this.camera, this.source, target, this.quality, target);" in handler
    assert "if (this.player.decodeProblem()) this.onDecodeError(this.video.error);" in _method(
        script, "  _frame() {"
    )


def test_picture_size_the_browser_refuses_plays_converted() -> None:
    """H.265 larger than the graphics card decodes is no damage: "auto" converts it."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    play = _method(
        script, "  async play(camera, source, time, quality, resumeAt = null, convert = false) {"
    )
    assert "await this._askSize(camera);" in play
    # A newer start (or live) during the question wins.
    assert "if (token !== this.token) return;" in play
    assert 'if (quality === "auto" && (convert || !this.playsOriginal(camera))) level' in play
    # Noted before the check for a running start, as hls.js clears the error soon after.
    error = _method(script, "  _mediaError() {")
    assert "error?.code === 4 && this.hls" in error
    assert "!/CHUNK_DEMUXER/.test(error.message" in error
    assert error.index("this._refusal = error;") < error.index("this.starting != null")
    assert "if (this._refusal) return true;" in _method(script, "  decodeProblem() {")
    assert "this._refusal = null;" in _method(script, "  async _attach(url, token) {")
    # An older recording in another size says nothing about the size the camera has now.
    refused = _method(script, "  refused() {")
    assert "if (!HEVC_FITS.get(key)) HEVC_FITS.set(key, false);" in refused
    handler = _method(script, "  onDecodeError(error) {")
    assert "position, this.quality, position, true);" in handler
    assert handler.index("this.player.refused()") < handler.index("DECODE_SKIPS[level]")
    assert 'this.showMessage(this.t.ui("hevc_hint"));' in handler
    # The download keeps the full picture.
    download = _method(script, "  async _download(position) {")
    assert 'this.player.level === "compatible" && !large ? "h264" : "mp4"' in download


def test_previews_wait_for_home_assistant() -> None:
    """A preview asked for while Home Assistant starts counts as a failed login there."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    thumbs = _method(script, "  _thumbs(refresh = false) {")
    assert "this._hass.connected === false) return;" in thumbs
    assert 'state.state === "unavailable"' in thumbs


def test_camera_list_can_show_one_device() -> None:
    """The panel filters its camera list by device and keeps the choice (#124)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    panel = script[script.index("class HikvisionBridgePanel") :]
    aside = panel[panel.index("<aside>") : panel.index("</aside>")]
    assert '<select class="device-filter" hidden></select>' in aside
    fill = panel[panel.index("  _fillFilter(devices) {") :]
    fill = fill[: fill.index("\n  }\n")]
    # Only with several devices of which one has several cameras.
    assert "select.hidden = devices.size < 2 || devices.size === this.cameras.length" in fill
    # A remembered device that is gone must not leave an empty list.
    assert 'devices.has(stored) ? stored : ""' in fill
    assert "localStorage.setItem(DEVICE_KEY, device)" in panel
    # .cam sets display, which would win over the hidden attribute.
    assert ".cam[hidden], .device-filter[hidden] { display: none; }" in panel


def test_camera_list_shows_detections_going_on() -> None:
    """The previews in the camera list carry the symbols of the detections that are on (#140)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    panel = script[script.index("class HikvisionBridgePanel") :]
    assert "showActive(" in _method(panel, "  _activeEvents(force = false) {")
    active = script[script.index("function showActive(") :]
    active = active[: active.index("\n}\n")]
    assert 'hass.states[entity]?.state === "on"' in active
    # It runs on every state change of Home Assistant: nothing is drawn again without need.
    assert "if (!force && box.dataset.kinds === signature) return;" in active
    hass = panel[panel.index("  set hass(hass) {") :]
    assert "this._activeEvents();" in hass[: hass.index("\n  }\n")]


def test_clip_list_can_be_resized() -> None:
    """The zoom buttons size the pictures of the clip list, its edge its height (#135)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "minmax(min(var(--hb-clip-size, 150px), 100%), 1fr)" in script
    assert "height: var(--hb-clips-height, 200px)" in script
    assert "this._zoomView(1);" in script
    assert "this._zoomView(-1);" in script
    # Both stay usable by keyboard and are kept in the browser.
    assert 'class="splitter" role="separator" aria-orientation="horizontal" tabindex="0"' in script
    assert "ArrowUp: 24, ArrowDown: -24" in script
    assert "rememberNumber(CLIP_SIZE_KEY, this._clipSize)" in script
    assert "rememberNumber(CLIPS_HEIGHT_KEY" in script


def test_clip_list_keeps_its_pictures() -> None:
    """A refresh of the clip list loads the pictures of new clips only (#137)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    render = script[script.index("  _renderClips(force = false) {") :]
    render = render[: render.index("\n  }\n")]
    assert "earlier.set(img.clip.key, img)" in render
    assert "img.replaceWith(old);" in render
    # The list moves to the clip playing before its pictures are watched for coming into view.
    assert render.index("this._markClip(") < render.index("new IntersectionObserver(")
    assert 'const behavior = force ? "instant" : "smooth";' in script
    # A refresh the device does not answer leaves the list as it is, but not on another camera.
    load = script[script.index("  async loadTimeline() {") :]
    load = load[: load.index("\n  }\n")]
    assert "if (result.error && this._loadedKey === key) return;" in load
    assert "this._timelineKey = key;\n      this._loadedKey = null;" in load


def test_clip_list_can_hold_several_cameras() -> None:
    """Clips of several cameras in one list by time, played one after the other (#138)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    render = _method(script, "  _renderClips(force = false) {")
    assert ".sort((a, b) => a.start - b.start ||" in render
    # Camera names come from the user and never go through innerHTML.
    assert 'card.querySelector(".clip-camera").textContent = name;' in render
    # The other cameras are only read for the clip list, and one after the other.
    also = _method(script, "  _alsoListed() {")
    assert 'if (this.view !== "clips" || !this.camera) return [];' in also
    others = _method(script, "  async _loadOthers() {")
    assert "for (const camera of this._alsoListed()) {" in others
    assert "if (run !== this._othersRun || this.day !== day) return;" in others
    # At the end of a clip the next one of the list plays, whichever camera it is from.
    assert "this._playClip(following)" in _method(script, "  _nextDetection(position) {")
    assert "this._playClip(following)" in _method(script, "  onEnded() {")
    # A change of camera overtaken by a newer one is dropped.
    switch = _method(script, "  async setCamera(camera, at = null) {")
    stopped = switch.index("await this.player.stop();")
    assert switch.index("if (turn !== this._turn) return;") > stopped
    assert switch.index("this.camera = camera;") > switch.index("if (turn !== this._turn) return;")


def test_clip_list_can_be_filtered() -> None:
    """The legend and the unread count choose the clips; a card turns its read state (#135, #138)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    wanted = script[script.index("  _clipWanted(clip) {") :]
    wanted = wanted[: wanted.index("\n  }\n")]
    assert "!this.hiddenEvents.has(ev.kind)" in wanted
    # A continuous recording is there without any detection too.
    assert 'clip.kind !== "continuous"' in wanted
    # A clip read while the filter is on stays: the list must not shrink under the pointer.
    assert "this._readSince.has(" in wanted
    assert ".filter((clip) => this._clipWanted(clip))" in script
    assert 'data-action="unread-only" aria-pressed="false"' in script
    # The end of a clip leads to the next one shown.
    ended = script[script.index("  onEnded() {") :]
    assert "&& listed(r));" in ended[: ended.index("\n  }\n")]
    # Buttons cannot sit inside the card, itself a button.
    assert '</button><button class="icon-button mark" data-action="clip-read"' in script


def test_panel_opens_with_all_cameras() -> None:
    """The panel starts on the camera wall; a single camera needs none."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    panel = script[script.index("class HikvisionBridgePanel") :]
    load = _method(panel, "  async _load() {")
    assert "if (cameras.length > 1) this._showWall();" in load
    # A camera opened from the wall, and the wall after it, go on at the same recorded moment.
    assert "viewer.setCamera(this.cameras[index], moment);" in _method(panel, "  _select(index")
    assert "player.position ?? timeline.playhead" in _method(panel, "  _showWall() {")
    # Only one of the two views exists at a time: each holds streams and playback sessions.
    assert "(this.viewer || this.wall)?.destroy();" in _method(panel, "  _place() {")


def test_camera_wall_spares_the_server() -> None:
    """Several cameras at once leave room for other viewers and never convert video or sound."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    limit = re.search(r"const WALL_PLAYBACK_MAX = (\d+);", script)
    assert limit is not None
    assert 2 * int(limit[1]) <= sessions.MAX_SESSIONS
    tile = script[script.index("class Tile {") : script.index("class Wall {")]
    assert '{ ...this.camera, audio: {}, audio_codec: {} }, "low"' in _method(tile, "  live() {")
    start = _method(tile, "  async _start(time) {")
    assert 'this._failed("hevc_wall");' in start
    assert 'player.play(this.camera, this.source, time, "original", time)' in start
    # A live picture is not asked for while Home Assistant starts (see _thumbs).
    assert "this.hass.connected !== false" in _method(tile, "  keepLive(now) {")


def test_camera_wall_plays_in_step() -> None:
    """One clock leads the recordings: it waits for a camera that loads, but not for ever."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    wall = script[script.index("class Wall {") : script.index("class HikvisionBridgePanel")]
    tick = _method(wall, "  _tick() {")
    assert "now - this._held > WALL_HOLD" in tick
    assert "if (run) this.clock += passed * this.speed;" in tick
    assert 'if (states.every((state) => state === "none"))' in tick


async def test_most_sessions_at_once(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two camera walls fit; one session more ends the one not used for the longest time."""

    async def nothing(*_args: object) -> None:
        return None

    manager = sessions.SessionManager(hass)
    monkeypatch.setattr(manager, "_spawn", nothing)
    monkeypatch.setattr(manager, "_first_segment", nothing)
    started = [
        await manager.start_live_sound("rtsp://camera", ("entry", str(number), "live"), None, None)
        for number in range(sessions.MAX_SESSIONS)
    ]
    assert list(manager.sessions.values()) == started
    for age, session in enumerate(started):
        session.last_access -= age  # the last one is the oldest
    newest = await manager.start_live_sound("rtsp://camera", ("entry", "new", "live"), None, None)
    assert set(manager.sessions) == {s.session_id for s in [*started[:-1], newest]}
    assert not started[-1].folder.exists()
    await manager.stop_all()


def test_hidden_selects_stay_hidden() -> None:
    """The fields have a display of their own, which would show a hidden one: the source of a
    camera with one source, the speed while live."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "select[hidden] { display: none !important; }" in script


def test_sliders_show_their_value() -> None:
    """The filled part of a track is set by the script, on input and when the value is set."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert 'range.addEventListener("input", () => fillRange(range))' in script
    assert "fillRange(slider);" in script
    assert "fillRange(range);" in script


def test_touch_targets_and_a_phone_held_sideways() -> None:
    """Controls are 44 px high on touch screens, and a low window gives the picture a height of its
    own instead of what the controls leave over."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "@media (pointer: coarse) { .viewer { --hb-h: 44px; } }" in script
    low = script[script.index("@media (max-height: 500px) {") :]
    assert ".wall-stage { flex: none; height: max(200px" in low
    assert ".cam .pic, .cam.all .pic { display: none; }" in low
