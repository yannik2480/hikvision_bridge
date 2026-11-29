"""Ids reported by the device are restricted and encoded before they reach an ISAPI path."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aiohikvision.isapi.wire.feed import FeedFrame
from aiohikvision.isapi.wire.xmlview import parse
from aiohikvision.models.io import PortKind
from aiohikvision.parsers.ids import seg
from aiohikvision.parsers.io import parse_armed, parse_ports
from aiohikvision.services.linkage import parse_triggers
import pytest

from custom_components.hikvision_bridge.runtime.hookin import WEBHOOK_TOLERANCE, FreshnessGate

NS = 'xmlns="http://www.isapi.org/ver20/XMLSchema"'


def test_io_ports_with_path_tricks_are_ignored() -> None:
    doc = parse(
        f"<IOInputPortList {NS}>"
        "<IOInputPort><id>1</id></IOInputPort>"
        "<IOInputPort><id>../../Security/users</id></IOInputPort>"
        "<IOInputPort><id>1?x=1</id></IOInputPort>"
        "</IOInputPortList>"
    )
    assert [port.id for port in parse_ports(doc, PortKind.INPUT)] == [1]
    assert parse_armed(doc) == {}  # no <enabled> given for the safe one


def test_proxy_and_local_channel_ids_must_be_numeric() -> None:
    proxy = parse(
        f"<IOProxyInputPortList {NS}>"
        "<IOProxyInputPort><id>201</id><IODescriptor>camera</IODescriptor></IOProxyInputPort>"
        "<IOProxyInputPort><id>2/../../x</id><IODescriptor>camera</IODescriptor></IOProxyInputPort>"
        "</IOProxyInputPortList>"
    )
    ports = parse_ports(proxy, PortKind.INPUT, proxy=True)
    assert [(port.id, port.channel) for port in ports] == [(201, "2")]


def test_trigger_ids_are_tokens() -> None:
    doc = parse(
        f"<EventTriggerList {NS}>"
        "<EventTrigger><id>VMD-1</id><eventType>VMD</eventType></EventTrigger>"
        "<EventTrigger><id>../x</id><eventType>VMD</eventType></EventTrigger>"
        "</EventTriggerList>"
    )
    assert [t.trigger_id for t in parse_triggers(doc)] == ["VMD-1"]


@pytest.mark.asyncio
def test_ids_are_percent_encoded_in_paths() -> None:
    assert seg("1/../2") == "1%2F..%2F2"
    assert seg("3#") == "3%23"


def _frame(device_time: datetime | None, raw_type: str = "VMD", state: str = "active") -> FeedFrame:
    return FeedFrame(raw_type=raw_type, state=state, device_time=device_time)


def test_webhook_drops_frames_older_than_registration() -> None:
    since = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    gate = FreshnessGate(since)
    assert not gate.admit(_frame(since - WEBHOOK_TOLERANCE - timedelta(seconds=1)))
    assert not gate.admit(_frame(datetime(2020, 1, 1, tzinfo=UTC)))
    assert gate.dropped == 2
    # A device clock some hours behind still delivers live events right after a restart.
    assert gate.admit(_frame(since - timedelta(hours=9)))
    assert gate.admit(_frame(since + timedelta(minutes=1)))
    assert gate.admit(_frame(None))


def test_webhook_gate_uses_heartbeat_clock_offset() -> None:
    since = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    gate = FreshnessGate(since)
    beat = _frame(since + timedelta(hours=2), "videoloss", "inactive")
    beat.received = since
    assert gate.admit(beat)
    # Device clock runs two hours ahead: corrected, this frame is older than the tolerance.
    stale = since + timedelta(hours=2) - WEBHOOK_TOLERANCE - timedelta(seconds=30)
    assert not gate.admit(_frame(stale))
    assert gate.admit(_frame(since + timedelta(hours=2) + timedelta(seconds=1)))
