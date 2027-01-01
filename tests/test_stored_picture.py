"""The recorder's picture of the last detection as an image entity (#141)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from aiohikvision.isapi.wire.feed import FeedFrame
from aiohikvision.parsers.vocabulary import Kind
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
import pytest

from custom_components.hikvision_bridge import image
from custom_components.hikvision_bridge.runtime import pictures
from custom_components.hikvision_bridge.runtime.router import Hit, signal_trigger
from tests.test_panel import _setup


class _Recorder:
    """Stands in for ``pictures.picture_at``: gives ``answers`` in turn."""

    def __init__(self, *answers: bytes | None) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, datetime]] = []

    async def __call__(self, _link, track: str, moment: datetime) -> bytes | None:
        self.asked.append((track, moment))
        return self.answers.pop(0)


async def _entity(hass: HomeAssistant, serve) -> tuple[object, str]:
    _device, entry = await _setup(hass, serve)
    registry = er.async_get(hass)
    found = next(
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id.endswith("_ch1_stored_picture")
    )
    assert found.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    registry.async_update_entity(found.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry, found.entity_id


async def _looked(hass: HomeAssistant, entity_id: str) -> None:
    """Wait for the look only: the event stream is a background task without an end."""
    await asyncio.sleep(0)
    await asyncio.wait_for(hass.data["image"].get_entity(entity_id)._looking, 5)
    await hass.async_block_till_done()


def _hit(hass: HomeAssistant, entry, kind: Kind, channel: str = "1") -> datetime:
    frame = FeedFrame(raw_type=kind.value, state="active", received=datetime.now(UTC))
    async_dispatcher_send(hass, signal_trigger(entry.entry_id), Hit(channel, kind, frame))
    return frame.received


async def test_picture_comes_once_it_is_stored(
    hass: HomeAssistant, serve, hass_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(image, "STORED_WAITS", (0, 0, 0))
    recorder = _Recorder(None, b"\xff\xd8car")
    monkeypatch.setattr(pictures, "picture_at", recorder)
    entry, entity_id = await _entity(hass, serve)
    _hit(hass, entry, Kind.LINE_CROSSING, channel="2")
    _hit(hass, entry, Kind.VIDEO_LOSS)
    at = _hit(hass, entry, Kind.LINE_CROSSING)
    await _looked(hass, entity_id)
    assert recorder.asked == [("101", at)] * 2
    state = hass.states.get(entity_id)
    assert state.state == at.isoformat()
    assert state.attributes["kind"] == Kind.LINE_CROSSING.value
    client = await hass_client()
    reply = await client.get(f"/api/image_proxy/{entity_id}")
    assert await reply.read() == b"\xff\xd8car"

    # A detection without a picture leaves the last one.
    recorder.answers = [b""]
    _hit(hass, entry, Kind.MOTION)
    await _looked(hass, entity_id)
    assert hass.states.get(entity_id).state == at.isoformat()
    assert not recorder.answers


async def test_telling_detection_replaces_motion(
    hass: HomeAssistant, serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(image, "STORED_WAITS", (0.05,))
    recorder = _Recorder(b"\xff\xd8", b"\xff\xd8")
    monkeypatch.setattr(pictures, "picture_at", recorder)
    entry, entity_id = await _entity(hass, serve)
    _hit(hass, entry, Kind.MOTION)
    await asyncio.sleep(0)
    at = _hit(hass, entry, Kind.INTRUSION)
    await asyncio.sleep(0)
    _hit(hass, entry, Kind.MOTION)
    _hit(hass, entry, Kind.LINE_CROSSING)
    await _looked(hass, entity_id)
    assert [moment for _track, moment in recorder.asked] == [at]
    assert hass.states.get(entity_id).attributes["kind"] == Kind.INTRUSION.value


async def test_looking_ends_with_the_entry(
    hass: HomeAssistant, serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(image, "STORED_WAITS", (60,))
    recorder = _Recorder()
    monkeypatch.setattr(pictures, "picture_at", recorder)
    entry, _entity_id = await _entity(hass, serve)
    _hit(hass, entry, Kind.MOTION)
    await asyncio.sleep(0)
    await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.sleep(0.05)
    assert not recorder.asked
