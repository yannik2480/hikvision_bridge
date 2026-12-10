"""Keeps the text of event notifications as the device sent them, for the diagnostics (#87).

The event stream of aiohikvision hands over only the parsed frame. A recorder that puts its
own channel number into the notification (or a second one beside ``channelID``) cant be
told apart from a wrong mapping that way, so the masked text of each event part goes into
the frame's ``extra`` and the router keeps the latest one per channel and event type.

Notifications carry plates, card numbers, names and addresses, so only the structure and
the values of known event fields stay; every other value is masked unless it is a short
number (channel and port ids) or a flag.

It also marks a frame whose channel came from ``dynChannelID`` alone, without a
``channelID``: a hybrid DVR numbers its analog inputs there with an offset (#87), and keeps
the major and minor type and the door of an access controller event, which the parsed frame
leaves out, under the keys the access log uses (#105, #109), and the number of the card it
names, for the bus and the access entity (it stays masked in the kept text, #105).
"""

from __future__ import annotations

import re

from aiohikvision.isapi.wire import feed
from aiohikvision.isapi.wire.feed import FeedFrame, Part
from aiohikvision.isapi.wire.scrub import MASK
from aiohikvision.isapi.wire.xmlview import decode

RAW_KEY = "raw"
DYN_KEY = "dyn_channel"
MAX_RAW = 4096
SHOWN_FIELDS = frozenset(
    name.lower()
    for name in (
        "eventType",
        "eventState",
        "eventDescription",
        "channelID",
        "dynChannelID",
        "channelName",
        "dateTime",
        "activePostCount",
        "inputIOPortID",
        "dynInputIOPortID",
        "IOPortID",
        "regionID",
        "detectionTarget",
        "targetType",
        "TargetType",
        "relationEvent",
        "majorEventType",
        "subEventType",
        "picNum",
        "protocol",
        "protocolType",
    )
)
_SHORT = re.compile(r"-?\d{1,3}|true|false", re.IGNORECASE)
_ELEMENT = re.compile(r"<(?P<tag>[A-Za-z_][\w.:-]*)(?P<attrs>[^<>]*?)>(?P<val>[^<]+)</(?P=tag)>")
_JSON_TEXT = re.compile(r'"(?P<key>[A-Za-z_][\w-]*)"(?P<sep>\s*:\s*)"(?P<val>[^"]*)"')
_JSON_NUMBER = re.compile(r'"(?P<key>[A-Za-z_][\w-]*)"(?P<sep>\s*:\s*)(?P<val>-?\d[\d.]*)')
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_MAC = re.compile(r"\b[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}\b")
# A channelID element or key with a value; an empty <channelID/> does not count.
_CHANNEL_ID = re.compile(r'<(?:\w+:)?channelID>\s*[^<\s]|"channelID"\s*:\s*"?[^",}\s]')
_DYN_CHANNEL_ID = re.compile(r'<(?:\w+:)?dynChannelID>|"dynChannelID"\s*:')
# Fields of an access controller event, and the keys of the access log's frames they fill.
_ACCESS_FIELDS = {"majorEventType": "major", "subEventType": "minor", "doorNo": "door"}
_ACCESS_FIELD = {
    name: re.compile(rf'<(?:\w+:)?{name}>\s*(\d+)\s*<|"{name}"\s*:\s*"?(\d+)')
    for name in _ACCESS_FIELDS
}

# The card of a card access, as the device sends it (digits, at times letters).
_CARD = re.compile(r'<(?:\w+:)?cardNo>\s*([^<\s]+)\s*<|"cardNo"\s*:\s*"?([^",}\s]+)')
CARD_KEY = "card"

_parse_part = feed.frame_from_part


def _shown(name: str, value: str) -> bool:
    value = value.strip()
    name = name.rsplit(":", 1)[-1].lower()
    if name == "cardno":
        return not value  # even a short card number stays out of the diagnostics
    return not value or name in SHOWN_FIELDS or _SHORT.fullmatch(value) is not None


def _element(match: re.Match[str]) -> str:
    if _shown(match["tag"], match["val"]):
        return match[0]
    return f"<{match['tag']}{match['attrs']}>{MASK}</{match['tag']}>"


def _json_pair(match: re.Match[str]) -> str:
    if _shown(match["key"], match["val"]):
        return match[0]
    return f'"{match["key"]}"{match["sep"]}"{MASK}"'


def masked(body: bytes) -> str:
    """The part's text with every value but known event fields and short numbers masked."""
    text = decode(body).strip()
    text = _ELEMENT.sub(_element, text)
    text = _JSON_TEXT.sub(_json_pair, text)
    text = _JSON_NUMBER.sub(_json_pair, text)
    text = _MAC.sub(MASK, _IPV4.sub(MASK, text))
    return text if len(text) <= MAX_RAW else f"{text[:MAX_RAW]}..."


def only_dyn_channel(body: bytes) -> bool:
    """True if the part names its channel by ``dynChannelID`` and has no ``channelID`` value."""
    text = decode(body)
    return _DYN_CHANNEL_ID.search(text) is not None and _CHANNEL_ID.search(text) is None


def access_codes(body: bytes) -> dict[str, int]:
    """The major and minor type and the door of an access controller event, as sent."""
    text = decode(body)
    found = {}
    for name, key in _ACCESS_FIELDS.items():
        if match := _ACCESS_FIELD[name].search(text):
            found[key] = int(match[1] or match[2])
    return found if "major" in found and "minor" in found else {}


def card_number(body: bytes) -> str | None:
    """The card an access controller event names; None when it names none."""
    match = _CARD.search(decode(body))
    return (match[1] or match[2]) if match else None


def frame_from_part(part: Part) -> FeedFrame | bytes | None:
    """``feed.frame_from_part`` that also keeps the masked text of event parts."""
    item = _parse_part(part)
    if isinstance(item, FeedFrame) and not item.heartbeat:
        item.extra[RAW_KEY] = masked(part.body)
        if item.channel_id is not None and only_dyn_channel(part.body):
            item.extra[DYN_KEY] = True
        if codes := access_codes(part.body):
            for key, value in codes.items():
                item.extra.setdefault(key, value)
            if card := card_number(part.body):
                item.extra.setdefault(CARD_KEY, card)
    return item


def install() -> None:
    """Let the event stream reader use :func:`frame_from_part`; it looks the name up per part."""
    # Recheck when bumping aiohikvision: the reader must still call the module function.
    feed.frame_from_part = frame_from_part
