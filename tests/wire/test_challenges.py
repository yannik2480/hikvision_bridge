"""A login challenge with bytes that are no text neither crashes nor costs a login (#139)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import hashlib
import re

from aiohikvision.auth.digest import Challenge
from aiohikvision.isapi.wire import link as wire
from aiohikvision.isapi.wire.faults import NotIsapi
from aiohikvision.isapi.wire.link import Endpoint, IsapiLink
import aiohttp
import pytest

from custom_components.hikvision_bridge.runtime import challenges

GARBLED = b"IP \xc4\xe3 Camera"
PATH = "/ISAPI/System/IO/status"


def _md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()  # digest auth of the device


class _Camera:
    """A camera over a plain socket: aiohttp's server cannot send such bytes in a header."""

    realm = "IP Camera"

    def __init__(self) -> None:
        self.nonce = 1
        self.garbled = 0  # challenges still to come with an unusable realm
        self.probes = 0
        self.refused = 0  # signed requests with a wrong answer: failed logins

    async def __call__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        writer.write(self._answer(head))
        await writer.drain()
        writer.close()

    def _answer(self, head: str) -> bytes:
        method, path, _ = head.split(" ", 2)
        sent = re.search(r"^Authorization: Digest (.*)$", head, re.MULTILINE | re.IGNORECASE)
        stale = b""
        if sent is None:
            self.probes += 1
        else:
            got = dict(re.findall(r'(\w+)="([^"]*)"', sent[1]))
            count = re.search(r"nc=(\w+)", sent[1])[1]
            ha1 = _md5(f"u:{self.realm}:p")
            ha2 = _md5(f"{method}:{path}")
            wanted = _md5(f"{ha1}:{got['nonce']}:{count}:{got['cnonce']}:auth:{ha2}")
            if got["response"] != wanted:
                self.refused += 1
            elif got["nonce"] == str(self.nonce):
                return (
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/xml\r\n"
                    b"Content-Length: 5\r\nConnection: close\r\n\r\n<ok/>"
                )
            else:
                stale = b', stale="TRUE"'
        realm = self.realm.encode()
        if self.garbled:
            self.garbled -= 1
            realm = GARBLED
        return (
            b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Digest qop="auth", realm="%s", '
            b'nonce="%d"%s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
            % (realm, self.nonce, stale)
        )


@pytest.fixture
async def camera(
    socket_enabled: None, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[_Camera, IsapiLink]]:
    monkeypatch.setattr(wire, "pick", wire.pick)  # put back afterwards
    challenges.install()
    device = _Camera()
    server = await asyncio.start_server(device, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with aiohttp.ClientSession() as session:
        yield device, IsapiLink(session, Endpoint("127.0.0.1", port, "http"), "u", "p")
    server.close()
    await server.wait_closed()


async def test_garbled_challenge_is_asked_for_again(camera: tuple[_Camera, IsapiLink]) -> None:
    """The nonce runs out after hours and the new challenge is garbled: the next one is used."""
    device, link = camera
    assert (await link.call("GET", PATH)).status == 200
    device.nonce = 2
    device.garbled = 1
    assert (await link.call("GET", PATH)).status == 200
    assert device.probes == 2
    assert device.refused == 0
    assert link.blocked is None


async def test_device_that_stays_garbled_comes_back(camera: tuple[_Camera, IsapiLink]) -> None:
    """Without a usable challenge the read fails as a device fault, and no login is spent."""
    device, link = camera
    await link.call("GET", PATH)
    device.nonce = 2
    device.garbled = 6
    for _ in range(5):
        with pytest.raises(NotIsapi):
            await link.call("GET", PATH)
    assert device.refused == 0
    assert link.blocked is None
    # As soon as the realm is text again the link works, without a reload.
    device.garbled = 0
    assert (await link.call("GET", PATH)).status == 200


def test_pick_leaves_out_only_what_cannot_be_used() -> None:
    bad = Challenge("digest", {"realm": "IP \udcc4\udce3", "nonce": "1"})
    good = Challenge("digest", {"realm": "Kamera Tür", "nonce": "2"})
    basic = Challenge("basic", {"realm": "x"})
    assert challenges.pick([bad, good]) is good
    # Basic would send the password readable, only because the digest was garbled.
    assert challenges.pick([bad, basic]) is None
    assert challenges.pick([basic]) is basic
    assert challenges.pick([]) is None
