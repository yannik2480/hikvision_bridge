"""Regression tests for Hikvision NVR heartbeat timestamp offsets (#142)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from aiohikvision.isapi.wire.feed import FeedFrame, FeedStats
from custom_components.hikvision_bridge.runtime.bridge import RecorderAlarmFeed


@pytest.mark.parametrize("hours", [-12, -5, -2, 2, 3, 5, 12])
@pytest.mark.parametrize("event_type", ["illaccess", "VMD", "linedetection"])
def test_fresh_event_survives_incorrect_heartbeat_offset(hours, event_type):
    """A fresh event must not be discarded because the heartbeat clock differs."""
    received = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    delivered = []

    feed = object.__new__(RecorderAlarmFeed)
    feed._link = SimpleNamespace(endpoint=SimpleNamespace(host="test-nvr"))
    feed._on_frame = delivered.append
    feed._clock_offset = timedelta(hours=hours)
    feed._offset_source = "heartbeat"
    feed.stats = FeedStats()

    frame = FeedFrame(
        event_type,
        "active",
        device_time=received,
        received=received,
    )

    feed._deliver(frame, received - timedelta(seconds=30))

    assert delivered == [frame]
    assert feed.stats.backlog_dropped == 0


@pytest.mark.parametrize("hours", [-12, -2, 2, 3, 12])
def test_old_event_is_rejected_after_reconnect(hours):
    """An old event must not be accepted when the recorder reconnects."""
    received = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    delivered = []

    feed = object.__new__(RecorderAlarmFeed)
    feed._link = SimpleNamespace(endpoint=SimpleNamespace(host="test-nvr"))
    feed._on_frame = delivered.append
    feed._clock_offset = timedelta(hours=hours)
    feed._offset_source = "heartbeat"
    feed.stats = FeedStats()

    frame = FeedFrame(
        "illaccess",
        "active",
        device_time=received - timedelta(minutes=30),
        received=received,
    )

    feed._deliver(frame, received - timedelta(seconds=10))

    assert delivered == []
    assert feed.stats.backlog_dropped == 1
