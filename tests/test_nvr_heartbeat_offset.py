"""Recorders whose heartbeats and events disagree about the time zone (#142)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from aiohikvision.isapi.wire.feed import FeedFrame, FeedStats
import pytest

from custom_components.hikvision_bridge.runtime.bridge import RecorderAlarmFeed

RECEIVED = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

# Minutes the stamps of the heartbeats and of the events are ahead of the real time.
CLOCKS = [
    pytest.param(0, 0, id="correct"),
    *(pytest.param(h * 60, 0, id=f"heartbeat {h:+} h") for h in (-12, -5, -2, 2, 3, 5, 12)),
    pytest.param(330, 0, id="heartbeat +5:30 h"),
    pytest.param(120, 120, id="both +2 h"),
    pytest.param(-120, -120, id="both -2 h"),
    pytest.param(-7, -7, id="clock 7 min slow"),
    pytest.param(7, 7, id="clock 7 min fast"),
    pytest.param(-30, -30, id="clock 30 min slow"),
    pytest.param(30, 30, id="clock 30 min fast"),
    pytest.param(113, -7, id="heartbeat +2 h, clock 7 min slow"),
]


def deliver(heartbeat: int, event: int, age: int, raw_type: str = "VMD") -> tuple[bool, int]:
    """Whether an event ``age`` minutes old arrives ten seconds after connecting, and the drops."""
    delivered: list[FeedFrame] = []
    offset = timedelta(minutes=heartbeat)
    feed = object.__new__(RecorderAlarmFeed)
    feed._link = SimpleNamespace(endpoint=SimpleNamespace(host="test-nvr"))
    feed._on_frame = delivered.append
    feed._clock_offset = offset
    feed._offset_source = "heartbeat"
    feed.stats = FeedStats()
    stamp = RECEIVED + timedelta(minutes=event - age)
    frame = FeedFrame(raw_type, "active", device_time=stamp, received=RECEIVED)

    feed._deliver(frame, RECEIVED - timedelta(seconds=10))

    # Diagnostics and the audit still show what the heartbeats said.
    assert feed.clock_offset == offset
    return bool(delivered), feed.stats.backlog_dropped


@pytest.mark.parametrize("raw_type", ["illaccess", "VMD", "linedetection"])
@pytest.mark.parametrize(("heartbeat", "event"), CLOCKS)
def test_fresh_event_arrives(heartbeat: int, event: int, raw_type: str) -> None:
    assert deliver(heartbeat, event, 0, raw_type) == (True, 0)


@pytest.mark.parametrize("age", [10, 50, 95, 200, 1440])
@pytest.mark.parametrize(("heartbeat", "event"), CLOCKS)
def test_old_event_is_dropped_after_a_reconnect(heartbeat: int, event: int, age: int) -> None:
    assert deliver(heartbeat, event, age) == (False, 1)
