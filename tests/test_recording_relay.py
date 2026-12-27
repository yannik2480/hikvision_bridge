"""Recorded RTSP fallback uses the same local H.264 decryption as live video."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
import stat
from urllib.parse import urlsplit

from aiohikvision.isapi.wire.link import Endpoint, IsapiLink
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest

from custom_components.hikvision_bridge.runtime import playback, sessions
from custom_components.hikvision_bridge.runtime.live import LiveRelay


@pytest.mark.parametrize(
    ("code", "codec", "quick", "decrypted"),
    [
        ("ABCDEF", "h264", True, True),
        ("ABCDEF", "h264", False, True),
        (None, "h264", True, False),
        (None, "h264", False, False),
        ("ABCDEF", "H.265", True, False),
        ("ABCDEF", "H.265", False, False),
        ("ABCDEF", None, False, False),
    ],
)
async def test_recording_rtsp_fallback_uses_code_and_closes_relay(
    hass: HomeAssistant,
    socket_enabled,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    code,
    codec,
    quick,
    decrypted,
) -> None:
    script = tmp_path / "ffmpeg"
    script.write_text(
        '#!/bin/sh\nfor last; do :; done\ndir="$(dirname "$last")"\n'
        'printf "%s\\n" "$@" > "$dir/args"\nprintf x > "$dir/seg00000.m4s"\n'
        'printf "#EXTM3U\\n#EXTINF:2.0,\\nseg00000.m4s\\n" > "$last"\nexec sleep 30\n'
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(playback, "ffmpeg_binary", lambda _hass: str(script))
    link = IsapiLink(async_get_clientsession(hass), Endpoint("127.0.0.1", 80), "user", "pass")
    source = playback.PlaybackSource(
        "recorder", link, "101", {"username": "user", "password": "pass"}, 554, code
    )
    manager = sessions.SessionManager(hass)
    if not quick:
        manager._no_quick.add(link)
    start = datetime.now(UTC)
    uri = sessions.playback_uri(source, start, start + timedelta(minutes=5), timedelta())
    session = await manager._from_rtsp(
        source,
        ("entry", "1", "recorder"),
        start,
        start + timedelta(minutes=5),
        uri,
        "original",
        codec,
        tmp_path,
    )
    try:
        args = (tmp_path / "args").read_text().splitlines()
        parsed = urlsplit(args[args.index("-i") + 1])
        assert parsed.hostname == "127.0.0.1"
        if not decrypted and not quick:
            assert parsed.username == "user"
            assert parsed.path == "/Streaming/tracks/101/"
            assert session.relay is None
            return
        assert session.relay.code == ("ABCDEF" if decrypted else None)
        assert (session.relay.quick is not None) is quick
        assert parsed.username is None
        assert parsed.password is None
        assert "/Streaming/tracks/" not in parsed.path
        assert session.relay.upstream.endswith(uri.split("rtsp://device", 1)[1])
        reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
        await manager._end(session)
        assert await asyncio.wait_for(reader.read(), 1) == b""
        writer.close()
        await writer.wait_closed()
        assert session.relay.server is None
    finally:
        await manager._end(session)


async def test_failed_recording_spawn_closes_relay(hass, socket_enabled, tmp_path, monkeypatch):
    relays = []

    def capture(*args, **kwargs):
        relay = LiveRelay(*args, **kwargs)
        relays.append(relay)
        return relay

    async def fail(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(sessions, "LiveRelay", capture)
    monkeypatch.setattr(sessions.SessionManager, "_spawn", fail)
    link = IsapiLink(async_get_clientsession(hass), Endpoint("127.0.0.1", 80), "user", "pass")
    source = playback.PlaybackSource(
        "recorder", link, "101", {"username": "user", "password": "pass"}, 554, "ABCDEF"
    )
    start = datetime.now(UTC)
    uri = sessions.playback_uri(source, start, start + timedelta(minutes=5), timedelta())
    with pytest.raises(FileNotFoundError):
        await sessions.SessionManager(hass)._from_rtsp(
            source,
            ("entry", "1", "recorder"),
            start,
            start + timedelta(minutes=5),
            uri,
            "original",
            "h264",
            tmp_path,
        )
    assert len(relays) == 1
    assert relays[0].server is None
    assert not relays[0].tasks


# Plays only without the relay, as on a device that does not cope with a quick start.
PLAIN_ONLY = """#!/bin/sh
for last; do :; done
dir="$(dirname "$last")"
printf x > "$dir/seg00000.m4s"
case "$*" in
  *user:pass@*) ls "$dir" > "$dir/found" ;;
  *) echo "Connection reset" >&2; exit 1 ;;
esac
printf "#EXTM3U\\n#EXTINF:2.0,\\nseg00000.m4s\\n" > "$last"
exec sleep 30
"""


@pytest.mark.parametrize("cause", ["silent", "broke", "denied", "nothing plays"])
async def test_playback_without_a_quick_start_where_it_fails(
    hass: HomeAssistant, socket_enabled, tmp_path: Path, monkeypatch, cause
) -> None:
    """The same playback starts again the plain way, and the device is not asked again."""
    folder = tmp_path / "session"
    folder.mkdir()
    script = tmp_path / "ffmpeg"
    plays = PLAIN_ONLY.replace("*user:pass@*)", "*)", 1) if cause == "broke" else PLAIN_ONLY
    if cause == "nothing plays":
        plays = '#!/bin/sh\necho "Connection refused" >&2\nexit 1\n'
    script.write_text(plays)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(playback, "ffmpeg_binary", lambda _hass: str(script))
    spawned = []
    spawn = sessions.SessionManager._spawn

    async def noted(self, session, args, piped):
        spawned.append(session)
        # Left by the start before: it must not pass for video of this one.
        assert not (folder / sessions.PLAYLIST).exists()
        if session.relay is not None and cause == "broke":
            session.relay.quick.fail()
        if session.relay is not None and cause == "denied":
            session.relay.denied = True
        return await spawn(self, session, args, piped)

    monkeypatch.setattr(sessions.SessionManager, "_spawn", noted)
    link = IsapiLink(async_get_clientsession(hass), Endpoint("127.0.0.1", 80), "user", "pass")
    source = playback.PlaybackSource(
        "recorder", link, "101", {"username": "user", "password": "pass"}, 554
    )
    manager = sessions.SessionManager(hass)
    start = datetime.now(UTC)
    end = start + timedelta(minutes=5)
    uri = sessions.playback_uri(source, start, end, timedelta())

    async def play():
        return await manager._from_rtsp(
            source, ("entry", "1", "recorder"), start, end, uri, "original", "H.265", folder
        )

    if cause in ("denied", "nothing plays"):
        with pytest.raises(sessions.SessionError) as caught:
            await play()
        # A wrong login is not tried again, it could lock the user out.
        denied = cause == "denied"
        assert caught.value.reason == ("playback_auth" if denied else "playback_failed")
        assert len(spawned) == (1 if denied else 2)
        # Nothing played, so nothing is known about quick starts.
        assert link not in manager._no_quick
        return
    session = await play()
    try:
        assert [s.relay is not None for s in spawned] == [True, False]
        assert spawned[0].relay.server is None
        assert link in manager._no_quick
    finally:
        await manager._end(session)
