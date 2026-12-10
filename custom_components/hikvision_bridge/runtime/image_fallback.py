"""Image settings of a camera that a recorder passes through.

A recorder refuses (HTTP 400, ``invalidContent``) the write of an image setting of its IP
channels the way the library writes it: the whole sub-resource of the section at its lower case
path (``.../supplementLight``, ``.../color``). Its own web page writes a small document of the
channel (``ImageChannel`` with the section's elements) at ``/ISAPI/Image/channels/<ch>`` for
colour settings, and a section at its own name (``.../SupplementLight``) for the light, and gets
both accepted. A refused write is tried once more at the section's name and then as that small
channel document; a recorder that takes the first write is never asked twice.
"""

from __future__ import annotations

from dataclasses import replace
import logging
from weakref import WeakSet
from xml.etree import ElementTree as ET

from aiohikvision.isapi.wire.faults import DeviceRejected
from aiohikvision.isapi.wire.link import IsapiLink
from aiohikvision.parsers.ids import seg
from aiohikvision.services import settings
from aiohikvision.services.settings import image
from aiohikvision.services.write import VerifyMismatch, patch_and_verify, reads_back_as
from defusedxml.ElementTree import fromstring

_LOGGER = logging.getLogger(__name__)
# Recorders (their links) that took a channel document after refusing the library's write: their
# image settings are written that way first from then on, as the library's write is refused there
# again and again (and at times accepted), each refusal costing a round trip.
_DOCUMENT_FIRST: WeakSet[IsapiLink] = WeakSet()
_REFUSED = 400
# What the channel document of a write has besides the section (the way the web page writes).
_HEAD = ("id", "enabled", "videoInputID")


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _child(node: ET.Element, name: str) -> ET.Element | None:
    return next((item for item in node if _local(item.tag).lower() == name.lower()), None)


def _find(node: ET.Element, path: str) -> ET.Element | None:
    for name in path.split("/"):
        found = _child(node, name)
        if found is None:
            return None
        node = found
    return node


def channel_document(text: str, section: str, field: str, value: str) -> str | None:
    """The small ``ImageChannel`` document that sets ``field`` of ``section``, or None.

    ``text`` is the channel's image document as the recorder gives it: the head elements and the
    one section are kept, with the value changed, and nothing else.
    """
    root = fromstring(text)
    node = _child(root, section)
    target = _find(node, field) if node is not None else None
    if node is None or target is None:
        return None
    target.text = value
    namespace = root.tag.partition("}")[0].lstrip("{")
    if namespace:
        ET.register_namespace("", namespace)
    out = ET.Element(root.tag, {key: item for key, item in root.attrib.items() if key == "version"})
    for name in _HEAD:
        if (head := _child(root, name)) is not None:
            out.append(head)
    out.append(node)
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(out, encoding="unicode")


async def _write_channel(
    link: IsapiLink, channel_id: str, key: str, field: str, value: str
) -> None:
    setting = image.BY_KEY[key]
    path = image.IMAGE_PATH.format(ch=seg(channel_id))
    document = channel_document((await link.call("GET", path)).text, setting.section, field, value)
    if document is None:
        message = f"{path} has no {setting.section}/{field}"
        raise DeviceRejected(message, _REFUSED, "invalidContent")
    await link.write_xml(path, document)
    actual = _find(fromstring((await link.call("GET", path)).text), f"{setting.section}/{field}")
    if actual is not None and not reads_back_as(actual.text or "", value):
        message = f"{field} did not stick"
        raise VerifyMismatch(message, 200, "verify", element=field)


async def write(link: IsapiLink, channel_id: str, key: str, field: str, value: str) -> None:
    """Write an image setting; where the recorder refuses it, the ways of its web page."""
    if link in _DOCUMENT_FIRST:
        try:
            await _write_channel(link, channel_id, key, field, value)
            return
        except DeviceRejected as err:
            if err.status != _REFUSED:
                raise
    try:
        await image.write(link, channel_id, key, field, value)
        return
    except DeviceRejected as err:
        if err.status != _REFUSED:
            raise
    setting = image.BY_KEY[key]
    if setting.section != setting.resource:
        path = f"{image.IMAGE_PATH.format(ch=seg(channel_id))}/{setting.section}"
        _LOGGER.debug("Retrying the image setting %s at %s", key, path)
        try:
            await patch_and_verify(link, path, {field: value})
            return
        except DeviceRejected as err:
            if err.status != _REFUSED:
                raise
    _LOGGER.debug("Retrying the image setting %s as a channel document", key)
    await _write_channel(link, channel_id, key, field, value)
    _DOCUMENT_FIRST.add(link)


def install() -> None:
    """Let the library's image settings write through :func:`write`; safe to call again."""
    source = settings.SOURCES["image"]
    if source.write is write:
        return
    patched = replace(source, write=write)
    settings.SOURCES["image"] = patched
    settings._ALL_SOURCES["image"] = patched
