"""A refused write of an image setting is tried the ways the recorder's web page writes it."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohikvision.isapi.wire.faults import DeviceRejected
from aiohikvision.services import settings
import pytest

from custom_components.hikvision_bridge.runtime import image_fallback

IMAGE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<ImageChannel version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">'
    "<id>2</id><enabled>true</enabled><videoInputID>2</videoInputID>"
    "<Color><brightnessLevel>33</brightnessLevel><contrastLevel>62</contrastLevel>"
    "<saturationLevel>67</saturationLevel></Color><Sharpness><SharpnessLevel>50</SharpnessLevel></Sharpness>"
    "</ImageChannel>"
)


def _refused() -> DeviceRejected:
    return DeviceRejected("HTTP 400", 400, "invalidContent")


class _Link:
    """A recorder that takes only the channel document, as a web page writes it."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, str]] = []
        self.value = "33"

    async def call(self, method: str, path: str, **_: object) -> SimpleNamespace:
        return SimpleNamespace(
            text=IMAGE.replace("<brightnessLevel>33<", f"<brightnessLevel>{self.value}<")
        )

    async def write_xml(self, path: str, document: str) -> None:
        self.writes.append((path, document))
        self.value = "46"


def test_channel_document_keeps_the_head_and_the_section_only() -> None:
    document = image_fallback.channel_document(IMAGE, "Color", "brightnessLevel", "46")
    assert document is not None
    assert "<brightnessLevel>46</brightnessLevel>" in document
    assert "<contrastLevel>62</contrastLevel>" in document
    assert "<id>2</id>" in document
    assert "Sharpness" not in document
    assert 'xmlns="http://www.isapi.org/ver20/XMLSchema"' in document


def test_channel_document_without_the_field_is_none() -> None:
    assert image_fallback.channel_document(IMAGE, "Color", "nope", "1") is None
    assert image_fallback.channel_document(IMAGE, "WDR", "mode", "close") is None


async def test_refused_write_is_retried_as_a_channel_document() -> None:
    link = _Link()
    with (
        patch.object(image_fallback.image, "write", AsyncMock(side_effect=_refused())),
        patch.object(image_fallback, "patch_and_verify", AsyncMock(side_effect=_refused())),
    ):
        await image_fallback.write(link, "2", "brightness", "brightnessLevel", "46")
    path, document = link.writes[0]
    assert path == "/ISAPI/Image/channels/2"
    assert "<brightnessLevel>46</brightnessLevel>" in document


async def test_refused_write_is_retried_at_the_section_path() -> None:
    patched = AsyncMock()
    with (
        patch.object(image_fallback.image, "write", AsyncMock(side_effect=_refused())),
        patch.object(image_fallback, "patch_and_verify", patched),
    ):
        await image_fallback.write(
            _Link(), "2", "supplement_light", "supplementLightMode", "colorVuWhiteLight"
        )
    assert patched.await_args.args[1] == "/ISAPI/Image/channels/2/SupplementLight"
    assert patched.await_args.args[2] == {"supplementLightMode": "colorVuWhiteLight"}


async def test_a_recorder_that_took_a_document_gets_it_first() -> None:
    link = _Link()
    first = AsyncMock(side_effect=_refused())
    with (
        patch.object(image_fallback.image, "write", first),
        patch.object(image_fallback, "patch_and_verify", AsyncMock(side_effect=_refused())),
    ):
        await image_fallback.write(link, "2", "brightness", "brightnessLevel", "46")
        link.value = "33"
        await image_fallback.write(link, "2", "brightness", "brightnessLevel", "46")
    assert first.await_count == 1
    assert len(link.writes) == 2


async def test_accepted_write_is_not_repeated() -> None:
    patched = AsyncMock()
    link = _Link()
    with (
        patch.object(image_fallback.image, "write", AsyncMock()),
        patch.object(image_fallback, "patch_and_verify", patched),
    ):
        await image_fallback.write(link, "2", "brightness", "brightnessLevel", "46")
    patched.assert_not_awaited()
    assert link.writes == []


async def test_other_refusals_are_raised() -> None:
    link = _Link()
    with (
        patch.object(
            image_fallback.image, "write", AsyncMock(side_effect=DeviceRejected("HTTP 403", 403))
        ),
        pytest.raises(DeviceRejected),
    ):
        await image_fallback.write(link, "2", "brightness", "brightnessLevel", "46")
    assert link.writes == []


def test_install_replaces_the_image_write_once() -> None:
    image_fallback.install()
    image_fallback.install()
    assert settings.SOURCES["image"].write is image_fallback.write
    assert settings.source_of("image").write is image_fallback.write
