"""Regression test: the event router keeps no state for channels it does not know."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from aiohikvision.isapi.wire.feed import FeedFrame
from aiohikvision.parsers.vocabulary import canonical

from custom_components.hikvision_bridge.runtime import router as router_module
from custom_components.hikvision_bridge.runtime.profile import ChannelSource
from custom_components.hikvision_bridge.runtime.raw_events import DYN_KEY
from custom_components.hikvision_bridge.runtime.router import EventRouter, Origin


def _router(known: set[str]):
    bridge = SimpleNamespace(
        profile=SimpleNamespace(channels={c: object() for c in known}),
        entry=SimpleNamespace(entry_id="e"),
        link=object(),
        refresher=MagicMock(),
        ha_device_id=lambda _c: None,
    )
    hass = MagicMock()
    return EventRouter(hass, bridge, 5.0)  # type: ignore[arg-type]


def test_unknown_channel_ids_do_not_create_state() -> None:
    router = _router({"1"})
    origin = Origin("main")
    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        for i in range(500):
            router._intake(origin, FeedFrame("VMD", "active", channel_id=str(1000 + i)))
        router._intake(origin, FeedFrame("VMD", "active", channel_id="1"))
    assert len(router.unknown_channels) <= router_module.MAX_UNKNOWN_CHANNELS
    assert set(router.recent) == {"1"}
    assert set(router._active) == {("1", "motion")} or all(s[0] == "1" for s in router._active)
    assert len(router._timers) <= 1


def test_events_keep_the_channel_the_device_sent() -> None:
    """Diagnostics show the channel id and name each event came with (#87): a recorder that
    numbers its event channels differently from its inputs shows up there."""
    router = _router({"1", "3"})
    origin = Origin("main")
    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        router._intake(origin, FeedFrame("VMD", "active", channel_id="3", channel_name="Camera 01"))
        router._intake(origin, FeedFrame("VMD", "active", channel_id="33", channel_name="Gate"))
        router._intake(
            origin, FeedFrame("linedetection", "active", channel_id="33", channel_name="Gate")
        )
    remembered = router.recent["3"][-1]
    assert remembered["channel"] == "3"
    assert remembered["channel_name"] == "Camera 01"
    assert router.unknown_channels == {
        "33": {"count": 2, "raw_type": "linedetection", "channel_name": "Gate"}
    }


def _hybrid_router():
    """A hybrid DVR like the iDS-7216HQHI-M2/S of #87: analog inputs 1-3, IP cameras 17-18."""
    router = _router(set())
    router._bridge.profile.channels = {
        **{str(n): SimpleNamespace(source=ChannelSource.LOCAL) for n in (1, 2, 3)},
        **{str(n): SimpleNamespace(source=ChannelSource.PROXY) for n in (17, 18)},
    }
    return router


def _dyn(channel: str, kind: str = "VMD") -> FeedFrame:
    return FeedFrame(kind, "active", channel_id=channel, extra={DYN_KEY: True})


def test_dyn_channel_above_32_is_the_analog_input() -> None:
    """The DVR sent the motion of A1 as dynChannelID 33 and of A2 as 34 (#87)."""
    router = _hybrid_router()
    origin = Origin("main")
    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        router._intake(origin, _dyn("33"))
        router._intake(origin, _dyn("34"))
    assert router.is_active("1", "motion")
    assert router.is_active("2", "motion")
    assert router.unknown_channels == {}
    # The diagnostics still show the number the device sent.
    assert router.recent["1"][-1]["channel"] == "33"
    assert router.recent["2"][-1]["channel"] == "34"


def test_only_unlisted_dyn_ids_of_analog_inputs_move() -> None:
    router = _hybrid_router()
    origin = Origin("main")
    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        # A channelID 33 is what the device said, not a dynChannelID.
        router._intake(origin, FeedFrame("VMD", "active", channel_id="33"))
        # 49 - 32 = 17 is an IP camera, 40 - 32 = 8 is no input of this DVR.
        router._intake(origin, _dyn("49"))
        router._intake(origin, _dyn("40"))
        # A listed channel stays where it is, even when sent as dynChannelID.
        router._intake(origin, _dyn("17"))
        # A feed with its own channel map (a camera behind a recorder) is not remapped.
        router._intake(Origin("cam", channel_map={}), _dyn("35"))
    assert set(router.unknown_channels) == {"33", "49", "40", "35"}
    assert router.is_active("17", "motion")
    assert not router.is_active("1", "motion")
    assert not router.is_active("3", "motion")


def _nvr_router():
    """An NVR like the DS-7608NI-I2/8P of #114: IP cameras on channels 1-4."""
    router = _router(set())
    router._bridge.profile.channels = {
        str(n): SimpleNamespace(source=ChannelSource.PROXY) for n in (1, 2, 3, 4)
    }
    return router


def test_alarm_server_channel_above_32_is_the_ip_camera() -> None:
    """The NVR posted its IP cameras 1-4 to the alarm server as channelID 33-36 (#114)."""
    router = _nvr_router()
    origin = Origin("webhook")
    with (
        patch.object(router_module, "async_dispatcher_send"),
        patch.object(router_module, "async_call_later"),
        patch.object(router_module.recordings, "note_event"),
    ):
        router._intake(origin, FeedFrame("fielddetection", "active", channel_id="33"))
        router._intake(origin, FeedFrame("linedetection", "active", channel_id="34"))
        # 37 - 32 = 5 is no camera of this NVR; a dynChannelID means an analog input (#87).
        router._intake(origin, FeedFrame("VMD", "active", channel_id="37"))
        router._intake(origin, _dyn("35"))
    assert router.is_active("1", canonical("fielddetection").value)
    assert router.is_active("2", canonical("linedetection").value)
    assert router.recent["2"][-1]["channel"] == "34"
    assert set(router.unknown_channels) == {"37", "35"}
    assert not router.is_active("3", "motion")
