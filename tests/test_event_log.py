"""The recorder's event log as a source of timeline markers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aiohikvision.isapi.wire.link import IsapiLink

from custom_components.hikvision_bridge.runtime import event_log

# What a recorder that records around the clock answered (device clock written with a "Z").
ANSWER = """<?xml version="1.0" encoding="UTF-8" ?>
<CMSearchResult version="1.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">
<searchID>{c77f2c75-0000-4000-8000-000000000003}</searchID>
<responseStatus>true</responseStatus><responseStatusStrg>OK</responseStatusStrg>
<numOfMatches>5</numOfMatches>
<matchList>
%s
</matchList></CMSearchResult>"""


def item(meta: str, at: str, text: str = "Osoba") -> str:
    return (
        "<searchMatchItem><logDescriptor>"
        f"<metaId>log.hikvision.com/{meta}</metaId><StartDateTime>{at}</StartDateTime>"
        f"<localID>D2</localID><additionInformation>{text}</additionInformation>"
        "</logDescriptor></searchMatchItem>"
    )


ITEMS = "".join(
    [
        item("Alarm/motionStart/2", "2026-12-06T12:04:59Z"),
        item("Alarm/motionStop/2", "2026-12-06T12:05:07Z"),
        item("Alarm/motionStart/2", "2026-12-06T12:05:10Z", "Pojazd"),
        item("Alarm/motionStop/2", "2026-12-06T12:05:27Z", "Pojazd"),
        item("Infomation/runStatusInfo", "2026-12-06T12:05:30Z", "Chan[1]"),
        item("Alarm/motionStart/1", "2026-12-06T12:06:00Z", ""),
    ]
)
START = datetime(2026, 12, 6, 11, 0, tzinfo=UTC)
END = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)


def test_parse_reads_alarms_only() -> None:
    entries, items, more = event_log.parse_page(ANSWER % ITEMS, timedelta(0))
    assert items == 6
    assert not more
    assert [(e.channel, e.name, e.begins) for e in entries] == [
        (2, "motion", True),
        (2, "motion", False),
        (2, "motion", True),
        (2, "motion", False),
        (1, "motion", True),
    ]
    assert entries[0].moment == datetime(2026, 12, 6, 12, 4, 59, tzinfo=UTC)


def test_the_device_clock_is_taken_off() -> None:
    # A recorder an hour ahead of UTC writes 12:04:59 for 11:04:59 UTC.
    entries, _, _ = event_log.parse_page(ANSWER % ITEMS, timedelta(hours=1))
    assert entries[0].moment == datetime(2026, 12, 6, 11, 4, 59, tzinfo=UTC)


def test_pair_joins_starts_and_stops_and_names_what_was_seen() -> None:
    entries, _, _ = event_log.parse_page(ANSWER % ITEMS, timedelta(0))
    now = datetime(2026, 12, 6, 12, 8, tzinfo=UTC)
    found = event_log.pair(entries, START, END, now)
    assert [(d.channel, d.kind) for d in found] == [
        (2, "target_human"),
        (2, "target_vehicle"),
        (1, "motion"),
    ]
    assert found[0].end - found[0].start == timedelta(seconds=8)
    # No stop in the log yet: it lasts until now, at most the limit.
    assert found[2].end == now


def test_a_stop_without_its_start_begins_with_the_span_asked_for() -> None:
    answer = ANSWER % item("Alarm/motionStop/1", "2026-12-06T11:20:00Z", "")
    entries, _, _ = event_log.parse_page(answer, timedelta(0))
    [found] = event_log.pair(entries, START, END, END)
    assert (found.start, found.end) == (START, datetime(2026, 12, 6, 11, 20, tzinfo=UTC))


def test_unknown_detections_are_shown_as_events() -> None:
    answer = ANSWER % (
        item("Alarm/alarmInStart/3", "2026-12-06T12:00:00Z", "")
        + item("Alarm/alarmInStop/3", "2026-12-06T12:00:30Z", "")
    )
    entries, _, _ = event_log.parse_page(answer, timedelta(0))
    [found] = event_log.pair(entries, START, END, END)
    assert (found.channel, found.kind) == (3, "event")


def test_the_request_names_the_alarm_log_and_the_device_clock() -> None:
    body = event_log._body(START, END, 100, timedelta(hours=1))
    assert "<metaId>log.std-cgi.com/Alarm</metaId>" in body
    assert "<startTime>2026-12-06T12:00:00Z</startTime>" in body
    assert "<searchResultPostion>100</searchResultPostion>" in body
    assert 'xmlns="http://www.isapi.org/ver20/XMLSchema"' in body


async def test_a_device_without_the_log_is_left_alone_for_a_while(monkeypatch) -> None:
    calls = []

    class Link:
        async def call(self, *_a, **_k):
            calls.append(1)
            raise event_log.BridgeFault("no log")

    async def wall(_link):
        return timedelta(0)

    monkeypatch.setattr(event_log, "wall_offset", wall)
    link: IsapiLink = Link()  # type: ignore[assignment]
    assert await event_log.detections(link, START, END) == []
    assert await event_log.detections(link, START, END) == []
    assert len(calls) == 1
    event_log.forget(link)
