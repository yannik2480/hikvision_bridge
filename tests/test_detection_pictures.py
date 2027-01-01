"""Pictures of single detections in the clip list: read from the recorder's picture track (#133)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re
from types import SimpleNamespace

from aiohikvision.parsers.media import SEARCH
from aiohttp import ClientSession, web
from homeassistant.components.http import KEY_HASS
from homeassistant.core import HomeAssistant
import pytest

from custom_components.hikvision_bridge import views
from custom_components.hikvision_bridge.runtime import pictures
from custom_components.hikvision_bridge.runtime.recordings import Recording
from custom_components.hikvision_bridge.views import DetectionPictureView
from tests.model.test_recordings import match, result
from tests.test_panel import PANEL_SCRIPT, _method, _setup

PICTURE_PATH = "/picture/Streaming/tracks/103/"
NOON = datetime(2026, 12, 19, 12, tzinfo=UTC)
JPEG = b"\xff\xd8\xff\xe0near\xff\xd9"


def _picture_item(moment_on_device: datetime, name: str) -> str:
    """A search match of a picture, the way recorders list them (an http address)."""
    stamp = f"{moment_on_device:%Y%m%dT%H%M%SZ}"
    return (
        "<searchMatchItem><trackID>103</trackID><timeSpan>"
        f"<startTime>{moment_on_device:%Y-%m-%dT%H:%M:%SZ}</startTime>"
        f"<endTime>{moment_on_device:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan>"
        "<mediaSegmentDescriptor><contentType>picture</contentType><codecType>jpeg</codecType>"
        f"<playbackURI>http://192.0.2.10/picture/Streaming/tracks/103/?starttime={stamp}"
        f"&amp;endtime={stamp}&amp;name={name}&amp;size=10</playbackURI>"
        "<lockStatus>unlock</lockStatus><name></name></mediaSegmentDescriptor><metadataMatches>"
        "<metadataDescriptor>recordType.meta.hikvision.com/timing</metadataDescriptor>"
        "</metadataMatches></searchMatchItem>"
    )


def _searcher(*, with_pictures: bool = True, video: list[str] | None = None):
    """Answers picture searches (track 103) with two pictures near the span's start."""
    searches: list[str] = []

    def respond(_method: str, body: str) -> web.Response:
        track = re.search(r"<trackID>(\d+)</trackID>", body)[1]
        start = datetime.strptime(
            re.search(r"<startTime>([^<]+)</startTime>", body)[1], "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=UTC)
        if track != "103":
            return web.Response(text=result(video or [], "OK"), content_type="application/xml")
        searches.append(body)
        items = (
            [
                _picture_item(start + timedelta(seconds=1), "near"),
                _picture_item(start + timedelta(seconds=9), "far"),
            ]
            if with_pictures
            else []
        )
        return web.Response(text=result(items, "OK"), content_type="application/xml")

    respond.searches = searches
    return respond


async def _get(hass: HomeAssistant, view: DetectionPictureView, entry_id: str, at: str):
    request = SimpleNamespace(app={KEY_HASS: hass})
    return await view.get(request, entry_id, "1", "card", at)


def _moment(ago: timedelta) -> str:
    return str(int((datetime.now(UTC) - ago).timestamp()))


def test_picture_track_beside_the_video_tracks() -> None:
    assert pictures.picture_track("101") == "103"
    assert pictures.picture_track("102") == "103"
    assert pictures.picture_track("3301") == "3303"
    assert pictures.picture_track("103") is None
    assert pictures.picture_track("main") is None


def test_only_picture_addresses_are_read() -> None:
    path = pictures.picture_path(
        "http://192.0.2.10/picture/Streaming/tracks/103/?starttime=20261219T094013Z"
        "&amp;endtime=20261219T094013Z&amp;name=ch00001_0101&amp;size=104266"
    )
    assert path == (
        "/picture/Streaming/tracks/103/?starttime=20261219T094013Z"
        "&endtime=20261219T094013Z&name=ch00001_0101&size=104266"
    )
    # A video file, another resource of the device or a strange query is no picture.
    assert pictures.picture_path("rtsp://192.0.2.10/Streaming/tracks/101/?starttime=x") is None
    assert pictures.picture_path("http://192.0.2.10/ISAPI/Security/users?x=1") is None
    assert pictures.picture_path("http://192.0.2.10/picture/Streaming/tracks/103/?a=<b>") is None


async def test_picture_closest_to_the_detection(hass: HomeAssistant, serve) -> None:
    device, entry = await _setup(hass, serve)
    searcher = _searcher()
    device.responders[SEARCH] = searcher
    device.responders[PICTURE_PATH] = lambda _m, _b: web.Response(
        body=JPEG, content_type="image/jpeg"
    )
    view = DetectionPictureView()
    at = _moment(timedelta(hours=1))
    first = await _get(hass, view, entry.entry_id, at)
    assert first.status == 200
    assert first.body == JPEG
    assert first.content_type == "image/jpeg"
    read = [path for method, path in device.requests if path.startswith(PICTURE_PATH)]
    assert len(read) == 1
    assert "name=near" in read[0]
    # Asked again, the picture comes from the cache: no new search, no new read.
    again = await _get(hass, view, entry.entry_id, at)
    assert again.body == JPEG
    assert len(searcher.searches) == 1
    assert len([p for _m, p in device.requests if p.startswith(PICTURE_PATH)]) == 1


def _still(second: int, size: int | None) -> Recording:
    moment = NOON + timedelta(seconds=second)
    return Recording("103", moment, moment, "event", f"http://192.0.2.10/{second}", size=size)


@pytest.mark.parametrize(
    ("kept", "at", "second"),
    [
        # The pictures of #133: stills of the recorder and the camera's own one of the vehicle.
        ([(31, 46), (33, 208), (35, 46), (39, 46), (43, 46)], 31, 33),
        ([(10, 47), (11, 212), (14, 47)], 14, 11),
        # Stills on a schedule differ a little in size: the closest one counts.
        ([(0, 42), (4, 81), (8, 50)], 7, 8),
        # The camera's picture of another detection is too far away.
        ([(0, 46), (12, 210)], 1, 0),
        ([(0, None), (4, None)], 3, 4),
    ],
)
def test_the_cameras_own_picture_comes_first(
    kept: list[tuple[int, int | None]], at: int, second: int
) -> None:
    found = [_still(*item) for item in kept]
    best = pictures.best_picture(found, NOON + timedelta(seconds=at))
    assert best.start == NOON + timedelta(seconds=second)


async def test_moment_without_picture(hass: HomeAssistant, serve) -> None:
    device, entry = await _setup(hass, serve)
    searcher = _searcher(with_pictures=False)
    device.responders[SEARCH] = searcher
    view = DetectionPictureView()
    # Long past: the device has none there for good, which is remembered.
    past = _moment(timedelta(hours=1))
    for _ in range(2):
        assert (await _get(hass, view, entry.entry_id, past)).status == 404
    assert len(searcher.searches) == 1
    # Just now: the picture may not be stored yet, so it is asked again next time.
    recent = _moment(timedelta(seconds=3))
    for _ in range(2):
        assert (await _get(hass, view, entry.entry_id, recent)).status == 404
    assert len(searcher.searches) == 3


async def test_device_without_picture_search_is_left_alone(hass: HomeAssistant, serve) -> None:
    device, entry = await _setup(hass, serve)
    device.responders[SEARCH] = lambda _m, _b: web.Response(
        status=500,
        text="<ResponseStatus><statusCode>6</statusCode><subStatusCode>deviceError</subStatusCode></ResponseStatus>",
        content_type="application/xml",
    )
    view = DetectionPictureView()
    assert (await _get(hass, view, entry.entry_id, _moment(timedelta(hours=1)))).status == 404
    assert not view._cache
    searches = sum(1 for method, path in device.requests if path == SEARCH)
    assert (await _get(hass, view, entry.entry_id, _moment(timedelta(hours=2)))).status == 404
    assert sum(1 for method, path in device.requests if path == SEARCH) == searches


async def test_bad_moment_or_channel(hass: HomeAssistant, serve) -> None:
    _, entry = await _setup(hass, serve)
    view = DetectionPictureView()
    request = SimpleNamespace(app={KEY_HASS: hass})
    assert (await view.get(request, entry.entry_id, "1", "card", "abc")).status == 404
    assert (await view.get(request, entry.entry_id, "1", "card", "1" * 20)).status == 404
    assert (
        await view.get(request, entry.entry_id, "9", "card", _moment(timedelta()))
    ).status == 404
    assert (await view.get(request, "nope", "1", "card", _moment(timedelta()))).status == 404


async def test_detection_pictures_need_a_login(
    hass: HomeAssistant, serve, hass_client_no_auth
) -> None:
    _, entry = await _setup(hass, serve)
    client: ClientSession = await hass_client_no_auth()
    path = views.DETECTION_PICTURE_URL.format(
        entry_id=entry.entry_id, channel_id="1", source="card", at=_moment(timedelta(hours=1))
    )
    assert (await client.get(path)).status == 401


def test_clip_list_has_a_clip_per_detection() -> None:
    """Continuous recordings give one clip per detection, shown by the device's picture (#133)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    clip_list = _method(script, "function clipListOf(recordings, events) {")
    assert 'clip.kind === "continuous"' in clip_list
    assert "ev.start - DETECTION_BEFORE" in clip_list
    assert "Math.max(ev.start, ev.end) + DETECTION_AFTER" in clip_list
    assert "if (last && start <= last.end)" in clip_list
    render = _method(script, "  _clipsOfCamera({ camera, source, data }) {")
    assert "data.events.filter((ev) => !this.hiddenEvents.has(ev.kind))" in render
    assert "clipListOf(data.recordings, shown)" in render
    assert "/detection_picture/${base}/${Math.floor(at / 1000)}" in render
    assert "/thumbnail/${base}/${clip.token}" in render
    # A detection's clip goes on to the next clip at its end, only when played across it.
    frame = _method(script, "  _frame() {")
    assert "this._nextDetection(this.player.position);" in frame
    step = _method(script, "  _nextDetection(position) {")
    assert "position - last > 2000" in step
    assert "(c.at != null || several) && last < c.end && position >= c.end" in step
    toggle = _method(script, "  toggleEvent(kind) {")
    assert "this._renderClips();" in toggle


def test_event_clips_show_the_stored_picture_first() -> None:
    """Event recordings show the device's picture of the detection, else the file's first (#133)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    render = _method(script, "  _clipsOfCamera({ camera, source, data }) {")
    assert "const at = moment(clip);" in render
    # The picture is the one of the most telling event: the vehicle, not the motion before it.
    assert "if (clip.at != null) return tellingMoment(clip, shown);" in render
    telling = script[script.index("function tellingMoment(clip, events) {") :]
    assert "rank > 0 || (rank === 0 && ev.start < best.start)" in telling[:700]
    # Only an event recording falls back: the first picture of hours of video shows no detection.
    assert "fallback: at != null && clip.at == null ? first : null" in render
    load = _method(script, "  async _loadPicture(img, clip, shown, failed) {")
    assert "return load(clip.fallback);" in load
    assert "misses.get(clip.base) >= PICTURE_MISSES" in load


def test_clip_picture_opens_large() -> None:
    """The large picture of a clip goes to its neighbours, plays it and keeps its read state (#135)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert 'data-action="preview"' in _method(script, "  _renderClips(force = false) {")
    preview = _method(script, '  _preview(clip, direction = "next") {')
    assert "dialog.showModal();" in preview
    # The events belong to the camera of the clip, not always the one playing (#138).
    assert "if (unread.length) this._markRead(unread, true, clip.camera);" in preview
    # The list may be read again while the picture is open: a clip that is gone goes by time.
    step = _method(script, "  _previewStep(direction) {")
    assert "c.start > at" in step
    assert "c.start < at" in step
    # Markers of the recorder have no read state to change.
    assert "!ev.recorder &&" in _method(script, "  _eventsOf(clip) {")
    # A picture that comes late for an earlier clip is not shown for the current one.
    load = _method(script, "  async _loadPicture(img, clip, shown, failed) {")
    assert "if (img.clip === clip) img.src = address;" in load


def test_loaded_pictures_are_not_loaded_again() -> None:
    """A picture keeps its signed address, so the large one comes from the browser's cache (#138)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    load = _method(script, "  async _loadPicture(img, clip, shown, failed) {")
    assert "await this._signPicture(path)" in load
    sign = _method(script, "  _signPicture(path) {")
    assert "if (known && now - known.at < SIGNED_FOR) return known.address;" in sign
    # Signatures end with a restart of Home Assistant; an old one counts as a failed login there.
    assert 'addEventListener?.("disconnected", this._forgetSigned)' in script
    assert 'removeEventListener?.("disconnected", this._forgetSigned)' in _method(
        script, "  destroy() {\n    clearInterval(this._tick);"
    )


def test_squeezed_stills_get_the_cameras_shape() -> None:
    """A 4CIF still of a wide camera is shown in the camera's shape, not cut off (#133)."""
    script = PANEL_SCRIPT.read_text(encoding="utf-8")
    assert "() => this._shapePicture(img)" in _method(script, "  _loadCard(img) {")
    assert "shown();" in _method(script, "  async _loadPicture(img, clip, shown, failed) {")
    shape = _method(script, "  _shapePicture(img) {")
    assert "const shape = cameraShape(img.clip?.camera);" in shape
    assert 'classList.toggle("squeezed", Boolean(squeezed))' in shape
    assert ".clip-card img.squeezed {" in script
    assert "fitShape(this.video, this.camera);" in _method(script, "  _fit() {")
    assert "const shape = cameraShape(camera);" in script


def test_video_search_items_are_no_pictures() -> None:
    """A video match on the picture track (some devices) is not read as a picture."""
    item = match(datetime(2026, 12, 19, 9, tzinfo=UTC), 1, "timing", "v", track="103")
    uri = re.search(r"<playbackURI>([^<]+)</playbackURI>", item)[1]
    assert pictures.picture_path(uri) is None
