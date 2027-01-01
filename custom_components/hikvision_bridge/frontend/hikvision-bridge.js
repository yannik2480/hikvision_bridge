/*
 * Hikvision Bridge recordings: sidebar panel <hikvision-bridge-panel> and dashboard card
 * <hikvision-bridge-card>. Plain custom elements, no build step; colours come from the
 * Home Assistant theme.
 */

const DOMAIN = "hikvision_bridge";
const BASE = new URL(".", import.meta.url).pathname;
const HOUR = 3600e3;
const DAY = 24 * HOUR;
// Each step below 15 minutes halves the view: 7.5, 3.75 and 1.875 minutes (8x deeper than before).
const ZOOMS = [DAY, 12 * HOUR, 6 * HOUR, 2 * HOUR, HOUR, 15 * 60e3, 7.5 * 60e3, 3.75 * 60e3, 1.875 * 60e3];

// A timeline scrolled by hand and a clip list scrolled by hand follow the playhead again after
// this long without use.
const FOLLOW_RESUME = 15e3;

// Two fingers on the timeline zoom one step each time their distance changes by this factor.
const PINCH_STEP = 1.5;
const HEVC = 'video/mp4; codecs="hvc1.1.6.L153.B0"';
// Whether this browser plays H.265 of a picture size, by size (see Player.playsOriginal). A graphics card
// can know H.265 and still refuse large pictures: some stop at 4096x2304, below 4608x2592.
const HEVC_FITS = new Map();
// Playback speeds of recordings, as the Hik-Connect app offers them.
const SPEEDS = [0.5, 1, 2, 4, 8];
// Digital zoom of the panel video: from the whole picture up to this magnification.
const VIDEO_ZOOM_MIN = 1;
const VIDEO_ZOOM_MAX = 8;
// Live WebRTC gives up after this long and the view falls back to HLS.
const RTC_START_MS = 6000;

// English texts; translations come from the integration (selector "ui").
const TEXT = {
  live: "Live",
  playback: "Playback",
  quality: "Quality",
  speed: "Speed",
  auto: "Auto",
  low: "Low",
  high: "High",
  original: "Original",
  compatible: "H.264",
  cameras: "Cameras",
  no_cameras: "No cameras found.",
  no_recordings: "No recordings on this day.",
  loading: "Loading recordings...",
  no_recording: "No recording from this time on.",
  decode_skipped: "A damaged part of the recording was skipped.",
  decode_failed: "This part of the recording cannot be played.",
  playback_encrypted: "The recording is encrypted and the verification code does not fit. Enter it in the integration options.",
  playback_unreadable: "The video from the camera could not be read, often because of a weak connection (for example Wi-Fi). Try again or choose a lower quality. If the recordings are encrypted, check the verification code in the integration options.",
  live_encrypted: "The live stream is encrypted (Hik-Connect stream encryption) and cannot be played here.",
  playback_busy: "The camera is already playing a recording elsewhere. Try again in a moment.",
  playback_auth: "The device rejected the login.",
  playback_failed: "Playback failed.",
  no_ffmpeg: "ffmpeg is not available in Home Assistant.",
  live_unavailable: "No live stream for this camera.",
  hevc_hint: "This browser cannot play H.265 recordings; 'Compatible' converts them (slow on small machines).",
  today: "Today",
  previous_event: "Previous event",
  next_event: "Next event",
  back: "10 seconds back",
  forward: "10 seconds forward",
  play: "Play",
  pause: "Pause",
  download: "Download this recording",
  fullscreen: "Full screen",
  sound_on: "Sound on",
  sound_off: "Sound off",
  volume: "Volume",
  no_sound: "No sound from this stream.",
  zoom_in: "Zoom in",
  zoom_out: "Zoom out",
  previous_day: "Previous day",
  next_day: "Next day",
  unread: "Unread",
  mark_all_read: "Mark all read",
  source: "Source",
  recorder: "Recorder",
  card: "Memory card",
  select_camera: "Select a camera.",
  cameras_top: "Cameras above the video",
  cameras_left: "Cameras beside the video",
  all_devices: "All devices",
  device_filter: "Show the cameras of this device",
  pick_day: "Choose a day",
  previous_month: "Previous month",
  next_month: "Next month",
  recording_days: "Days with recordings",
  view_timeline: "Timeline",
  view_clips: "Clips",
  no_picture: "No picture",
  preview: "Large picture",
  mark_read: "Mark as read",
  mark_unread: "Mark as unread",
  close: "Close",
  all_cameras: "All cameras",
  wall_size: "Cameras at once",
  previous_cameras: "Previous cameras",
  next_cameras: "Next cameras",
  no_recording_now: "No recording at this time.",
  hevc_wall: "This browser cannot play this H.265 recording. Open the camera to watch it converted.",
};

const KIND_COLORS = {
  continuous: "#4f8fdb",
  motion: "#f5a524",
  alarm: "#e5484d",
  event: "#a855f7",
  manual: "#22b8cf",
  other: "#8b8d98",
};
const EVENT_COLORS = {
  motion: "#f5a524",
  intrusion: "#e5484d",
  line_crossing: "#ec4899",
  region_entrance: "#a855f7",
  region_exiting: "#8b5cf6",
  tamper: "#ef4444",
  video_loss: "#71717a",
  scene_change: "#14b8a6",
  pir: "#f97316",
  target_human: "#22c55e",
  target_vehicle: "#06b6d4",
};
// All symbols of the panel are Material Design Icons (pictogrammers.com, Apache License 2.0), as on
// the project's website. Those of the event kinds:
const SYMBOL_PATHS = {
  person: "M12,4A4,4 0 0,1 16,8A4,4 0 0,1 12,12A4,4 0 0,1 8,8A4,4 0 0,1 12,4M12,14C16.42,14 20,15.79 20,18V20H4V18C4,15.79 7.58,14 12,14Z",
  vehicle: "M5,11L6.5,6.5H17.5L19,11M17.5,16A1.5,1.5 0 0,1 16,14.5A1.5,1.5 0 0,1 17.5,13A1.5,1.5 0 0,1 19,14.5A1.5,1.5 0 0,1 17.5,16M6.5,16A1.5,1.5 0 0,1 5,14.5A1.5,1.5 0 0,1 6.5,13A1.5,1.5 0 0,1 8,14.5A1.5,1.5 0 0,1 6.5,16M18.92,6C18.72,5.42 18.16,5 17.5,5H6.5C5.84,5 5.28,5.42 5.08,6L3,12V20A1,1 0 0,0 4,21H5A1,1 0 0,0 6,20V19H18V20A1,1 0 0,0 19,21H20A1,1 0 0,0 21,20V12L18.92,6Z",
  motion: "M10,0.2C9,0.2 8.2,1 8.2,2C8.2,3 9,3.8 10,3.8C11,3.8 11.8,3 11.8,2C11.8,1 11,0.2 10,0.2M15.67,1A7.33,7.33 0 0,0 23,8.33V7A6,6 0 0,1 17,1H15.67M18.33,1C18.33,3.58 20.42,5.67 23,5.67V4.33C21.16,4.33 19.67,2.84 19.67,1H18.33M21,1A2,2 0 0,0 23,3V1H21M7.92,4.03C7.75,4.03 7.58,4.06 7.42,4.11L2,5.8V11H3.8V7.33L5.91,6.67L2,22H3.8L6.67,13.89L9,17V22H10.8V15.59L8.31,11.05L9.04,8.18L10.12,10H15V8.2H11.38L9.38,4.87C9.08,4.37 8.54,4.03 7.92,4.03Z",
  area: "M2,2H8V4H16V2H22V8H20V16H22V22H16V20H8V22H2V16H4V8H2V2M16,8V6H8V8H6V16H8V18H16V16H18V8H16M4,4V6H6V4H4M18,4V6H20V4H18M4,18V20H6V18H4M18,18V20H20V18H18Z",
  line: "M4,2H2V22H4V13H18.17L12.67,18.5L14.08,19.92L22,12L14.08,4.08L12.67,5.5L18.17,11H4V2Z",
  alert: "M10 3H14V14H10V3M10 21V17H14V21H10Z",
};
const EVENT_SYMBOLS = {
  target_human: "person",
  target_vehicle: "vehicle",
  motion: "motion",
  pir: "motion",
  intrusion: "area",
  region_entrance: "area",
  region_exiting: "area",
  line_crossing: "line",
};
// Drawn last (on top) and labelled first: what was seen beats that something moved.
const EVENT_RANK = { target_human: 3, target_vehicle: 3, motion: 0, pir: 0 };
const eventSymbol = (kind) => SYMBOL_PATHS[EVENT_SYMBOLS[kind] || "alert"];
const eventRank = (kind) => EVENT_RANK[kind] ?? 1;
// The start of the most telling event in a clip, the first one of its rank: the picture of the
// vehicle, not the one of the motion that began two seconds before it (#133). Null without events.
function tellingMoment(clip, events) {
  let best = null;
  for (const ev of events) {
    if (ev.start >= clip.end || ev.end < clip.start) continue;
    const rank = eventRank(ev.kind) - (best ? eventRank(best.kind) : -1);
    if (rank > 0 || (rank === 0 && ev.start < best.start)) best = ev;
  }
  return best && Math.max(clip.start, best.start);
}
// Width by height of a camera's main stream, 0 while it is not known.
function cameraShape(camera) {
  const main = /^(\d+)x(\d+)$/.exec(camera?.resolution || "");
  return main ? main[1] / main[2] : 0;
}
// Recordings closer than this are drawn as one; the files of a recording follow each other.
const JOIN_GAP = 10e3;
// Event kinds the viewer switched off in the legend, kept in this browser.
const HIDDEN_EVENTS_KEY = "hikvision-bridge.hidden-events";
const VOLUME_KEY = "hikvision-bridge.volume";
// The device whose cameras the panel's list shows (its entry id), kept in this browser (#124).
const DEVICE_KEY = "hikvision-bridge.device";
// Detections going on now, shown on the preview of a camera in the panel's list (#140): this many
// at most, the most telling ones.
const ACTIVE_EVENTS_MAX = 4;
// The camera wall. Cameras at once while live, kept in this browser; recordings play from the main
// stream, so only WALL_PLAYBACK_MAX of them at once (the server's MAX_SESSIONS leaves room for it).
const WALL_SIZE_KEY = `${DOMAIN}.wall-size`;
const WALL_SIZES = [4, 9];
const WALL_PLAYBACK_MAX = 4;
const WALL_SPEEDS = [0.5, 1, 2, 4];
// The cameras wait this long for one that loads, then go on without it.
const WALL_HOLD = 8e3;
// After this much recorded time the playback sessions start anew (see Tile.follow).
const WALL_RENEW = 10 * 60e3;
// A recording that fails is tried again this often, for these errors; a live picture after this long.
const WALL_TRIES = 3;
const WALL_RETRY = new Set(["playback_failed", "playback_busy", "playback_unreadable", "decode_failed", "no_recording"]);
const WALL_LIVE_RETRY = 30e3;
const LANE_TOP = 8;
const LANE_HEIGHT = 18;
// A click on an event badge starts the event's recording file from its beginning when the event comes at
// most this long after it (the pre-record time of event recordings); else at the event.
const EVENT_LEAD_MAX = 60e3;

function joinRecordings(recordings) {
  const joined = [];
  for (const rec of [...recordings].sort((a, b) => a.start - b.start)) {
    const last = joined[joined.length - 1];
    if (last && rec.start - last.end <= JOIN_GAP) {
      if (rec.kind === last.kind) {
        last.end = Math.max(last.end, rec.end);
        continue;
      }
      last.end = Math.max(last.end, rec.start);
    }
    joined.push({ start: rec.start, end: rec.end, kind: rec.kind });
  }
  return joined;
}

// Clips of the day for the clip list: the files of one recording of one kind make one clip,
// shown by the picture of its first file.
function clipsOf(recordings) {
  const clips = [];
  for (const rec of [...recordings].sort((a, b) => a.start - b.start)) {
    const last = clips[clips.length - 1];
    if (last && rec.kind === last.kind && rec.start - last.end <= JOIN_GAP) {
      last.end = Math.max(last.end, rec.end);
      continue;
    }
    clips.push({ start: rec.start, end: rec.end, kind: rec.kind, token: rec.token });
  }
  return clips;
}

// A card of detections in a continuous recording starts this long before the first one and
// ends this long after the last one (#133).
const DETECTION_BEFORE = 5e3;
const DETECTION_AFTER = 10e3;

// Clips of the clip list: the clips of clipsOf, but a continuous recording with detections in
// it gives one clip per detection instead of one for hours (#133). Detections whose clips would
// overlap share one. Such a clip has the start of its first detection in "at"; continuous
// stretches without detections stay one clip.
function clipListOf(recordings, events) {
  const clips = [];
  const sorted = [...events].sort((a, b) => a.start - b.start);
  for (const clip of clipsOf(recordings)) {
    const inside = clip.kind === "continuous" ? sorted.filter((ev) => ev.start < clip.end && ev.end >= clip.start) : [];
    if (!inside.length) {
      clips.push(clip);
      continue;
    }
    let last = null;
    for (const ev of inside) {
      const start = Math.max(clip.start, ev.start - DETECTION_BEFORE);
      const end = Math.min(clip.end, Math.max(ev.start, ev.end) + DETECTION_AFTER);
      if (last && start <= last.end) {
        last.end = Math.max(last.end, end);
        continue;
      }
      last = { start, end, kind: clip.kind, token: clip.token, at: Math.max(clip.start, ev.start) };
      clips.push(last);
    }
  }
  return clips;
}

// Cameras whose clips share the clip list with those of the camera playing (#138), kept in this
// browser. Each one costs the device a search of its recordings, so there is a limit.
const CLIP_CAMERAS_KEY = `${DOMAIN}.clip-cameras`;
const CLIP_CAMERAS_MAX = 8;
const cameraKey = (camera) => `${camera.entry_id}/${camera.channel_id}`;
const NO_DATA = { recordings: [], events: [] };
// A clip starts at the key frame before its moment: that far before its start it is playing already.
const CLIP_EARLY = 5e3;

// The view of the timeline area the user chose last: the timeline or the clip list.
const VIEW_KEY = `${DOMAIN}.view`;
function savedView() {
  try {
    return localStorage.getItem(VIEW_KEY) === "clips" ? "clips" : "timeline";
  } catch (_err) {
    return "timeline"; // storage blocked (private window): the default view
  }
}
// Widths of the pictures in the clip list; the zoom buttons step through them there (#135).
const CLIP_SIZES = [110, 150, 210, 290, 400];
const CLIP_SIZE_DEFAULT = 1;
const CLIP_SIZE_KEY = `${DOMAIN}.clip-size`;
// Height of the clip list in the panel, set by dragging its upper edge (#135).
const CLIPS_HEIGHT_KEY = `${DOMAIN}.clips-height`;
const CLIPS_HEIGHT_MIN = 120;
function savedNumber(key, valid, fallback) {
  try {
    const stored = localStorage.getItem(key);
    const value = Number(stored);
    return stored != null && valid(value) ? value : fallback;
  } catch (_err) {
    return fallback;
  }
}
function rememberNumber(key, value) {
  try {
    localStorage.setItem(key, String(value));
  } catch (_err) {
    // not remembered
  }
}
// A recorder without pictures of its detections is not asked for more after this many misses.
const PICTURE_MISSES = 3;
// Signed picture addresses are valid for an hour; the same one is used again for a while (ms), so
// that the browser finds a picture it has loaded already (#138).
const SIGNED_FOR = 45 * 60e3;

// Volume of the player (0 to 1) as last set in this browser; full volume the first time.
function savedVolume() {
  try {
    const stored = localStorage.getItem(VOLUME_KEY);
    const value = Number(stored);
    return stored != null && value > 0 && value <= 1 ? value : 1;
  } catch (_err) {
    return 1;
  }
}
function rememberVolume(value) {
  try {
    localStorage.setItem(VOLUME_KEY, String(value));
  } catch (_err) {
    // not remembered
  }
}
function rememberView(view) {
  try {
    localStorage.setItem(VIEW_KEY, view);
  } catch (_err) {
    // not remembered
  }
}

function savedHiddenEvents() {
  try {
    return new Set(JSON.parse(localStorage.getItem(HIDDEN_EVENTS_KEY) || "[]"));
  } catch (_err) {
    return new Set(); // storage unavailable: all kinds shown
  }
}

function rememberHiddenEvents(hidden) {
  try {
    localStorage.setItem(HIDDEN_EVENTS_KEY, JSON.stringify([...hidden]));
  } catch (_err) {
    /* storage unavailable: applies until the page is reloaded */
  }
}

// Whether hls.js has appended a sound track: Home Assistant's live HLS drops camera audio
// it cannot pass on (G.711, G.726), so many live streams have none.
function hasAudioTrack(data) {
  if (data.audio) return true;
  return Boolean(data.audiovideo && /mp4a|ac-3|ec-3|opus|mp3|flac/.test(data.audiovideo.codec || ""));
}

// Sound Home Assistant's live stream drops; other names (old recorders say "UNKOWN" for AAC) try WebRTC first.
function needsSoundConversion(camera, level) {
  const codec = camera.audio_codec && camera.audio_codec[level === "low" ? 2 : 1];
  return Boolean(codec) && /g\.?7\d\d|pcm|mp2/i.test(codec);
}

// G.711 (PCMU, PCMA) is a WebRTC codec, so Home Assistant's WebRTC passes it on unchanged:
// those cameras try WebRTC first and get the converted picture only when it fails (#132).
function webrtcKeepsSound(camera, level) {
  const codec = camera.audio_codec && camera.audio_codec[level === "low" ? 2 : 1];
  return Boolean(codec) && /g\.?711/i.test(codec);
}

let hlsLoader;
function loadHls() {
  if (window.Hls) return Promise.resolve(window.Hls);
  if (!hlsLoader) {
    hlsLoader = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `${BASE}hls.light.min.js`;
      script.onload = () => resolve(window.Hls);
      script.onerror = reject;
      document.head.appendChild(script);
    });
  }
  return hlsLoader;
}

const translations = new Map();
async function loadTexts(hass) {
  const language = hass.language || "en";
  if (!translations.has(language)) {
    translations.set(
      language,
      Promise.all(
        ["selector", "entity"].map((category) =>
          hass
            .callWS({ type: "frontend/get_translations", language, category, integration: [DOMAIN] })
            .then((r) => r.resources)
            .catch(() => ({})),
        ),
      ).then(([selector, entity]) => ({ ...selector, ...entity })),
    );
  }
  return translations.get(language);
}

function makeTranslator(resources) {
  const prefix = `component.${DOMAIN}.`;
  return {
    ui: (key) => resources[`${prefix}selector.ui.options.${key}`] || TEXT[key] || key,
    // A recording kind where it stands next to the event markers: "Event recording", so it is
    // not taken for the "Event" marker of the same name (#113).
    recording: (key) =>
      resources[`${prefix}selector.recording_legend.options.${key}`] ||
      resources[`${prefix}selector.recording_kind.options.${key}`] ||
      key,
    // Markers the recorder gives (motion, alarm, event) have no sensor: they take the name of
    // the recording kind.
    event: (key) =>
      resources[`${prefix}entity.binary_sensor.${key}.name`] ||
      resources[`${prefix}selector.recording_kind.options.${key}`] ||
      key.replace(/_/g, " "),
    source: (key) => resources[`${prefix}selector.recording_source.options.${key}`] || TEXT[key] || key,
    // A PTZ move by the name of its button entity.
    ptz: (direction) => resources[`${prefix}entity.button.ptz_${direction}.name`] || PTZ_TEXT[direction] || direction,
  };
}

const pad = (n) => String(n).padStart(2, "0");
const clock = (date, seconds = true) =>
  `${pad(date.getHours())}:${pad(date.getMinutes())}${seconds ? `:${pad(date.getSeconds())}` : ""}`;
// Length or position in a recording file: 0:07, 12:34 or 1:02:03.
const duration = (ms) => {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  return h ? `${h}:${pad(m)}:${pad(total % 60)}` : `${m}:${pad(total % 60)}`;
};
const startOfDay = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());
const isoDay = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

function icon(path) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
}
const ICONS = {
  play: icon("M8,5.14V19.14L19,12.14L8,5.14Z"),
  pause: icon("M14,19H18V5H14M6,19H10V5H6V19Z"),
  back: icon("M12.5,3C17.15,3 21.08,6.03 22.47,10.22L20.1,11C19.05,7.81 16.04,5.5 12.5,5.5C10.54,5.5 8.77,6.22 7.38,7.38L10,10H3V3L5.6,5.6C7.45,4 9.85,3 12.5,3M10,12V22H8V14H6V12H10M18,14V20C18,21.11 17.11,22 16,22H14A2,2 0 0,1 12,20V14A2,2 0 0,1 14,12H16C17.11,12 18,12.9 18,14M14,14V20H16V14H14Z"),
  forward: icon("M10,12V22H8V14H6V12H10M18,14V20C18,21.11 17.11,22 16,22H14A2,2 0 0,1 12,20V14A2,2 0 0,1 14,12H16C17.11,12 18,12.9 18,14M14,14V20H16V14H14M11.5,3C14.15,3 16.55,4 18.4,5.6L21,3V10H14L16.62,7.38C15.23,6.22 13.46,5.5 11.5,5.5C7.96,5.5 4.95,7.81 3.9,11L1.53,10.22C2.92,6.03 6.85,3 11.5,3Z"),
  prev: icon("M6,18V6H8V18H6M9.5,12L18,6V18L9.5,12Z"),
  next: icon("M16,18H18V6H16M6,18L14.5,12L6,6V18Z"),
  download: icon("M5,20H19V18H5M19,9H15V3H9V9H5L12,16L19,9Z"),
  soundOn: icon("M14,3.23V5.29C16.89,6.15 19,8.83 19,12C19,15.17 16.89,17.84 14,18.7V20.77C18,19.86 21,16.28 21,12C21,7.72 18,4.14 14,3.23M16.5,12C16.5,10.23 15.5,8.71 14,7.97V16C15.5,15.29 16.5,13.76 16.5,12M3,9V15H7L12,20V4L7,9H3Z"),
  soundOff: icon("M12,4L9.91,6.09L12,8.18M4.27,3L3,4.27L7.73,9H3V15H7L12,20V13.27L16.25,17.53C15.58,18.04 14.83,18.46 14,18.7V20.77C15.38,20.45 16.63,19.82 17.68,18.96L19.73,21L21,19.73L12,10.73M19,12C19,12.94 18.8,13.82 18.46,14.64L19.97,16.15C20.62,14.91 21,13.5 21,12C21,7.72 18,4.14 14,3.23V5.29C16.89,6.15 19,8.83 19,12M16.5,12C16.5,10.23 15.5,8.71 14,7.97V10.18L16.45,12.63C16.5,12.43 16.5,12.21 16.5,12Z"),
  menu: icon("M3,6H21V8H3V6M3,11H21V13H3V11M3,16H21V18H3V16Z"),
  left: icon("M15.41,16.58L10.83,12L15.41,7.41L14,6L8,12L14,18L15.41,16.58Z"),
  right: icon("M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z"),
  up: icon("M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z"),
  down: icon("M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z"),
  zoomIn: icon("M15.5,14L20.5,19L19,20.5L14,15.5V14.71L13.73,14.43C12.59,15.41 11.11,16 9.5,16A6.5,6.5 0 0,1 3,9.5A6.5,6.5 0 0,1 9.5,3A6.5,6.5 0 0,1 16,9.5C16,11.11 15.41,12.59 14.43,13.73L14.71,14H15.5M9.5,14C12,14 14,12 14,9.5C14,7 12,5 9.5,5C7,5 5,7 5,9.5C5,12 7,14 9.5,14M12,10H10V12H9V10H7V9H9V7H10V9H12V10Z"),
  zoomOut: icon("M15.5,14H14.71L14.43,13.73C15.41,12.59 16,11.11 16,9.5A6.5,6.5 0 0,0 9.5,3A6.5,6.5 0 0,0 3,9.5A6.5,6.5 0 0,0 9.5,16C11.11,16 12.59,15.41 13.73,14.43L14,14.71V15.5L19,20.5L20.5,19L15.5,14M9.5,14C7,14 5,12 5,9.5C5,7 7,5 9.5,5C12,5 14,7 14,9.5C14,12 12,14 9.5,14M7,9H12V10H7V9Z"),
  live: icon("M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M12,4A8,8 0 0,1 20,12A8,8 0 0,1 12,20A8,8 0 0,1 4,12A8,8 0 0,1 12,4M12,9A3,3 0 0,0 9,12A3,3 0 0,0 12,15A3,3 0 0,0 15,12A3,3 0 0,0 12,9Z"),
  calendar: icon("M7 11H9V13H7V11M21 5V19C21 20.11 20.11 21 19 21H5C3.89 21 3 20.1 3 19V5C3 3.9 3.9 3 5 3H6V1H8V3H16V1H18V3H19C20.11 3 21 3.9 21 5M5 7H19V5H5V7M19 19V9H5V19H19M15 13V11H17V13H15M11 13V11H13V13H11M7 15H9V17H7V15M15 17V15H17V17H15M11 17V15H13V17H11Z"),
  expand: icon("M10,21V19H6.41L10.91,14.5L9.5,13.09L5,17.59V14H3V21H10M14.5,10.91L19,6.41V10H21V3H14V5H17.59L13.09,9.5L14.5,10.91Z"),
  close: icon("M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z"),
  cams: icon("M6.03 12.03L8.03 15.5L5.5 18.68L2 12.62L6.03 12.03M17 18V15.29C17.88 14.9 18.5 14.03 18.5 13C18.5 12.43 18.3 11.9 17.97 11.5L19.94 10.35C20.95 9.76 21.3 8.47 20.71 7.46L19.33 5.06C18.74 4.05 17.45 3.7 16.44 4.28L8.31 9C7.36 9.53 7.03 10.75 7.58 11.71L9.08 14.31C9.63 15.26 10.86 15.59 11.81 15.04L13.69 13.96C13.94 14.55 14.41 15.03 15 15.29V18C15 19.1 15.9 20 17 20H22V18H17Z"),
  grid: icon("M3,11H11V3H3M3,21H11V13H3M13,21H21V13H13M13,3V11H21V3"),
  camsLeft: icon("M20 4H4A2 2 0 0 0 2 6V18A2 2 0 0 0 4 20H20A2 2 0 0 0 22 18V6A2 2 0 0 0 20 4M20 18H9V6H20Z"),
  camsTop: icon("M4 20H20C21.11 20 22 19.11 22 18V6C22 4.89 21.11 4 20 4H4C2.9 4 2 4.89 2 6V18C2 19.11 2.9 20 4 20M4 11H20V18H4V11Z"),
  // Both directions; the style shows the one that fits.
  fullscreen:
    icon("M5,5H10V7H7V10H5V5M14,5H19V10H17V7H14V5M17,14H19V19H14V17H17V14M10,17V19H5V14H7V17H10Z") +
    icon("M14,14H19V16H16V19H14V14M5,14H10V19H8V16H5V14M8,5H10V10H5V8H8V5M19,8V10H14V5H16V8H19Z"),
};
// Legend of the timeline: recording kinds, and detections as buttons that switch them off.
function legendHtml(kinds, events, hidden, t) {
  return [
    ...[...kinds].map((k) => `<span style="--c:${KIND_COLORS[k] || KIND_COLORS.other}">${t.recording(k)}</span>`),
    ...[...events].map((k) => {
      const off = hidden.has(k);
      return `<button type="button" class="event${off ? " off" : ""}" data-kind="${k}" aria-pressed="${!off}" style="--c:${EVENT_COLORS[k] || "var(--hb-accent)"}">${symbolIcon(k)}${t.event(k)}</button>`;
    }),
  ].join("");
}

// Symbols of the detections of a camera going on now (#140). Runs on every state change of Home
// Assistant: the box is only touched when its detections changed.
function showActive(box, hass, camera, t, force = false) {
  const on = Object.entries(camera.events || {}).filter(([entity]) => hass.states[entity]?.state === "on");
  const kinds = [...new Set(on.map(([, kind]) => kind))].sort((a, b) => eventRank(b) - eventRank(a) || a.localeCompare(b));
  const signature = kinds.join(",");
  if (!force && box.dataset.kinds === signature) return;
  box.dataset.kinds = signature;
  box.innerHTML = kinds
    .slice(0, ACTIVE_EVENTS_MAX)
    .map((kind) => `<span style="--c:${EVENT_COLORS[kind] || "var(--hb-accent)"}">${symbolIcon(kind)}</span>`)
    .join("");
  box.title = kinds.map((kind) => t.event(kind)).join(", ");
}

function showDate(button, day, language) {
  const month = day.toLocaleDateString(language, { month: "short" }).replace(/\.$/, "");
  button.querySelector(".long").textContent = `${day.getFullYear()}-${month}-${pad(day.getDate())}`;
  button.querySelector(".short").textContent = day.toLocaleDateString(language, { day: "numeric", month: "short" });
}

// Recordings and events of one day of a camera, from the device.
async function readDay(hass, camera, source, day) {
  const result = await hass.callWS({
    type: `${DOMAIN}/timeline`,
    entry_id: camera.entry_id,
    channel_id: camera.channel_id,
    source: source || "auto",
    start: day.toISOString(),
    end: new Date(day.getTime() + DAY).toISOString(),
  });
  // iso keeps the server's own start: the read state of an event is keyed by it.
  const parse = (list) => list.map((i) => ({ ...i, iso: i.start, start: new Date(i.start).getTime(), end: new Date(i.end).getTime() }));
  return { error: result.error, recordings: parse(result.recordings), events: parse(result.events) };
}

/*
 * Sub streams are often 640x480 on wide cameras, the picture squeezed into 4:3. Such a
 * stream is shown in the main stream's shape, as the Hikvision apps do.
 */
function fitShape(video, camera) {
  const shape = cameraShape(camera);
  const own = video.videoHeight ? video.videoWidth / video.videoHeight : 0;
  if (!shape || !own || Math.abs(shape / own - 1) < 0.05) {
    video.style.removeProperty("width");
    video.style.removeProperty("height");
    video.style.removeProperty("object-fit");
    return;
  }
  const stage = video.parentElement;
  const width = Math.min(stage.clientWidth, stage.clientHeight * shape);
  video.style.width = `${width}px`;
  video.style.height = `${width / shape}px`;
  video.style.objectFit = "fill";
}

// PTZ buttons on the live picture (#101): one group per kind of move, in this order. Only the
// moves whose button entity is on are shown.
const PTZ_GROUPS = [
  ["pan_left", "tilt_up", "tilt_down", "pan_right"],
  ["zoom_out", "zoom_in"],
  ["focus_minus", "focus_plus", "autofocus"],
];
const PTZ_TEXT = {
  pan_left: "PTZ pan left",
  pan_right: "PTZ pan right",
  tilt_up: "PTZ tilt up",
  tilt_down: "PTZ tilt down",
  zoom_in: "PTZ zoom in",
  zoom_out: "PTZ zoom out",
  focus_plus: "PTZ focus +",
  focus_minus: "PTZ focus -",
  autofocus: "PTZ autofocus",
};
// The frame of the focus buttons, with a plus or a minus inside.
const FRAME = "M3 3h6v2H5v4H3V3m12 0h6v6h-2V5h-4V3M3 15h2v4h4v2H3v-6m16 0h2v6h-6v-2h4v-4z";
const PTZ_ICONS = {
  pan_left: ICONS.left,
  pan_right: ICONS.right,
  tilt_up: ICONS.up,
  tilt_down: ICONS.down,
  zoom_in: ICONS.zoomIn,
  zoom_out: ICONS.zoomOut,
  focus_plus: icon(`${FRAME}M11 8h2v3h3v2h-3v3h-2v-3H8v-2h3V8z`),
  focus_minus: icon(`${FRAME}M8 11h8v2H8v-2z`),
  autofocus: icon("M19 19H15V21H19C20.1 21 21 20.1 21 19V15H19M19 3H15V5H19V9H21V5C21 3.9 20.1 3 19 3M5 5H9V3H5C3.9 3 3 3.9 3 5V9H5M5 15H3V19C3 20.1 3.9 21 5 21H9V19H5V15M8 7C6.9 7 6 7.9 6 9V17H8V13H10V17H12V9C12 7.9 11.1 7 10 7H8M8 9H10V11H8V9M13 7V17H15V13H17V11H15V9H18V7H13Z"),
};
const symbolIcon = (kind) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${eventSymbol(kind)}"/></svg>`;

// A gap between two buffered ranges longer than this (seconds) is a break in the time stamps
// of the video, not a missing piece of it (see Player._jumps).
const TIMESTAMP_JUMP = 60;

// A clip that stalls at its very end (see Player.endStall): with at most STALL_NEAR_END ms of the
// recording left, the player waits STALL_WAIT ms before it goes on to the next clip. The wait is
// long on purpose: the loading animation shows that the clip did not play to its end.
const STALL_NEAR_END = 3000;
const STALL_WAIT = 4000;

// A recording the video cannot decode (Chrome's hardware decoder stops on some damaged stretches
// that other players play through with a glitch). The video either reports an error or just
// stops with picture buffered ahead of it. The clip then starts again this many ms past that
// point; if it stops again within 30 s, the next, longer skip is used; after the last one the
// rest of the recording is given up (see Panel.onDecodeError).
const DECODE_SKIPS = [4000, 8000];
// A video that does not move for DECODE_STUCK_WAIT ms while at least DECODE_STUCK_AHEAD seconds
// are buffered ahead of it is stuck on something it cannot decode, not waiting for data.
const DECODE_STUCK_WAIT = 4000;
const DECODE_STUCK_AHEAD = 3;

const VIEW_ICONS = {
  timeline: icon("M4 2V8H2V2H4M2 22V16H4V22H2M5 12C5 13.11 4.11 14 3 14C1.9 14 1 13.11 1 12C1 10.9 1.9 10 3 10C4.11 10 5 10.9 5 12M16 4C20.42 4 24 7.58 24 12C24 16.42 20.42 20 16 20C12.4 20 9.36 17.62 8.35 14.35L6 12L8.35 9.65C9.36 6.38 12.4 4 16 4M16 6C12.69 6 10 8.69 10 12C10 15.31 12.69 18 16 18C19.31 18 22 15.31 22 12C22 8.69 19.31 6 16 6M15 13V8H16.5V12.2L19.5 14L18.68 15.26L15 13Z"),
  clips: icon("M21,17H7V3H21M21,1H7A2,2 0 0,0 5,3V17A2,2 0 0,0 7,19H21A2,2 0 0,0 23,17V3A2,2 0 0,0 21,1M3,5H1V21A2,2 0 0,0 3,23H19V21H3M15.96,10.29L13.21,13.83L11.25,11.47L8.5,15H19.5L15.96,10.29Z"),
};

// A slider shows its value as the filled part of its track, which the style can't read by itself.
function fillRange(range) {
  const part = (Number(range.value) - Number(range.min)) / (Number(range.max) - Number(range.min) || 1);
  range.style.setProperty("--fill", `${(part * 100).toFixed(2)}%`);
}

const STYLE = `
  :host {
    --hb-bg: var(--primary-background-color, #111);
    --hb-surface: var(--card-background-color, var(--ha-card-background, #1c1c1c));
    --hb-text: var(--primary-text-color, #e1e1e1);
    --hb-muted: var(--secondary-text-color, #9b9b9b);
    --hb-line: var(--divider-color, rgba(127,127,127,.25));
    --hb-accent: var(--primary-color, #03a9f4);
    --hb-error: var(--error-color, #db4437);
    --hb-live: #c9102c; /* white text on it stays readable */
    --hb-tint: color-mix(in srgb, var(--hb-text) 8%, transparent); /* under the pointer */
    --hb-mine: color-mix(in srgb, var(--hb-accent) 18%, var(--hb-surface)); /* chosen */
    color: var(--hb-text);
    font-family: var(--paper-font-body1_-_font-family, var(--ha-font-family-body, Roboto, sans-serif));
  }
  button { font: inherit; color: inherit; }
  * { scrollbar-width: thin; scrollbar-color: color-mix(in srgb, var(--hb-text) 30%, transparent) transparent; }
  :focus-visible { outline: 3px solid var(--hb-accent); outline-offset: 2px; }
  .icon-button {
    background: none; border: 0; border-radius: 8px; width: 44px; height: 44px; padding: 0;
    cursor: pointer; display: inline-flex; align-items: center; justify-content: center; flex: none; transition: background .15s;
  }
  .icon-button:hover { background: var(--hb-tint); }
  .icon-button:disabled { opacity: .35; cursor: default; background: none; }
  .icon-button svg { width: 24px; height: 24px; fill: currentColor; }
  button:active:not(:disabled) { transform: translateY(1px); }
  .icon-button[data-action="fullscreen"] svg + svg, :fullscreen .icon-button[data-action="fullscreen"] svg { display: none; }
  :fullscreen .icon-button[data-action="fullscreen"] svg + svg { display: block; }

  /* Selects: a field with an arrow, and where the browser can (base-select) a list in the look of the
     other popups. Elsewhere the list is the browser's own. */
  select {
    appearance: none; -webkit-appearance: none; font: inherit; color: var(--hb-text); cursor: pointer; box-sizing: border-box;
    border: 1px solid var(--hb-line); border-radius: 8px; padding: 0 30px 0 12px; height: 40px; transition: background-color .15s;
    background: linear-gradient(45deg, transparent 50%, currentColor 50%) calc(100% - 15px) 55% / 5px 5px no-repeat,
      linear-gradient(135deg, currentColor 50%, transparent 50%) calc(100% - 10px) 55% / 5px 5px no-repeat var(--hb-surface);
  }
  select[hidden] { display: none !important; }
  select:hover { background-color: color-mix(in srgb, var(--hb-text) 8%, var(--hb-surface)); }
  option { background: var(--hb-surface); color: var(--hb-text); }
  @supports (appearance: base-select) {
    select, select::picker(select) { appearance: base-select; }
    select { display: inline-flex; align-items: center; justify-content: space-between; gap: 4px; padding: 0 8px 0 12px; background-image: none; white-space: nowrap; }
    select::picker-icon {
      content: ""; flex: none; width: 18px; height: 18px; background: currentColor; transition: rotate .2s cubic-bezier(.16,1,.3,1);
      mask: url('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z"/></svg>') center / contain no-repeat;
    }
    select:open::picker-icon { rotate: 180deg; }
    select::picker(select) { margin: 6px 0; min-width: anchor-size(width); }
    option { display: flex; align-items: center; gap: 10px; min-height: 36px; padding: 0 12px 0 8px; border-radius: 8px; background: none; cursor: pointer; }
    option:hover, option:focus-visible { background: var(--hb-tint); }
    option:focus-visible { outline-offset: -3px; }
    option:checked { background: var(--hb-mine); font-weight: 600; }
    option:disabled { opacity: .45; cursor: default; }
    option::checkmark {
      content: ""; flex: none; width: 18px; height: 18px; background: currentColor;
      mask: url('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M21,7L9,19L3.5,13.5L4.91,12.09L9,16.17L19.59,5.59L21,7Z"/></svg>') center / contain no-repeat;
    }
  }
  @media (pointer: coarse) { option { min-height: 44px; } select { height: 44px; } }

  /* Popups: calendar, camera menu and the lists of the selects. */
  .calendar, .cam-menu, select::picker(select) {
    box-sizing: border-box; padding: 8px; border: 1px solid var(--hb-line); border-radius: 12px;
    background: var(--hb-surface); color: var(--hb-text); box-shadow: 0 18px 44px -14px rgba(6,11,26,.5), 0 2px 8px rgba(6,11,26,.12);
  }
  .calendar:popover-open, .cam-menu:popover-open { animation: drop .2s cubic-bezier(.16,1,.3,1); }
  @keyframes drop { from { opacity: 0; transform: translateY(-6px) scale(.97); } }

  /* Sliders: a thin track, filled up to the value (--fill, see fillRange). */
  input[type="range"] {
    --track: color-mix(in srgb, var(--hb-text) 24%, transparent);
    appearance: none; -webkit-appearance: none; height: 24px; margin: 0; background: none; cursor: pointer; border-radius: 8px;
  }
  input[type="range"]::-webkit-slider-runnable-track { height: 4px; border-radius: 2px; background: linear-gradient(to right, var(--hb-accent) var(--fill, 0%), var(--track) 0); }
  input[type="range"]::-webkit-slider-thumb { -webkit-appearance: none; width: 16px; height: 16px; margin-top: -6px; border: 0; border-radius: 50%; background: var(--hb-accent); }
  input[type="range"]::-moz-range-track { height: 4px; border-radius: 2px; background: var(--track); }
  input[type="range"]::-moz-range-progress { height: 4px; border-radius: 2px; background: var(--hb-accent); }
  input[type="range"]::-moz-range-thumb { width: 16px; height: 16px; border: 0; border-radius: 50%; background: var(--hb-accent); }
  input[type="range"]:disabled { opacity: .35; cursor: default; }
  @media (pointer: coarse) { input[type="range"] { height: 36px; } .segmented { padding: 0; } }

  .segmented { display: inline-flex; gap: 2px; padding: 2px; border: 1px solid var(--hb-line); border-radius: 8px; box-sizing: border-box; }
  .segmented button { background: none; border: 0; border-radius: 6px; cursor: pointer; transition: background .15s; }
  .segmented button:hover { background: var(--hb-tint); }
  .segmented button.active { background: var(--hb-mine); font-weight: 600; }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition: none !important; }
    .calendar:popover-open, .cam-menu:popover-open { animation: none; }
  }
  .stage { position: relative; background: #000; display: flex; align-items: center; justify-content: center; min-height: 0; overflow: hidden; }
  .stage video { width: 100%; height: 100%; object-fit: contain; display: block; background: #000; }
  .stage .freeze { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; background: #000; pointer-events: none; }
  .stage.armed { touch-action: none; }
  .stage.zoomable video { transform-origin: 0 0; }
  .stage.armed.zoomed { cursor: grab; }
  .overlay { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; pointer-events: none; }
  .message { background: rgba(0,0,0,.7); color: #fff; padding: 10px 16px; border-radius: 8px; max-width: 80%; text-align: center; }
  .message.error { box-shadow: inset 0 0 0 1px var(--hb-error); }
  .spinner { width: 42px; height: 42px; border-radius: 50%; border: 4px solid rgba(255,255,255,.25); border-top-color: #fff; animation: spin .9s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .badges { position: absolute; top: 10px; left: 10px; display: flex; gap: 6px; pointer-events: none; }
  .badge { background: rgba(0,0,0,.6); color: #fff; font-size: 12px; padding: 3px 8px; border-radius: 6px; }
  .badge.live { background: var(--hb-live); }
  /* PTZ buttons on the live picture, bottom right; also there in full screen (#101). */
  .ptz { position: absolute; right: 10px; bottom: 10px; max-width: calc(100% - 20px); display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; touch-action: manipulation; }
  .ptz[hidden] { display: none; }
  .ptz .group { display: flex; background: rgba(0,0,0,.6); border-radius: 10px; padding: 2px; }
  .ptz button { width: 36px; height: 36px; color: #fff; }
  @media (pointer: coarse) { .ptz button { width: 44px; height: 44px; } }
  .ptz button:hover { background: rgba(255,255,255,.18); }
  .ptz button svg { width: 22px; height: 22px; }
  .ptz button.busy { opacity: .5; }
  .ptz button.failed { color: var(--hb-error); }
  .viewer { container-type: inline-size; --hb-h: 36px; }
  @media (pointer: coarse) { .viewer { --hb-h: 44px; } }
  /* Live badges on the picture: shown for a moment when the stream changes, then faded out. */
  .badges { opacity: 0; transition: opacity .5s; }
  .badges.show { opacity: 1; transition-duration: .15s; }

  /* Controls: five sub-panels in this order (also the order on narrow screens):
     1 playback, 2 live / date / quality, 3 sound / download / full screen / speed,
     4 view switch / timeline zoom / legend / unread, 5 timeline. Every control is --hb-h high.
     The two side columns are equal when there is room, so the playback buttons are centred;
     when one side needs more, it takes what it needs and the other gets the rest. When that
     is still too little, less important controls drop out (volume slider, day arrows,
     10 s buttons) before the narrow three-row layout takes over. */
  .viewer .controls {
    display: grid; grid-template-columns: minmax(max-content, 1fr) auto minmax(max-content, 1fr);
    grid-template-areas: "source playback tools" "bar bar bar";
    align-items: center; gap: 0 12px; padding: 6px 12px 0; border-top: 1px solid var(--hb-line);
  }
  .viewer .controls.clips-view { padding-bottom: 6px; border-bottom: 1px solid var(--hb-line); }
  .viewer .controls .brk, .viewer .controls .grow { display: none; }
  .viewer .controls .panel { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .viewer .controls .playback { grid-area: playback; justify-self: center; gap: 2px; }
  .viewer .controls .source-bar { grid-area: source; justify-self: start; }
  .viewer .controls .tools { grid-area: tools; justify-self: end; gap: 4px; }
  .viewer .controls .day-bar { grid-area: bar; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 0; margin-top: 4px; }
  .viewer .controls .icon-button { width: var(--hb-h); height: var(--hb-h); }
  .viewer .controls .icon-button svg { width: 22px; height: 22px; }
  /* Play stands out: it is the button used most. */
  .viewer .controls .playback [data-action="toggle"] { margin: 0 4px; background: var(--hb-tint); }
  .viewer .controls .playback [data-action="toggle"]:hover:enabled { background: color-mix(in srgb, var(--hb-text) 16%, transparent); }
  .viewer .controls .playback [data-action="toggle"] svg { width: 26px; height: 26px; }
  .viewer .controls .live-button, .viewer .controls .date-button, .viewer .controls .today, .viewer .controls .pick-cams,
  .viewer .controls .mark-read, .viewer .controls .unread:enabled, .viewer .controls select {
    height: var(--hb-h); min-height: 0; box-sizing: border-box; border: 1px solid var(--hb-line); border-radius: 8px; font-size: 14px; cursor: pointer;
  }
  .viewer .controls .live-button, .viewer .controls .date-button, .viewer .controls .pick-cams {
    display: inline-flex; align-items: center; gap: 6px; flex: none; padding: 0 12px 0 9px; background: none; white-space: nowrap; transition: background .15s;
  }
  .viewer .controls :is(.live-button, .date-button, .pick-cams, .mark-read, .unread:enabled):hover { background: var(--hb-tint); }
  .viewer .controls :is(.live-button, .date-button, .pick-cams) svg { width: 20px; height: 20px; fill: currentColor; flex: none; }
  .viewer .controls .live-button { font-weight: 600; }
  .viewer .controls .live-button svg { fill: #e5484d; }
  .viewer .controls .live-button.active, .viewer .controls .live-button.active:hover { background: var(--hb-live); color: #fff; border-color: var(--hb-live); }
  .viewer .controls .live-button.active svg { fill: #fff; }

  /* The date and its day arrows never wrap and follow the Live button. */
  .viewer .controls .date-group { display: flex; align-items: center; gap: 2px; flex: none; white-space: nowrap; }
  .viewer .controls .date-picker { flex: none; }
  .date-button { font-variant-numeric: tabular-nums; min-width: 0; }
  .date-button .short { display: none; }
  @container (max-width: 480px) {
    .date-button .long { display: none; }
    .date-button .short { display: inline; }
  }
  .viewer .controls .date-group .icon-button:disabled { opacity: .3; }
  .viewer .controls .today { display: none; } /* "Today" is in the calendar */

  /* Selects are as narrow as the value they show. */
  .viewer .controls select { field-sizing: content; width: auto; min-width: 0; max-width: 100%; flex: none; }
  .viewer .controls .volume { width: 80px; min-width: 0; margin: 0 6px 0 0; }
  /* Touch devices set the volume with their own buttons (iOS ignores it in the page). */
  @media (hover: none) { .controls .volume { display: none; } }

  /* Panel 4: view switch (icons on narrow screens), timeline zoom, legend, unread. */
  .viewer .controls .segmented { flex: none; height: var(--hb-h); }
  .viewer .controls .segmented button { padding: 0 12px 0 9px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; font-size: 14px; }
  .viewer .controls .segmented button:focus-visible { outline-offset: -2px; }
  .viewer .controls .segmented svg { width: 20px; height: 20px; fill: currentColor; }
  .viewer .controls .day-bar .zoom + .zoom { margin-left: -6px; }
  /* Which cameras share the clip list (#138). */
  .viewer .controls .cam-picker { position: relative; flex: none; }
  .viewer .controls .cam-picker[hidden] { display: none; }
  .viewer .controls .pick-cams.shared { background: var(--hb-mine); }
  .viewer .controls .pick-cams .count { font-weight: 600; font-variant-numeric: tabular-nums; }
  .cam-menu { position: fixed; inset: auto; margin: 0; width: min(300px, calc(100vw - 16px)); max-height: min(380px, calc(100vh - 16px)); overflow-y: auto; font: inherit; font-size: 14px; }
  .cam-menu.fallback { display: none; position: absolute; bottom: calc(100% + 6px); left: 0; z-index: 10; }
  .cam-menu.fallback.open { display: block; }
  .cam-menu label { display: flex; align-items: center; gap: 10px; min-height: 40px; box-sizing: border-box; padding: 4px 10px; border-radius: 8px; cursor: pointer; }
  @media (pointer: coarse) { .cam-menu label { min-height: 44px; } }
  .cam-menu label:hover { background: var(--hb-tint); }
  .cam-menu input { width: 18px; height: 18px; margin: 0; accent-color: var(--hb-accent); flex: none; }
  .cam-menu label:has(:disabled) { cursor: default; opacity: .6; }
  .cam-menu .of { color: var(--hb-muted); font-size: 12px; }
  .viewer .controls .day-bar .legend { flex: 1 1 140px; min-width: 0; padding: 0; gap: 2px 6px; background: none; font-size: 13px; align-content: center; align-items: center; min-height: var(--hb-h); }
  .viewer .controls .day-bar .legend:empty { display: none; }
  .viewer .controls .day-bar .legend span, .viewer .controls .day-bar .legend button.event { font-size: 13px; line-height: 1; }
  .viewer .controls .day-bar .legend svg { width: 20px; height: 20px; }
  .viewer .controls .day-bar .legend span { padding: 0 6px; }
  .viewer .controls .day-bar .legend span::before { width: 12px; height: 12px; border-radius: 3px; }
  .viewer .controls .day-bar .unread-box { display: flex; align-items: center; gap: 8px; flex: none; margin-left: auto; white-space: nowrap; min-height: var(--hb-h); }
  .viewer .controls .day-bar .unread-box:not(:has(> :not([hidden]))) { display: none; }
  .viewer .controls .day-bar .unread { font: inherit; font-size: 14px; line-height: 1; margin: 0; padding: 0; color: var(--hb-muted); background: none; border: 0; }
  .viewer .controls .day-bar .unread:enabled { padding: 0 12px; border: 1px solid var(--hb-line); color: var(--hb-text); }
  .viewer .controls .day-bar .unread[aria-pressed="true"] { background: var(--hb-mine); font-weight: 600; }
  .viewer .controls .day-bar .mark-read { padding: 0 12px; }

  /* Getting tight: the volume slider goes first (the sound button stays), then the day
     arrows (the calendar still picks a day). */
  @container (max-width: 880px) {
    .viewer .controls .volume { display: none; }
  }
  @media (pointer: coarse) {
    @container (max-width: 1060px) {
      .viewer .controls .date-group [data-action="day-prev"], .viewer .controls .date-group [data-action="day-next"] { display: none; }
    }
    @container (min-width: 860px) and (max-width: 980px) { .viewer .controls .seek { display: none; } }
  }

  /* Narrow: the panels dissolve into one wrapping line and each control is placed with "order"; the
     two empty .brk elements end rows 1 and 2.
     row 1: live, [prev back play forward next], sound
     row 2: date with its arrows ........ quality, speed
     row 3: view switch, zoom, cameras ........ source, download, full screen
     row 4: legend (scrolls sideways) ........ [new, read all] */
  @container (max-width: 860px) {
    .viewer .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; padding: 6px 8px; }
    .viewer .controls.clips-view { padding-bottom: 6px; }
    .viewer .controls .source-bar, .viewer .controls .tools, .viewer .controls .day-bar { display: contents; }
    .viewer .controls .brk { display: block; flex: 0 0 100%; height: 0; margin-top: -4px; }
    .viewer .controls .grow { display: block; flex: 1 1 0; order: 100; }
    .viewer .controls .live-button { order: 10; }
    .viewer .controls .playback { display: flex; order: 30; flex: none; gap: 0; margin: 0 auto; }
    .viewer .controls .playback [data-action="toggle"] { margin: 0; }
    .viewer .controls [data-action="sound"] { order: 60; }
    .viewer .controls .brk1 { order: 70; }
    .viewer .controls .date-group { order: 72; margin-right: auto; }
    .viewer .controls .date-group [data-action="day-prev"], .viewer .controls .date-group [data-action="day-next"] { display: inline-flex; }
    .viewer .controls .quality { order: 74; }
    .viewer .controls .speed { order: 76; }
    .viewer .controls .brk2 { order: 80; }
    .viewer .controls .day-bar .view-switch { order: 82; }
    .viewer .controls .day-bar .zoom { order: 90; }
    .viewer .controls .cam-picker { order: 95; }
    .viewer .controls .pick-cams { padding: 0 9px; }
    .viewer .controls .pick-cams .lbl { display: none; }
    .viewer .controls .source { order: 110; }
    .viewer .controls [data-action="download"] { order: 120; }
    .viewer .controls [data-action="fullscreen"] { order: 130; }
    /* One row that scrolls: its end fades out, as a sign that it goes on. */
    .viewer .controls .day-bar .legend { order: 150; flex: 1 1 200px; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; padding-right: 24px; mask-image: linear-gradient(to right, #000 calc(100% - 24px), transparent); }
    .viewer .controls .day-bar .legend > * { flex: none; }
    .viewer .controls .day-bar .unread-box { order: 160; }
  }
  @container (max-width: 480px) {
    .viewer .controls .live-button span, .viewer .controls .segmented .lbl { display: none; }
    .viewer .controls .live-button { width: var(--hb-h); padding: 0; justify-content: center; }
    .viewer .controls .segmented button { width: calc(var(--hb-h) - 2px); padding: 0; }
  }
  @container (max-width: 370px) {
    .viewer .controls .seek, .viewer .controls .date-group [data-action="day-prev"], .viewer .controls .date-group [data-action="day-next"] { display: none; }
    .viewer .controls { column-gap: 2px; }
    .viewer .controls .day-bar .zoom { width: 36px; }
  }
  .calendar { position: fixed; inset: auto; margin: 0; width: min(308px, calc(100vw - 16px)); font: inherit; overflow: visible; }
  @media (pointer: coarse) { .calendar { width: min(338px, calc(100vw - 16px)); } }
  .calendar.fallback { display: none; position: absolute; bottom: calc(100% + 6px); left: 0; z-index: 10; }
  .calendar.fallback.open { display: block; }
  .date-picker { position: relative; min-width: 0; }
  .cal-head { display: flex; align-items: center; justify-content: space-between; gap: 4px; margin-bottom: 4px; }
  .viewer .controls .cal-head .icon-button { width: 40px; height: 40px; }
  .cal-title { font-weight: 600; font-size: 16px; display: inline-flex; align-items: center; gap: 8px; }
  .cal-title::after {
    content: ""; width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--hb-line);
    border-top-color: var(--hb-accent); animation: spin .8s linear infinite; visibility: hidden;
  }
  .calendar.loading .cal-title::after { visibility: visible; }
  .cal-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 2px; }
  .cal-wd { text-align: center; font-size: 12px; color: var(--hb-muted); padding: 4px 0 6px; }
  .cal-day {
    position: relative; aspect-ratio: 1; min-width: 0; border: 0; border-radius: 8px; background: none; padding: 0;
    cursor: pointer; font-size: 15px; font-variant-numeric: tabular-nums;
    display: flex; align-items: center; justify-content: center; transition: background .12s;
  }
  .cal-day:hover:not(:disabled) { background: color-mix(in srgb, var(--hb-text) 10%, transparent); }
  .cal-day:disabled { opacity: .28; cursor: default; }
  .cal-day.norec:not(.selected):not(:disabled) { color: var(--hb-muted); }
  .cal-day.rec { font-weight: 600; }
  .cal-day.rec::after {
    content: ""; position: absolute; bottom: 4px; left: 50%; width: 5px; height: 5px; margin-left: -2.5px;
    border-radius: 50%; background: var(--hb-accent);
  }
  .cal-day.cal-today { box-shadow: inset 0 0 0 1.5px var(--hb-accent); }
  .cal-day.selected, .cal-day.selected:hover:not(:disabled) { background: var(--hb-text); color: var(--hb-surface); font-weight: 600; }
  .cal-day.selected.rec::after { background: currentColor; }
  .cal-foot {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 6px; padding-top: 8px;
    border-top: 1px solid var(--hb-line); font-size: 13px; color: var(--hb-muted);
  }
  .cal-foot .key { display: inline-flex; align-items: center; gap: 6px; }
  .cal-foot .key::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--hb-accent); }
  .cal-foot .key[hidden] { visibility: hidden; display: inline-flex; }
  .cal-foot button { background: none; border: 1px solid var(--hb-line); color: var(--hb-text); font-weight: 600; font-size: 14px; cursor: pointer; min-height: 36px; padding: 0 14px; border-radius: 8px; }
  @media (pointer: coarse) { .cal-foot button { min-height: 44px; } }
  .cal-foot button:hover { background: var(--hb-tint); }
  .timeline { position: relative; user-select: none; touch-action: none; }
  .timeline canvas { width: 100%; height: 100%; display: block; cursor: pointer; }
  .tooltip { position: absolute; top: 2px; transform: translateX(-50%); background: var(--hb-text); color: var(--hb-surface); font-size: 12px; padding: 2px 6px; border-radius: 4px; pointer-events: none; white-space: nowrap; font-variant-numeric: tabular-nums; }
  /* Detections going on now (#140), on the preview of a camera and on its tile of the wall. */
  .now { display: flex; gap: 2px; }
  .now span { display: block; border-radius: 50%; box-shadow: 0 0 0 1.5px rgba(0,0,0,.45); }
  .now svg { display: block; width: 18px; height: 18px; padding: 2px; border-radius: 50%; background: var(--c); fill: #fff; box-sizing: border-box; }
  .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--hb-muted); padding: 2px 12px 6px; }
  .legend:empty { display: none; }
  .legend span { display: inline-flex; align-items: center; gap: 4px; }
  .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 2px; background: var(--c); }
  .legend span.event::before { display: none; }
  .legend span.event svg, .legend button.event svg { width: 16px; height: 16px; padding: 2px; border-radius: 50%; background: var(--c); fill: #fff; box-sizing: border-box; }
  .legend button.event { display: inline-flex; align-items: center; gap: 4px; font: inherit; color: inherit; background: none; border: 0; padding: 0 6px; min-height: 28px; border-radius: 8px; cursor: pointer; }
  @media (pointer: coarse) { .legend button.event { min-height: 44px; } }
  .legend button.event:hover { background: var(--hb-tint); }
  .legend button.event.off { opacity: .6; text-decoration: line-through; }
  .legend button.event.off svg { background: var(--hb-muted); }
  .clip { display: flex; align-items: center; gap: 8px; padding: 4px 12px 0; font-size: 12px; color: var(--hb-muted); font-variant-numeric: tabular-nums; }
  .clip[hidden] { display: none; }
  .clip .clip-at, .clip .clip-length { white-space: nowrap; }
  .clip input { flex: 1; min-width: 0; }
  .hint { font-size: 12px; color: var(--hb-muted); padding: 0 12px 4px; }
  .view-switch { flex: none; }
  .view-switch button { font-size: 13px; }
  /* The upper edge of the clip list; only the panel has a height to share out. */
  .splitter { display: none; }
  .clips { height: 200px; overflow-y: auto; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(var(--hb-clip-size, 150px), 100%), 1fr)); gap: 8px; align-content: start; padding: 4px 12px 8px; background: var(--hb-surface); }
  .clips[hidden] { display: none; }
  .clip-card { display: flex; flex-direction: column; gap: 4px; min-width: 0; padding: 0; border: 0; background: none; cursor: pointer; text-align: left; color: inherit; }
  .clip-item { position: relative; display: flex; min-width: 0; }
  .clip-item .clip-card { flex: 1; }
  .clip-item .expand { position: absolute; top: 4px; left: 4px; width: 32px; height: 32px; color: #fff; background: rgba(0,0,0,.6); opacity: 0; transition: opacity .15s; }
  .clip-item .expand:hover { background: rgba(0,0,0,.8); }
  .clip-item .expand svg { width: 20px; height: 20px; }
  .clip-item:hover .expand, .clip-item .expand:focus-visible { opacity: 1; }
  @media (hover: none) { .clip-item .expand { opacity: 1; width: 40px; height: 40px; } }
  .clip-item:has(.failed) .expand { display: none; }
  /* The large picture of a clip (#135): over the whole window, from the clip list. */
  .preview { width: 100vw; height: 100vh; height: 100dvh; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; box-sizing: border-box; background: #000; color: #fff; }
  .preview[open] { display: flex; flex-direction: column; }
  .preview::backdrop { background: #000; }
  .preview .preview-stage { position: relative; flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; touch-action: none; user-select: none; }
  .preview .preview-stage.zoomed { cursor: grab; }
  .preview img { display: block; object-fit: fill; transform-origin: 0 0; opacity: 0; -webkit-user-drag: none; }
  .preview img.loaded { opacity: 1; }
  .preview .none { position: absolute; inset: 0; display: none; align-items: center; justify-content: center; color: #aaa; }
  .preview.failed .none { display: flex; }
  /* The companion app draws under the system's navigation buttons; Home Assistant says how high they are (#138). */
  .preview .preview-bar { --below: var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px)); display: flex; align-items: center; gap: 4px; padding: 6px calc(8px + var(--safe-area-inset-right, env(safe-area-inset-right, 0px))) calc(6px + var(--below)) calc(8px + var(--safe-area-inset-left, env(safe-area-inset-left, 0px))); background: #1c1c1c; }
  .preview .preview-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; font-variant-numeric: tabular-nums; }
  .preview .preview-text span { color: #aaa; }
  .preview .preview-read { background: none; border: 1px solid rgba(255,255,255,.3); border-radius: 8px; padding: 0 14px; min-height: 44px; cursor: pointer; font-size: 14px; white-space: nowrap; }
  .preview .preview-read[hidden] { display: none; }
  .preview .preview-read[aria-pressed="true"] { background: #fff; border-color: #fff; color: #101a30; }
  .preview .icon-button:hover, .preview .preview-read:hover { background: rgba(255,255,255,.18); }
  .preview .icon-button:disabled { background: none; }
  @media (max-width: 600px) {
    /* Read state on the left, previous/play/next in the middle, close on the right. */
    .preview .preview-bar { display: grid; grid-template-columns: 1fr auto auto auto 1fr; }
    .preview .preview-text { grid-area: 1 / 1 / 2 / -1; text-align: center; }
    .preview .preview-bar > * { grid-row: 2; }
    .preview .preview-bar > .preview-text { grid-row: 1; }
    .preview .preview-read { grid-column: 1; justify-self: start; }
    .preview [data-preview="prev"] { grid-column: 2; }
    .preview [data-preview="play"] { grid-column: 3; }
    .preview [data-preview="next"] { grid-column: 4; }
    .preview [data-preview="close"] { grid-column: 5; justify-self: end; }
  }
  .clip-card .thumb { position: relative; aspect-ratio: 16 / 9; overflow: hidden; background: #000; border-radius: 8px; box-sizing: border-box; }
  .clip-card:hover .thumb { outline: 2px solid color-mix(in srgb, var(--hb-accent) 50%, transparent); }
  .clip-card.active .thumb { outline: 2px solid var(--hb-accent); }
  .clip-card img { width: 100%; height: 100%; object-fit: cover; display: block; opacity: 0; transition: opacity .2s; }
  .clip-card img.loaded { opacity: 1; }
  .clip-card img.squeezed { position: absolute; left: 50%; top: 50%; width: var(--w); height: var(--h); transform: translate(-50%, -50%); object-fit: fill; }
  .clip-card .none { position: absolute; inset: 0; display: none; align-items: center; justify-content: center; font-size: 12px; color: var(--hb-muted); }
  .clip-card.failed .none { display: flex; }
  .clip-card .clip-time { font-size: 13px; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .clip-card .clip-kind { font-size: 12px; color: var(--hb-muted); }
  .clip-card .clip-camera { font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .clip-card .clip-camera:empty { display: none; }
  .clip-card .clip-kind.with-events { display: inline-flex; align-items: center; gap: 5px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .clip-card .clip-kind.with-events::before { display: none; }
  .clip-card .clip-events { display: inline-flex; gap: 2px; flex: none; }
  .clip-card .clip-events span { display: inline-flex; }
  .clip-card .clip-events svg { width: 14px; height: 14px; padding: 2px; border-radius: 50%; background: var(--c); fill: #fff; box-sizing: border-box; }
  /* The dot of a clip with unread detections; a press on it (or on the ring of a read one) turns that round (#138). */
  .clip-item .mark { position: absolute; top: 0; right: 0; width: 28px; height: 28px; padding: 0; background: none; opacity: 0; display: none; align-items: center; justify-content: center; }
  .clip-item .mark::before { content: ""; width: 10px; height: 10px; box-sizing: border-box; border-radius: 50%; border: 2px solid #fff; box-shadow: 0 0 2px #000; }
  .clip-item.has-state .mark { display: flex; }
  .clip-item:hover .mark, .clip-item .mark:focus-visible, .clip-item.has-unread .mark { opacity: 1; }
  .clip-item.has-unread .mark::before { background: var(--hb-accent); border: 0; box-shadow: 0 0 0 1.5px #fff; }
  @media (hover: none) { .clip-item .mark { opacity: 1; width: 40px; height: 40px; } }
  .clip-card .clip-kind::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 5px; border-radius: 50%; background: var(--c, var(--hb-line)); }
`;

/* ------------------------------------------------------------------ timeline */

class Timeline {
  constructor(container, onSeek) {
    this.container = container;
    this.onSeek = onSeek;
    this.canvas = document.createElement("canvas");
    this.tip = document.createElement("div");
    this.tip.className = "tooltip";
    this.tip.hidden = true;
    container.append(this.canvas, this.tip);
    this.viewStart = startOfDay(new Date()).getTime();
    this.span = DAY;
    this.recordings = [];
    this.events = [];
    // While the day's recordings are searched, the band says so instead of looking empty.
    this.loading = false;
    this.loadingText = "Loading recordings...";
    this.playhead = null;
    // While zoomed in, the view follows the playhead until the user pans or zooms by hand.
    this.followPlayhead = true;
    // When the user last used the timeline by hand (see FOLLOW_RESUME).
    this.touched = 0;
    // The time of the playhead in a label under it (during playback).
    this.showTime = false;
    // The round badges of narrow events as drawn, for clicks on them.
    this._badges = [];
    this.onEvent = null;
    this.colors = {};
    this.kindName = (k) => k;
    this.eventName = (k) => k;
    this._bind();
    this._resize = new ResizeObserver(() => this.draw());
    this._resize.observe(container);
  }

  destroy() {
    this._resize.disconnect();
  }

  setDay(dayStart) {
    this.dayStart = dayStart.getTime();
    this.span = Math.min(this.span, DAY);
    this.followPlayhead = true;
    this.viewStart = this.dayStart;
    if (this.span < DAY) this.center(this.playhead ?? Date.now());
    this.draw();
  }

  center(time) {
    const lo = this.dayStart;
    const hi = this.dayStart + DAY - this.span;
    this.viewStart = Math.max(lo, Math.min(hi, time - this.span / 2));
  }

  zoom(direction, at) {
    const index = ZOOMS.indexOf(this.span);
    const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, (index < 0 ? 0 : index) + direction))];
    if (next === this.span) return;
    // The wheel and the fingers pass a position. The buttons zoom around the playhead while the
    // view follows it, but around the middle of the view once it was scrolled by hand: a view
    // moved away from the playhead stays where it is until FOLLOW_RESUME has passed without use.
    this.touched = performance.now();
    const anchor = at ?? (this.followPlayhead || this.span >= DAY ? this.playhead : null) ?? this.viewStart + this.span / 2;
    const ratio = (anchor - this.viewStart) / this.span;
    this.span = next;
    this.viewStart = anchor - ratio * next;
    this.center(this.viewStart + next / 2);
    this.draw();
  }

  _badgeAt(x, y) {
    return this._badges.find((b) => (x - b.cx) ** 2 + (y - b.cy) ** 2 <= (b.r + 2) ** 2) || null;
  }

  timeAt(x) {
    const width = this.canvas.clientWidth || 1;
    return this.viewStart + (x / width) * this.span;
  }

  _bind() {
    let drag = null;
    const point = (e) => e.clientX - this.canvas.getBoundingClientRect().left;
    const pointY = (e) => e.clientY - this.canvas.getBoundingClientRect().top;
    // Fingers on the timeline: two of them zoom (pinch), one scrolls or seeks.
    const fingers = new Map();
    let pinch = null;
    const spread = () => {
      const [a, b] = [...fingers.values()];
      return { dist: Math.hypot(a.x - b.x, a.y - b.y) || 1, mid: (a.x + b.x) / 2 };
    };
    this.canvas.addEventListener("pointerdown", (e) => {
      this.touched = performance.now();
      this.canvas.setPointerCapture(e.pointerId);
      fingers.set(e.pointerId, { x: point(e), y: pointY(e) });
      if (fingers.size === 2) {
        // The second finger turns the touch into a pinch: no scrolling and no seek from it.
        drag = null;
        pinch = { dist: spread().dist };
        return;
      }
      if (fingers.size > 2) return;
      drag = { x: point(e), start: this.viewStart, moved: false };
    });
    this.canvas.addEventListener("pointermove", (e) => {
      const x = point(e);
      this.touched = performance.now();
      if (fingers.has(e.pointerId)) fingers.set(e.pointerId, { x, y: pointY(e) });
      if (pinch && fingers.size === 2) {
        // Spreading zooms in, pinching zooms out: one level for each PINCH_STEP of change, around the fingers.
        const now = spread();
        this.followPlayhead = false;
        while (now.dist / pinch.dist >= PINCH_STEP) {
          this.zoom(1, this.timeAt(now.mid));
          pinch.dist *= PINCH_STEP;
        }
        while (now.dist / pinch.dist <= 1 / PINCH_STEP) {
          this.zoom(-1, this.timeAt(now.mid));
          pinch.dist /= PINCH_STEP;
        }
        return;
      }
      if (drag) {
        const dx = x - drag.x;
        if (Math.abs(dx) > 4) drag.moved = true;
        if (drag.moved && this.span < DAY) {
          this.followPlayhead = false;
          this.viewStart = drag.start - (dx / this.canvas.clientWidth) * this.span;
          this.center(this.viewStart + this.span / 2);
          this.draw();
        }
      }
      const time = this.timeAt(x);
      const slack = (6 / (this.canvas.clientWidth || 1)) * this.span;
      // Over a round badge the tip names its event, the same one a click on it plays.
      const seen =
        this._badgeAt(x, pointY(e))?.ev ||
        this._eventsAt(pointY(e))
          .filter((ev) => ev.start - slack <= time && ev.end + slack >= time)
          .sort((a, b) => eventRank(b.kind) - eventRank(a.kind))[0];
      this.tip.hidden = false;
      this.tip.style.left = `${Math.max(60, Math.min(this.canvas.clientWidth - 60, x))}px`;
      this.tip.textContent = this._nameAt(pointY(e)) + clock(new Date(time), this.span <= 2 * HOUR) + (seen ? ` · ${this.eventName(seen.kind)}` : "");
    });
    this.canvas.addEventListener("pointerup", (e) => {
      fingers.delete(e.pointerId);
      if (fingers.size < 2) pinch = null;
      if (drag && !drag.moved) {
        // A click on a round badge plays its event, though the badge sits beside it. Anywhere
        // else, also inside the bars of wide events, the click seeks to the clicked time.
        const badge = this._badgeAt(point(e), pointY(e));
        if (badge && this.onEvent) this.onEvent(badge.ev);
        else this.onSeek(new Date(this.timeAt(point(e))));
      }
      drag = null;
    });
    this.canvas.addEventListener("pointercancel", (e) => {
      fingers.delete(e.pointerId);
      if (fingers.size < 2) pinch = null;
      drag = null;
    });
    this.canvas.addEventListener("pointerleave", () => {
      this.tip.hidden = true;
    });
    this.canvas.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        this.followPlayhead = false;
        this.touched = performance.now();
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && this.span < DAY) {
          this.viewStart += (e.deltaX / this.canvas.clientWidth) * this.span;
          this.center(this.viewStart + this.span / 2);
          this.draw();
        } else {
          // One step per turn of the wheel: a trackpad sends many events and would run through all levels.
          const now = performance.now();
          if (now - (this._wheelZoomAt || 0) < 120) return;
          this._wheelZoomAt = now;
          this.zoom(e.deltaY < 0 ? 1 : -1, this.timeAt(point(e)));
        }
      },
      { passive: false },
    );
  }

  // Events under the pointer, and whose they are: lanes of several cameras tell them apart.
  _eventsAt(_y) {
    return this.events;
  }

  _nameAt(_y) {
    return "";
  }

  // The cleared canvas with its measures and colours; null while it has no size.
  _begin() {
    const canvas = this.canvas;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return null;
    const ratio = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const style = getComputedStyle(this.container);
    const text = style.getPropertyValue("--hb-text").trim() || "#ddd";
    const muted = style.getPropertyValue("--hb-muted").trim() || "#999";
    const line = style.getPropertyValue("--hb-line").trim() || "rgba(127,127,127,.3)";
    const accent = style.getPropertyValue("--hb-accent").trim() || "#03a9f4";
    const x = (t) => ((t - this.viewStart) / this.span) * width;
    return { ctx, width, height, x, text, muted, line, accent };
  }

  // Hour ticks and labels.
  _ticks({ ctx, width, height, x, line, muted }, recY, axisEnd) {
    const steps = [5e3, 10e3, 15e3, 30e3, 60e3, 2 * 60e3, 5 * 60e3, 15 * 60e3, 30 * 60e3, HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR];
    const step = steps.find((s) => (s / this.span) * width >= 70) || 6 * HOUR;
    const tzOffset = new Date(this.viewStart).getTimezoneOffset() * 60e3;
    let tick = Math.ceil((this.viewStart - tzOffset) / step) * step + tzOffset;
    ctx.font = "11px sans-serif";
    for (; tick <= this.viewStart + this.span; tick += step) {
      const px = Math.round(x(tick)) + 0.5;
      ctx.strokeStyle = line;
      ctx.beginPath();
      ctx.moveTo(px, recY - 4);
      ctx.lineTo(px, axisEnd);
      ctx.stroke();
      ctx.fillStyle = muted;
      // Labels at the edges stay inside the canvas.
      ctx.textAlign = px < 16 ? "left" : px > width - 16 ? "right" : "center";
      ctx.fillText(clock(new Date(tick), step < 60e3), px, height - 3);
    }
  }

  draw() {
    const view = this._begin();
    if (!view) return;
    const { ctx, width, height, x, muted, line, accent } = view;
    const labelH = 16; // time labels sit below the band
    const recY = 8;
    const recH = Math.max(18, height - recY - labelH);
    const axisEnd = recY + recH + 3;
    this._ticks(view, recY, axisEnd);

    // Recordings, on whole pixels so that joined parts show no seams.
    ctx.fillStyle = line;
    ctx.fillRect(0, recY, width, recH);
    for (const rec of joinRecordings(this.recordings)) {
      const a = Math.max(0, Math.floor(x(rec.start)));
      const b = Math.min(width, Math.ceil(x(rec.end)));
      if (b < 0 || a > width) continue;
      ctx.fillStyle = KIND_COLORS[rec.kind] || KIND_COLORS.other;
      ctx.fillRect(a, recY, Math.max(2, b - a), recH);
    }

    if (this.loading) {
      ctx.fillStyle = muted;
      ctx.font = "13px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(this.loadingText, width / 2, recY + recH / 2 + 4);
    }

    // Detections colour their part of the recordings, people and vehicles on top.
    const events = this.events
      .filter((ev) => x(ev.end) >= 0 && x(ev.start) <= width)
      .sort((a, b) => eventRank(a.kind) - eventRank(b.kind));
    for (const ev of events) {
      const color = EVENT_COLORS[ev.kind] || accent;
      // An event can reach past its recording (the recorder kept no video of the rest). The part
      // with video is solid; the rest is faded with a thin outline: event only, no video to watch.
      const recs = joinRecordings(this.recordings).filter((r) => r.start < ev.end && r.end > ev.start);
      let cursor = ev.start;
      const solid = (from, to) => {
        const a = Math.floor(x(from));
        const b = Math.ceil(x(to));
        if (b - a < 1) return;
        ctx.fillStyle = color;
        ctx.fillRect(a, recY, Math.max(3, b - a), recH);
      };
      const faded = (from, to) => {
        const a = Math.floor(x(from));
        const b = Math.ceil(x(to));
        if (b - a < 2) return;
        ctx.save();
        ctx.globalAlpha = 0.25;
        ctx.fillStyle = color;
        ctx.fillRect(a, recY, b - a, recH);
        ctx.globalAlpha = 1;
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        ctx.strokeRect(a + 0.5, recY + 0.5, b - a - 1, recH - 1);
        ctx.restore();
      };
      for (const rec of recs) {
        if (rec.start > cursor) faded(cursor, Math.min(rec.start, ev.end));
        const to = Math.min(ev.end, rec.end);
        if (to > cursor) solid(Math.max(cursor, rec.start), to);
        cursor = Math.max(cursor, to);
      }
      if (cursor < ev.end) faded(cursor, ev.end);
    }
    // Their symbol on that colour where there is room, the most specific kinds first; a
    // part too narrow for it carries a round badge of its colour instead.
    const size = Math.max(12, Math.min(18, Math.floor(recH * 0.6)));
    const cy = recY + recH / 2;
    const placed = [];
    this._badges = [];
    for (const ev of [...events].reverse()) {
      const a = x(ev.start);
      const b = x(ev.end);
      const cx = Math.max(size / 2 + 1, Math.min(width - size / 2 - 1, (a + b) / 2));
      if (placed.some((p) => Math.abs(p - cx) < size + 2)) continue;
      placed.push(cx);
      if (b - a < size + 4) {
        const radius = size / 2 + 2;
        ctx.fillStyle = EVENT_COLORS[ev.kind] || accent;
        ctx.beginPath();
        ctx.arc(cx, cy, radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = "rgba(0,0,0,.35)";
        ctx.stroke();
        ctx.lineWidth = 1;
        this._badges.push({ cx, cy, r: radius, ev });
      }
      const glyph = size * 0.8;
      ctx.save();
      ctx.translate(cx - glyph / 2, cy - glyph / 2);
      ctx.scale(glyph / 24, glyph / 24);
      ctx.fillStyle = "#fff";
      ctx.shadowColor = "rgba(0,0,0,.45)";
      ctx.shadowBlur = 2;
      ctx.fill(new Path2D(eventSymbol(ev.kind)));
      ctx.restore();
    }

    // An event not read yet carries a dot in the corner of its part.
    for (const ev of events) {
      if (ev.read) continue;
      const cx = Math.max(4, Math.min(width - 4, x(ev.start) + 4));
      ctx.beginPath();
      ctx.arc(cx, recY + 4, 4, 0, Math.PI * 2);
      ctx.fillStyle = accent;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
      ctx.lineWidth = 1;
    }
    this._cursor(view, axisEnd);
  }

  // Now and playhead.
  _cursor({ ctx, width, height, x, text, muted }, axisEnd) {
    const now = Date.now();
    if (now > this.viewStart && now < this.viewStart + this.span) {
      ctx.strokeStyle = muted;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(x(now), 0);
      ctx.lineTo(x(now), axisEnd);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (this.playhead != null) {
      const px = x(this.playhead);
      if (px >= 0 && px <= width) {
        ctx.strokeStyle = "#e5484d";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(px, 3);
        ctx.lineTo(px, axisEnd);
        ctx.stroke();
        ctx.lineWidth = 1;
        ctx.fillStyle = "#e5484d";
        ctx.beginPath();
        ctx.moveTo(px - 5, 0);
        ctx.lineTo(px + 5, 0);
        ctx.lineTo(px, 7);
        ctx.fill();
        if (this.showTime) {
          const label = clock(new Date(this.playhead), true);
          ctx.font = "11px sans-serif";
          const w = Math.ceil(ctx.measureText(label).width) + 10;
          const lx = Math.max(w / 2, Math.min(width - w / 2, px));
          ctx.fillStyle = "#c9102c";
          ctx.beginPath();
          if (ctx.roundRect) ctx.roundRect(lx - w / 2, height - 15, w, 14, 4);
          else ctx.rect(lx - w / 2, height - 15, w, 14);
          ctx.fill();
          ctx.fillStyle = "#fff";
          ctx.textAlign = "center";
          ctx.fillText(label, lx, height - 4);
        }
      }
    }
    ctx.fillStyle = text;
  }
}

/* -------------------------------------------------------------------- player */

/*
 * One camera's video: live (Home Assistant's camera stream) or recordings (a playback
 * session of the integration). Quality "auto" starts low and goes up while playback is
 * smooth and the connection fast; stalls bring it down again.
 */
class Player {
  constructor(host) {
    this.host = host;
    this.video = host.video;
    this.hls = null;
    this.session = null;
    this.liveSound = null; // session id of the live picture with its own sound, if any
    this.mode = "live";
    this.quality = "auto";
    this.speed = 1; // playback speed of recordings; live always runs at 1x
    this.level = null; // quality actually playing: low/high (live), original/compatible (recordings)
    this.stalls = [];
    this.token = 0;
    this.video.addEventListener("error", () => this._mediaError());
    this.video.addEventListener("waiting", () => this._stalled());
    this.video.addEventListener("playing", () => {
      this._smooth();
      this.host.onPlaying?.();
    });
    this.starting = null; // token of the playback start still running
    this.video.addEventListener("ended", () => this.host.onEnded());
    // The picture kept from the last clip goes once the new one shows its first frame.
    this.video.addEventListener("playing", () => {
      this._shownKey = this._key();
      if (this.video.requestVideoFrameCallback) this.video.requestVideoFrameCallback(() => this._unfreeze());
      else this._unfreeze();
    });
    this._upgradeTimer = null;
    this._keepAlive = null;
  }

  get canHevc() {
    const media = window.MediaSource || window.ManagedMediaSource;
    return Boolean(
      (media && media.isTypeSupported && media.isTypeSupported(HEVC)) ||
        this.video.canPlayType('video/mp4; codecs="hvc1"'),
    );
  }

  _sizeKey(camera) {
    return camera.resolution || `${camera.entry_id}:${camera.channel_id}`;
  }

  // Whether the browser plays the recordings of the camera as they are, as far as known.
  playsOriginal(camera) {
    if (!camera?.codec?.includes("265")) return true;
    return this.canHevc && HEVC_FITS.get(this._sizeKey(camera)) !== false;
  }

  // Asks the browser whether it decodes H.265 in the picture size of the camera. Only a clear no
  // counts; onDecodeError catches a size that turns out not to play (see refused).
  async _askSize(camera) {
    const key = this._sizeKey(camera);
    const size = /^(\d+)x(\d+)$/.exec(camera.resolution || "");
    if (!size || HEVC_FITS.has(key) || !navigator.mediaCapabilities?.decodingInfo) return;
    try {
      const info = await navigator.mediaCapabilities.decodingInfo({
        type: "media-source",
        video: { contentType: HEVC, width: Number(size[1]), height: Number(size[2]), bitrate: 8e6, framerate: 25 },
      });
      if (!HEVC_FITS.has(key)) HEVC_FITS.set(key, info.supported !== false);
    } catch (_err) {
      /* unknown: try it */
    }
  }

  // Whether the video that failed was refused as a whole, not stopped by a damaged part.
  // Notes the picture size of the camera as one that does not play, unless the browser said that
  // it does: then the recording has another size, from before the camera was set to a new one.
  refused() {
    if (!this._refusal) return false;
    const key = this._sizeKey(this.camera);
    if (!HEVC_FITS.get(key)) HEVC_FITS.set(key, false);
    return true;
  }

  // Which picture the video shows: recordings of one camera.
  _key() {
    return this.camera ? `${this.mode}:${this.camera.entry_id}:${this.camera.channel_id}` : null;
  }

  // The video reports an error (Chrome: "video decode error"). The element stays dead until it is
  // loaded again: the panel starts the recording again beyond the damaged part (onDecodeError).
  _mediaError() {
    const error = this.video.error;
    // Code 4: the browser has no decoder for this video (damaged data it could not even read is
    // reported by the CHUNK_DEMUXER). Noted at once, also while the start still runs: hls.js
    // loads the video again after an error, which clears it. Only through hls.js: a video the
    // browser loads itself fails the same way without a network.
    if (error?.code === 4 && this.hls && this.mode === "playback" && this.level === "original" && this.camera?.codec?.includes("265") && !/CHUNK_DEMUXER/.test(error.message || ""))
      this._refusal = error;
    // Code 1 is a load that was cancelled on purpose.
    if (!error || error.code === 1 || this.mode !== "playback" || !this.session || this.starting != null) return;
    this.host.onDecodeError?.(error);
  }

  // Whether the recording playing has stopped on something the video cannot decode: it reports
  // an error (also when its event was missed), or it has not moved for DECODE_STUCK_WAIT ms while
  // picture is buffered ahead of it. Checked by the panel on every frame it draws.
  decodeProblem() {
    const video = this.video;
    if (this.mode !== "playback" || !this.session || this.starting != null) return false;
    if (this._refusal) return true;
    if (video.error && video.error.code !== 1) return true;
    if (video.paused || video.seeking || video.ended) {
      this._stuck = null;
      return false;
    }
    let ahead = 0;
    for (let i = 0; i < video.buffered.length; i += 1) {
      if (video.currentTime >= video.buffered.start(i) - 0.05 && video.currentTime <= video.buffered.end(i) + 0.05) ahead = video.buffered.end(i) - video.currentTime;
    }
    const now = performance.now();
    if (ahead < DECODE_STUCK_AHEAD || !this._stuck || this._stuck.ct !== video.currentTime) {
      this._stuck = ahead < DECODE_STUCK_AHEAD ? null : { ct: video.currentTime, since: now };
      return false;
    }
    return now - this._stuck.since >= DECODE_STUCK_WAIT;
  }

  // A recording that goes on with the next one (or a seek into another session) keeps the last
  // frame of the video on screen, with the loading animation, until the new picture plays,
  // instead of a black screen. Only for the same camera: a picture of another one would mislead.
  _freeze() {
    const video = this.video;
    if (this.mode !== "playback" || !this._shownKey || this._shownKey !== this._key() || video.readyState < 2 || !video.videoWidth) return;
    try {
      if (!this._freezeCanvas) {
        this._freezeCanvas = document.createElement("canvas");
        this._freezeCanvas.className = "freeze";
      }
      const canvas = this._freezeCanvas;
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      // It sits as the video does: the digital zoom of the panel applies to it too.
      canvas.style.transform = video.style.transform;
      canvas.style.transformOrigin = getComputedStyle(video).transformOrigin;
      video.after(canvas);
      clearTimeout(this._freezeTimer);
      // Never longer than a start can take: a picture that does not start must not keep the old one.
      this._freezeTimer = setTimeout(() => this._unfreeze(), 10e3);
    } catch (_err) {
      /* no picture to keep */
    }
  }

  _unfreeze() {
    clearTimeout(this._freezeTimer);
    this._freezeCanvas?.remove();
  }

  async _attach(url, token) {
    this._freeze();
    this._detach();
    this._refusal = null;
    const video = this.video;
    const nativeHls = video.canPlayType("application/vnd.apple.mpegurl");
    if (nativeHls && !window.MediaSource) {
      video.src = url;
    } else {
      const Hls = await loadHls();
      if (token !== this.token) return;
      if (!Hls.isSupported()) {
        video.src = url;
      } else {
        this.hls = new Hls({
          lowLatencyMode: this.mode === "live",
          // A recording plays from its first segment. Its playlist is still being written
          // while it plays, which hls.js takes for a live stream: it would start a few
          // segments before the end of what is written so far, and rewind to there when it
          // runs dry. Live pictures start at the live edge, as before.
          startPosition: this.mode === "live" ? -1 : 0,
          // Load the first segment while the video element is still being set up.
          startFragPrefetch: true,
          backBufferLength: 120,
          manifestLoadingMaxRetry: 6,
          levelLoadingMaxRetry: 6,
          fragLoadingMaxRetry: 6,
        });
        this.hls.on(Hls.Events.BUFFER_CODECS, (_e, data) => {
          if (token !== this.token) return;
          const sound = hasAudioTrack(data);
          this.host.setAudio(sound);
          if (!sound && this.mode === "live") this._liveSound(token);
        });
        this.hls.on(Hls.Events.ERROR, (_e, data) => {
          // A newer start ends this session on the server; the video stays until it is ready.
          if (token !== this.token) return;
          if (data.fatal) {
            if (data.type === Hls.ErrorTypes.MEDIA_ERROR) this.hls.recoverMediaError();
            else this.host.showError("playback_failed");
          }
        });
        this.hls.loadSource(url);
        this.hls.attachMedia(video);
      }
    }
    video.muted = !this.host.sound;
    await this._autoplay();
  }

  // Browsers only start a video with sound after a click on the page: when refused with
  // sound on, play muted instead, so the picture never waits for the sound setting.
  async _autoplay() {
    const video = this.video;
    try {
      await video.play();
    } catch (err) {
      if (video.muted || err?.name !== "NotAllowedError") return;
      this.host.sound = false;
      video.muted = true; // the sound button follows through its volumechange listener
      try {
        await video.play();
      } catch (_err) {
        /* autoplay may need a click */
      }
    }
  }

  // Play or continue after a click; the sound setting is applied before this.
  resume() {
    return this._autoplay();
  }

  _detach() {
    clearTimeout(this._upgradeTimer);
    this._closeRtc();
    if (this.hls) {
      this.hls.destroy();
      this.hls = null;
    }
    this.video.srcObject = null;
    this.video.removeAttribute("src");
    this.video.load();
    // The next source decides again whether it has sound.
    this.host.setAudio(null);
    // Loading resets the rate to the default one: set the speed again for the next source.
    this._applySpeed();
  }

  // Recordings play at the chosen speed (the browser keeps the pitch); live always at 1x.
  _applySpeed() {
    const rate = this.mode === "playback" ? this.speed : 1;
    this.video.defaultPlaybackRate = rate;
    this.video.playbackRate = rate;
  }

  setSpeed(speed) {
    this.speed = speed;
    this._applySpeed();
  }

  _closeRtc() {
    if (this.rtc) this.rtc.close();
    this.rtc = null;
  }

  async stop() {
    this.token += 1;
    this._unfreeze();
    this._detach();
    clearInterval(this._keepAlive);
    const session = this.session;
    this.session = null;
    this._breaks = [];
    this._stall = null;
    const sound = this.liveSound;
    this.liveSound = null;
    for (const id of [session && session.session_id, sound]) {
      if (!id) continue;
      try {
        await this.host.hass.callWS({ type: `${DOMAIN}/playback/stop`, session_id: id });
      } catch (_err) {
        /* gone already */
      }
    }
  }

  /*
   * Home Assistant's live stream keeps only AAC or MP3 sound, so a camera sending G.711 plays
   * silent there. When the device has sound on this stream, the integration serves the picture
   * with the sound converted to AAC, and the player switches to that session.
   * Resolves true when the converted picture is playing, false when the caller should carry on.
   */
  async _liveSound(token) {
    const camera = this.camera;
    const rank = this.level === "low" ? 2 : 1;
    if (this.liveSound || !camera || !camera.audio || camera.audio[rank] !== true) return false;
    try {
      const session = await this.host.hass.callWS({
        type: `${DOMAIN}/live/sound`,
        entry_id: camera.entry_id,
        channel_id: camera.channel_id,
        rank,
      });
      if (token !== this.token) {
        this.host.hass.callWS({ type: `${DOMAIN}/playback/stop`, session_id: session.session_id }).catch(() => {});
        return false;
      }
      this.liveSound = session.session_id;
      await this._attach(session.url, token);
      return true;
    } catch (err) {
      // The picture stays without sound; the reason is logged so a silent camera can be traced.
      console.warn("[hikvision-bridge] live picture with sound failed", err);
      return false;
    }
  }

  // ---- live

  async live(camera, quality) {
    this.mode = "live";
    this.quality = quality;
    this.speed = 1;
    const level = quality === "auto" ? (camera.live.low ? "low" : "high") : quality;
    await this._live(camera, level);
  }

  // WebRTC first when Home Assistant offers it for the camera (the same signalling its own
  // viewer uses), HLS otherwise or when WebRTC fails.
  async _live(camera, level, hlsOnly = false) {
    const entity = camera.live[level] || camera.live.high || camera.live.low;
    const token = ++this.token;
    clearInterval(this._keepAlive);
    if (this.session || this.liveSound) this.stop();
    this.token = token;
    this._closeRtc();
    if (!entity) {
      this._detach();
      this.host.showError("live_unavailable");
      return;
    }
    this.host.busy(true);
    this.host.clearError();
    try {
      const shown = camera.live[level] ? level : camera.live.high ? "high" : "low";
      // A sound format Home Assistant drops goes straight to the converted picture, before
      // WebRTC too: a silent WebRTC picture would play for a few seconds and then be replaced.
      // G.711 keeps its sound over WebRTC, so it converts only when WebRTC fails, before HLS.
      const convert = needsSoundConversion(camera, shown);
      const rtcFirst = convert && !hlsOnly && webrtcKeepsSound(camera, shown);
      const converted = async () => {
        this.level = shown;
        this.camera = camera;
        if (await this._liveSound(token)) {
          if (token === this.token) this.host.update();
          return true;
        }
        return token !== this.token;
      };
      if (convert && !rtcFirst && (await converted())) return;
      if (!hlsOnly && (await this._webrtc(camera, level, entity, token))) {
        if (token === this.token) {
          this.level = shown;
          this.camera = camera;
          this.host.update();
          // WebRTC can deliver a picture without its sound track too: same fallback as HLS.
          if (this.host.hasAudio === false) this._liveSound(token);
        }
        return;
      }
      if (token !== this.token) return;
      if (rtcFirst && (await converted())) return;
      this.level = shown;
      this.camera = camera;
      const { url } = await this.host.hass.callWS({ type: "camera/stream", entity_id: entity, format: "hls" });
      if (token !== this.token) return;
      await this._attach(url, token);
      this.host.update();
    } catch (err) {
      if (token === this.token) this.host.showError(err.code === "start_stream_failed" ? "live_encrypted" : "live_unavailable");
    }
  }

  /*
   * Live picture over WebRTC through Home Assistant's camera signalling (the same messages
   * its own player uses). Resolves true once the picture plays; false means use HLS: the
   * camera has no WebRTC provider, the connection failed or it took too long.
   */
  async _webrtc(camera, level, entity, token) {
    const hass = this.host.hass;
    if (!window.RTCPeerConnection || !hass.connection) return false;
    let types = [];
    try {
      ({ frontend_stream_types: types = [] } = await hass.callWS({ type: "camera/capabilities", entity_id: entity }));
    } catch (_err) {
      return false;
    }
    if (token !== this.token || !types.includes("web_rtc")) return false;
    let configuration = {};
    try {
      ({ configuration = {} } = await hass.callWS({ type: "camera/webrtc/get_client_config", entity_id: entity }));
    } catch (_err) {
      /* no extra servers: the local network needs none */
    }
    if (token !== this.token) return false;

    this._detach();
    const video = this.video;
    const pc = new RTCPeerConnection(configuration);
    const stream = new MediaStream();
    video.srcObject = stream;
    video.muted = !this.host.sound;
    let done = false;
    let closed = false;
    let session = null;
    let unsubscribe = null;
    const queued = [];

    const send = (candidate) =>
      hass.callWS({ type: "camera/webrtc/candidate", entity_id: entity, session_id: session, candidate }).catch(() => {});
    const teardown = () => {
      if (closed) return;
      closed = true;
      pc.close();
      if (unsubscribe) unsubscribe();
    };

    return new Promise((resolve) => {
      const finish = (ok) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        video.removeEventListener("playing", onPlaying);
        if (!ok) teardown();
        resolve(ok);
      };
      // Tracks arrive before the picture plays, so the sound track is known by then.
      const onPlaying = () => {
        this.host.setAudio(stream.getAudioTracks().length > 0);
        finish(true);
      };
      const timer = setTimeout(() => finish(false), RTC_START_MS);
      const rtc = {
        close: () => {
          finish(false);
          teardown();
        },
      };
      this.rtc = rtc;

      const onMessage = (message) => {
        if (closed) return;
        if (message.type === "session") {
          session = message.session_id;
          queued.splice(0).forEach(send);
        } else if (message.type === "answer") {
          pc.setRemoteDescription({ type: "answer", sdp: message.answer }).catch(() => finish(false));
        } else if (message.type === "candidate") {
          pc.addIceCandidate(message.candidate).catch(() => {});
        } else if (message.type === "error") {
          finish(false);
        }
      };

      pc.addTransceiver("video", { direction: "recvonly" });
      pc.addTransceiver("audio", { direction: "recvonly" });
      pc.ontrack = (event) => {
        stream.addTrack(event.track);
        this._autoplay();
      };
      pc.onicecandidate = (event) => {
        if (!event.candidate) return;
        const candidate = event.candidate.toJSON();
        if (session) send(candidate);
        else queued.push(candidate);
      };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState !== "failed") return;
        if (!done) finish(false);
        // Lost after it played: continue with HLS.
        else if (this.rtc === rtc && token === this.token) this._live(camera, level, true);
      };
      video.addEventListener("playing", onPlaying);

      pc.createOffer()
        .then((offer) => pc.setLocalDescription(offer))
        .then(() =>
          hass.connection.subscribeMessage(onMessage, {
            type: "camera/webrtc/offer",
            entity_id: entity,
            offer: pc.localDescription.sdp,
          }),
        )
        .then((stop) => {
          if (closed) stop();
          else unsubscribe = stop;
        })
        .catch(() => finish(false));
    });
  }

  // ---- recordings

  // ``convert`` plays this recording converted, whatever the camera's picture size.
  async play(camera, source, time, quality, resumeAt = null, convert = false) {
    this.mode = "playback";
    this.quality = quality;
    this.camera = camera;
    this.source = source;
    if (quality === "auto" && camera.codec?.includes("265") && this.canHevc && !HEVC_FITS.has(this._sizeKey(camera))) {
      // A start like any other meanwhile: a newer one drops it.
      const token = ++this.token;
      this.starting = token;
      await this._askSize(camera);
      if (this.starting === token) this.starting = null;
      if (token !== this.token) return;
    }
    let level = quality === "auto" ? "original" : quality;
    if (quality === "auto" && (convert || !this.playsOriginal(camera))) level = "compatible";
    this._applySpeed();
    await this._play(time, level, resumeAt);
  }

  async _play(time, level, resumeAt = null) {
    const token = ++this.token;
    this.host.busy(true);
    this.host.clearError();
    this.starting = token;
    const previous = this.session;
    try {
      const session = await this.host.hass.callWS({
        type: `${DOMAIN}/playback/start`,
        entry_id: this.camera.entry_id,
        channel_id: this.camera.channel_id,
        source: this.source,
        time: new Date(time).toISOString(),
        quality: level,
        ...(previous ? { replace: previous.session_id } : {}),
      });
      if (token !== this.token) {
        this.host.hass.callWS({ type: `${DOMAIN}/playback/stop`, session_id: session.session_id }).catch(() => {});
        return;
      }
      this.session = { ...session, start: new Date(session.start).getTime(), end: new Date(session.end).getTime() };
      this._breaks = [];
      this._stall = null;
      this.level = level;
      this.base = null;
      clearInterval(this._keepAlive);
      // Paused players stop asking for the playlist; keep the session alive meanwhile.
      this._keepAlive = setInterval(() => fetch(this.session ? this.session.url : "", { cache: "no-store" }).catch(() => {}), 20e3);
      await this._attach(session.url, token);
      // A session starts at the key frame before the wanted time: play on from that time,
      // not from the key frame, so the part before it is not shown a second time.
      if (resumeAt != null && token === this.token && this.session.start < resumeAt) {
        try {
          this.video.currentTime = (resumeAt - this.session.start) / 1000;
        } catch (_err) {
          /* the video cannot seek yet: it plays from the key frame */
        }
      }
      this.host.update();
    } catch (err) {
      if (token !== this.token) return;
      if (previous && this.session === previous) this.session = null;
      // Replaced by a newer start for the camera from elsewhere (another viewer).
      const code = err.code === "playback_replaced" ? "playback_busy" : err.code;
      this.host.showError(code || "playback_failed");
    } finally {
      if (this.starting === token) this.starting = null;
    }
  }

  // Recorded time now shown (ms), from the session start and the video position.
  get position() {
    if (this.mode === "live") return Date.now();
    if (!this.session) return null;
    const video = this.video;
    if (this.base == null && video.buffered.length) this.base = video.buffered.start(0);
    // Media time without the timestamp breaks before the playhead (each one is compared with the
    // playhead itself, not with the time already corrected for the breaks before it).
    let media = video.currentTime;
    for (const jump of this._jumps()) if (video.currentTime >= jump.to - 0.05) media -= jump.gap;
    const at = this.session.start + (media - (this.base ?? 0)) * 1000;
    // Broken time stamps in a recording can put the video hours past its end (#91). The time
    // shown stays within the session: the playhead stays on the timeline, and another camera
    // or the next recording carries on from there instead of a later day.
    return Math.min(Math.max(at, this.session.start), this.session.end);
  }

  // Breaks in the time stamps of the video. Some recordings jump forward by one 32-bit wrap of
  // the RTP clock (2^32 / 8000 s for sound, 2^32 / 90000 s = 47722 s for video), once or several
  // times: the video plays 0-12 s, then goes on days or hours later in media time, which the
  // buffered ranges show. The time shown must not count those jumps, or the clip seems to end
  // there. A break is remembered for the session: once the playhead is past it, hls.js drops the
  // video behind and the hole is gone from the buffer.
  _jumps() {
    if (!this._breaks) this._breaks = [];
    const buffered = this.video.buffered;
    for (let i = 1; i < buffered.length; i += 1) {
      const gap = buffered.start(i) - buffered.end(i - 1);
      if (gap <= TIMESTAMP_JUMP) continue;
      const known = this._breaks.find((b) => Math.abs(b.to - buffered.start(i)) < 1);
      // The part before the break may still grow: the gap is measured from where it ends.
      if (known) Object.assign(known, { from: buffered.end(i - 1), gap });
      else this._breaks.push({ from: buffered.end(i - 1), to: buffered.start(i), gap });
    }
    return this._breaks.sort((a, b) => a.to - b.to);
  }

  // At the end of a buffered range with another one ahead, play on from the next one (hls.js
  // does this for the first break, not always for the next ones).
  hopGap() {
    const video = this.video;
    if (video.seeking || video.ended) return;
    const buffered = video.buffered;
    for (let i = 0; i + 1 < buffered.length; i += 1) {
      if (video.currentTime >= buffered.end(i) - 0.3 && video.currentTime < buffered.start(i + 1)) {
        video.currentTime = buffered.start(i + 1) + 0.05;
        return;
      }
    }
  }

  // A clip that stalls at its very end. The last, tiny piece of a recording (a fraction of a
  // second) sometimes fails to be added to the video (hls.js: bufferAppendNoProgress). The video
  // then never learns that the stream is over: it waits at the end of what it has, with the
  // loading animation, and neither "ended" nor the clock reaches its end, so the clip never
  // goes on to the next one. Seen at 2x and 4x. The clip counts as ended when the video does not
  // move for STALL_WAIT, the playhead is at the end of what is buffered, and the recording is
  // almost over. The wait is long so that the stall is noticed: the clip was not played to its
  // end. Returns true then; `position` is the time of the playhead.
  endStall(position) {
    const video = this.video;
    const session = this.session;
    if (!session || position == null || video.paused || video.seeking || video.ended || this.starting != null || video.readyState >= 3 || video.currentTime < 0.5) {
      this._stall = null;
      return false;
    }
    const now = performance.now();
    if (!this._stall || this._stall.ct !== video.currentTime) {
      this._stall = { ct: video.currentTime, since: now };
      return false;
    }
    if (session.end - position > STALL_NEAR_END) return false;
    // Only when nothing more is coming: the playhead is at the end of its buffered range.
    let ahead = null;
    const buffered = video.buffered;
    for (let i = 0; i < buffered.length; i += 1) {
      if (video.currentTime >= buffered.start(i) - 0.05 && video.currentTime <= buffered.end(i) + 0.05) ahead = buffered.end(i) - video.currentTime;
    }
    if (ahead == null || ahead > 1) return false;
    return now - this._stall.since >= STALL_WAIT;
  }

  // Jumps inside the running session. False if that part is not prepared.
  jump(time) {
    // While a start is running the server has already ended the session still shown.
    if (this.mode !== "playback" || !this.session || this.base == null || this.starting != null) return false;
    const video = this.video;
    // Wanted time to media time: the breaks are applied in order, each one in the time already moved by the ones before.
    let offset = (time - this.session.start) / 1000 + this.base;
    for (const jump of this._jumps()) if (offset >= jump.from) offset += jump.gap;
    for (let i = 0; i < video.seekable.length; i += 1) {
      if (offset >= video.seekable.start(i) && offset <= video.seekable.end(i) - 0.5) {
        video.currentTime = offset;
        return true;
      }
    }
    return false;
  }

  // Seek inside the running session if that part is prepared, else start a new one. The
  // session keeps everything from its start and prepares a minute or more ahead.
  async seek(time) {
    if (!this.jump(time)) await this._play(time, this.level || "original");
  }

  // ---- automatic quality

  _stalled() {
    const now = Date.now();
    this.stalls = this.stalls.filter((t) => now - t < 20e3);
    this.stalls.push(now);
    this.host.busy(true);
    if (this.quality !== "auto" || this.mode !== "live" || this.level !== "high") return;
    if (this.stalls.length >= 2 && this.camera.live.low) {
      this.stalls = [];
      this._live(this.camera, "low");
    }
  }

  _smooth() {
    // A picture is playing: an error from an earlier attempt no longer applies.
    this.host.clearError();
    this.host.busy(false);
    clearTimeout(this._upgradeTimer);
    if (this.quality !== "auto" || this.mode !== "live" || this.level !== "low" || !this.camera.live.high) return;
    this._upgradeTimer = setTimeout(() => {
      const recent = this.stalls.filter((t) => Date.now() - t < 20e3).length;
      const bandwidth = this.hls ? this.hls.bandwidthEstimate : null;
      const connection = navigator.connection && navigator.connection.downlink;
      const fast = (bandwidth == null || bandwidth > 6e6) && (!connection || connection >= 5);
      if (!recent && fast && !this.video.paused) this._live(this.camera, "high");
    }, 6000);
  }
}

/* ---------------------------------------------------------------- digital zoom */

class DigitalZoom {
  /*
   * Digital pan and zoom, presentation only: a CSS transform on the picture (the video, or
   * the still of the preview), the stream is untouched. The wheel or a pinch zooms around the pointer, a drag pans while zoomed and
   * a double click or double tap returns to the whole picture.
   *
   * The panel is always armed. On a dashboard card the wheel and a swipe must keep scrolling
   * the page, so the card starts unarmed: a tap arms it, a double tap or the mouse leaving
   * the card returns to the whole picture and disarms. Tap one of a double tap arms, tap two
   * resets and disarms, so a quick double tap on an unarmed card changes nothing. Ctrl (or
   * Cmd) with the wheel, which is also how a trackpad pinch arrives, zooms without arming.
   */
  constructor(stage, picture, compact = false) {
    this.picture = picture;
    this.view = { scale: VIDEO_ZOOM_MIN, x: 0, y: 0 };
    let armed;
    stage.classList.add("zoomable");
    const arm = (on) => stage.classList.toggle("armed", (armed = on));
    arm(!compact);
    const pointers = new Map();
    let pinch = null; // midpoint and distance of the two fingers at the previous move
    let tap = null; // the previous tap, to recognise a double tap
    // A screen position relative to the unzoomed picture box.
    const at = (x, y) => {
      const box = this.picture.getBoundingClientRect();
      return { x: x - box.left + this.view.x, y: y - box.top + this.view.y };
    };
    stage.addEventListener(
      "wheel",
      (e) => {
        const ctrl = e.ctrlKey || e.metaKey;
        if (!armed && !ctrl) return; // the page scrolls
        if (ctrl) e.preventDefault(); // never zoom the whole page over the video
        const delta = e.deltaY * (e.deltaMode ? 33 : 1); // lines to pixels
        if (!delta || (delta > 0 && this.view.scale <= VIDEO_ZOOM_MIN)) return;
        e.preventDefault();
        this.zoomTo(this.view.scale * Math.exp(-delta / 400), at(e.clientX, e.clientY));
      },
      { passive: false },
    );
    stage.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      stage.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, travel: 0 });
      pinch = null;
    });
    stage.addEventListener("pointermove", (e) => {
      const p = pointers.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p.x;
      const dy = e.clientY - p.y;
      Object.assign(p, { x: e.clientX, y: e.clientY, travel: p.travel + Math.hypot(dx, dy) });
      if (!armed) return; // only the travel counts, to tell a tap from a swipe
      const view = this.view;
      if (pointers.size === 1) {
        view.x += dx;
        view.y += dy;
        this.zoomTo(view.scale);
        return;
      }
      const [a, b] = pointers.values();
      a.travel = b.travel = Infinity; // a pinch is no tap
      const now = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
      if (pinch?.distance) {
        // Zoom around the previous midpoint, then follow the fingers to the new one.
        this.zoomTo((view.scale * now.distance) / pinch.distance, at(pinch.x, pinch.y));
        view.x += now.x - pinch.x;
        view.y += now.y - pinch.y;
        this.zoomTo(view.scale);
      }
      pinch = now;
    });
    const release = (e) => {
      const p = pointers.get(e.pointerId);
      if (!p) return;
      pointers.delete(e.pointerId);
      pinch = null;
      if (e.type !== "pointerup" || p.travel > 8) return;
      const double = tap && e.timeStamp - tap.time < 350 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 30;
      tap = double ? null : { time: e.timeStamp, x: e.clientX, y: e.clientY };
      if (double) this.zoomTo(VIDEO_ZOOM_MIN);
      if (compact) arm(!double);
    };
    stage.addEventListener("pointerup", release);
    stage.addEventListener("pointercancel", release);
    // Only the mouse: a finger also "leaves" when it lifts after every tap.
    stage.addEventListener("pointerleave", (e) => {
      if (!compact || e.pointerType !== "mouse") return;
      this.zoomTo(VIDEO_ZOOM_MIN);
      arm(false);
    });
  }

  // Sets the magnification, keeping the picture under `at` (from the unzoomed picture box) in
  // place, and holds the zoomed picture over the whole picture box: no edge comes into view.
  zoomTo(scale, at) {
    const view = this.view;
    const next = Math.min(VIDEO_ZOOM_MAX, Math.max(VIDEO_ZOOM_MIN, scale || VIDEO_ZOOM_MIN));
    if (at) {
      view.x = at.x - ((at.x - view.x) * next) / view.scale;
      view.y = at.y - ((at.y - view.y) * next) / view.scale;
    }
    view.scale = next;
    const width = this.picture.offsetWidth;
    const height = this.picture.offsetHeight;
    view.x = Math.min(0, Math.max(width - width * next, view.x));
    view.y = Math.min(0, Math.max(height - height * next, view.y));
    this.picture.style.transform = next > VIDEO_ZOOM_MIN ? `translate(${view.x}px, ${view.y}px) scale(${next})` : "";
    this.picture.parentElement.classList.toggle("zoomed", next > VIDEO_ZOOM_MIN);
  }
}

/* ------------------------------------------------------------------- viewer */

const POPOVER = Object.prototype.hasOwnProperty.call(HTMLElement.prototype, "popover");
// A popover next to its button: below it, or above where there is no room. The size counts
// until the popover has one of its own.
function placePopup(button, popup, width, height) {
  if (!POPOVER) return;
  const rect = button.getBoundingClientRect();
  const wide = popup.offsetWidth || width;
  const high = popup.offsetHeight || height;
  const below = innerHeight - rect.bottom - 8 >= high + 6;
  popup.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - wide - 8))}px`;
  popup.style.top = `${below ? rect.bottom + 6 : Math.max(8, rect.top - high - 6)}px`;
}
const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

function firstWeekday(hass) {
  const chosen = WEEKDAYS.indexOf(hass?.locale?.first_weekday);
  if (chosen >= 0) return chosen;
  try {
    const locale = new Intl.Locale(hass?.language || "en");
    const info = locale.getWeekInfo?.() || locale.weekInfo;
    if (info?.firstDay) return info.firstDay % 7;
  } catch (_err) {
    /* unknown language */
  }
  return 1;
}

// How many months before the shown one the day picker looks for recordings.
const MONTHS_BACK = 6;

/*
 * Month calendar of the day picker, in a popover. Days with recordings get a dot; the
 * device keeps a calendar of them that `days(year, month)` asks for.
 */
class Calendar {
  constructor(button, popup, onPick) {
    this.button = button;
    this.popup = popup;
    this.onPick = onPick;
    this.selected = startOfDay(new Date());
    this.month = new Date(this.selected.getFullYear(), this.selected.getMonth(), 1);
    this.days = async () => null;
    this.language = "en";
    this.firstDay = 1;
    this.t = (key) => TEXT[key] || key;
    if (POPOVER) {
      popup.popover = "auto";
      button.popoverTargetElement = popup;
      popup.addEventListener("beforetoggle", (e) => {
        if (e.newState === "open") this._opening();
      });
      popup.addEventListener("toggle", (e) => {
        if (e.newState === "open") this._place();
      });
    } else {
      popup.classList.add("fallback");
      document.addEventListener("click", (e) => {
        if (!e.composedPath().some((el) => el === popup || el === button)) this.close();
      });
    }
    popup.addEventListener("click", (e) => this._click(e));
  }

  toggle() {
    // Without the popover API; with it the button opens and closes the popover itself.
    if (POPOVER) return;
    if (this.popup.classList.contains("open")) this.close();
    else {
      this._opening();
      this.popup.classList.add("open");
    }
  }

  close() {
    if (!POPOVER) this.popup.classList.remove("open");
    else if (this.popup.matches(":popover-open")) this.popup.hidePopover();
  }

  _opening() {
    this.month = new Date(this.selected.getFullYear(), this.selected.getMonth(), 1);
    this.render();
    this._place();
  }

  _place() {
    placePopup(this.button, this.popup, 296, 360);
  }

  async render() {
    const month = this.month;
    const year = month.getFullYear();
    const index = month.getMonth();
    const today = startOfDay(new Date());
    const count = new Date(year, index + 1, 0).getDate();
    const lead = (month.getDay() - this.firstDay + 7) % 7;
    const weekday = new Intl.DateTimeFormat(this.language, { weekday: "short" });
    // 7 January 2024 was a Sunday.
    const names = Array.from({ length: 7 }, (_, i) =>
      weekday.format(new Date(2024, 0, 7 + ((this.firstDay + i) % 7))).replace(/\.$/, "")
    );
    const title = new Intl.DateTimeFormat(this.language, { month: "long", year: "numeric" }).format(month);
    const cells = [];
    for (let day = 1; day <= count; day += 1) {
      const date = new Date(year, index, day);
      const classes = ["cal-day"];
      if (date.getTime() === today.getTime()) classes.push("cal-today"); // not "today", see .controls .today
      if (date.getTime() === this.selected.getTime()) classes.push("selected");
      cells.push(
        `<button class="${classes.join(" ")}" data-day="${isoDay(date)}"${date > today ? " disabled" : ""}>${day}</button>`
      );
    }
    const t = this.t;
    const last = year * 12 + index >= today.getFullYear() * 12 + today.getMonth();
    this.popup.innerHTML = `
      <div class="cal-head">
        <button class="icon-button" data-month="-1" title="${t("previous_month")}" aria-label="${t("previous_month")}">${ICONS.left}</button>
        <span class="cal-title">${title}</span>
        <button class="icon-button" data-month="1" title="${t("next_month")}" aria-label="${t("next_month")}"${last ? " disabled" : ""}>${ICONS.right}</button>
      </div>
      <div class="cal-grid">
        ${names.map((n) => `<span class="cal-wd">${n}</span>`).join("")}
        ${"<span></span>".repeat(lead)}${cells.join("")}
      </div>
      <div class="cal-foot"><span class="key" hidden>${t("recording_days")}</span><button data-today>${t("today")}</button></div>`;
    this.popup.classList.add("loading");
    const days = await this.days(year, index + 1);
    if (month !== this.month) return;
    this.popup.classList.remove("loading");
    if (!days) return;
    for (const button of this.popup.querySelectorAll("[data-day]")) {
      const recorded = days.has(Number(button.dataset.day.slice(8)));
      button.classList.toggle("rec", recorded);
      button.classList.toggle("norec", !recorded);
      // A day without recordings has nothing to show; the chosen day stays as it is.
      if (!recorded && !button.classList.contains("selected")) button.disabled = true;
    }
    this.popup.querySelector(".key").hidden = false;
    // No going back to months before the oldest recording.
    const back = this.popup.querySelector('[data-month="-1"]');
    if (back && !(await this._recordedBefore(year, index + 1))) {
      if (month === this.month) back.disabled = true;
    }
  }

  // Whether any of the months before this one (up to MONTHS_BACK) has a recording. True where
  // the device can't tell: then nothing is held back.
  async _recordedBefore(year, month) {
    for (let step = 1; step <= MONTHS_BACK; step += 1) {
      const at = new Date(year, month - 1 - step, 1);
      const days = await this.days(at.getFullYear(), at.getMonth() + 1);
      if (!days || days.size) return true;
    }
    return false;
  }

  _click(e) {
    const step = e.target.closest("[data-month]");
    if (step) {
      if (step.disabled) return;
      this.month = new Date(this.month.getFullYear(), this.month.getMonth() + Number(step.dataset.month), 1);
      this.render().then(() => this._place());
      this._place();
      return;
    }
    const day = e.target.closest("[data-day]");
    const today = e.target.closest("[data-today]");
    if ((!day || day.disabled) && !today) return;
    this.close();
    this.onPick(today ? new Date() : new Date(`${day.dataset.day}T00:00:00`));
  }
}

/*
 * Video, controls and timeline of one camera. Used by the card on its own and by the
 * panel next to its camera list.
 */
class Viewer {
  constructor(root, hass, options = {}) {
    this.root = root;
    this.hass = hass;
    this.compact = Boolean(options.compact);
    this.t = makeTranslator({});
    this.camera = null;
    this.source = null;
    this.mode = "live";
    this.quality = "auto";
    this.sound = false; // starts muted: browsers refuse autoplay with sound
    this.hasAudio = null; // whether the current stream carries sound; null until known
    this.day = startOfDay(new Date());
    this.data = { recordings: [], events: [] };
    this.cameras = []; // those that can share the clip list (#138); none in a dashboard card
    this._shared = new Set(); // keys of the cameras chosen for it, empty for only the one playing
    this._others = new Map(); // camera key -> { camera, source, day, data } of the others in it
    root.innerHTML = `
      <div class="viewer">
        <div class="stage">
          <video playsinline muted></video>
          <div class="badges"></div>
          <div class="overlay"></div>
          <div class="ptz" hidden></div>
        </div>
        <div class="splitter" role="separator" aria-orientation="horizontal" tabindex="0" hidden></div>
        <div class="clip" hidden><span class="clip-at">0:00</span><input type="range" min="0" max="1" step="0.1" value="0"><span class="clip-length">0:00</span></div>
        <div class="controls">
          <!-- 1. playback controls -->
          <div class="panel playback">
            <button class="icon-button" data-action="prev">${ICONS.prev}</button>
            <button class="icon-button seek" data-action="back">${ICONS.back}</button>
            <button class="icon-button" data-action="toggle">${ICONS.pause}</button>
            <button class="icon-button seek" data-action="forward">${ICONS.forward}</button>
            <button class="icon-button" data-action="next">${ICONS.next}</button>
          </div>
          <!-- 2. live / date / quality -->
          <div class="panel source-bar">
            <button class="live-button" data-action="live">${ICONS.live}<span></span></button>
            <div class="date-group">
              <button class="icon-button" data-action="day-prev">${ICONS.left}</button>
              <div class="date-picker">
                <button class="date-button" data-action="calendar">${ICONS.calendar}<span class="long"></span><span class="short"></span></button>
                <div class="calendar" role="dialog"></div>
              </div>
              <button class="icon-button" data-action="day-next">${ICONS.right}</button>
            </div>
            <select class="source" hidden></select>
            <select class="quality"></select>
            <button class="today" data-action="today"></button>
          </div>
          <!-- 3. sound / download / full screen (+ speed) -->
          <div class="panel tools">
            <select class="speed" hidden></select>
            <button class="icon-button" data-action="sound">${ICONS.soundOff}</button>
            <input class="volume" type="range" min="0" max="1" step="0.05" value="0">
            <button class="icon-button" data-action="download">${ICONS.download}</button>
            <button class="icon-button" data-action="fullscreen">${ICONS.fullscreen}</button>
          </div>
          <i class="brk brk1"></i><i class="grow"></i><i class="brk brk2"></i>
          <!-- 4. view switch / timeline zoom / legend / unread -->
          <div class="day-bar">
            <div class="segmented view-switch">
              <button data-action="view-timeline">${VIEW_ICONS.timeline}<span class="lbl"></span></button>
              <button data-action="view-clips">${VIEW_ICONS.clips}<span class="lbl"></span></button>
            </div>
            <button class="icon-button zoom" data-action="zoom-in">${ICONS.zoomIn}</button>
            <button class="icon-button zoom" data-action="zoom-out">${ICONS.zoomOut}</button>
            <div class="cam-picker" hidden>
              <button class="pick-cams">${ICONS.cams}<span class="lbl"></span><span class="count"></span></button>
              <div class="cam-menu" role="dialog"></div>
            </div>
            <div class="legend"></div>
            <div class="unread-box">
              <button class="unread" data-action="unread-only" aria-pressed="false" hidden></button>
              <button class="mark-read" data-action="mark-all-read" hidden></button>
            </div>
          </div>
        </div>
        <!-- 5. timeline -->
        <div class="timeline"></div>
        <div class="clips" hidden></div>
        <div class="hint" hidden></div>
        <dialog class="preview">
          <div class="preview-stage"><img alt="" draggable="false"><span class="none"></span></div>
          <div class="preview-bar">
            <button class="icon-button" data-preview="prev">${ICONS.prev}</button>
            <button class="icon-button" data-preview="play">${ICONS.play}</button>
            <button class="icon-button" data-preview="next">${ICONS.next}</button>
            <div class="preview-text"></div>
            <button class="preview-read" data-preview="read"></button>
            <button class="icon-button" data-preview="close">${ICONS.close}</button>
          </div>
        </dialog>
      </div>`;
    this.video = root.querySelector("video");
    // The element keeps its volume across sources; muting is separate (the sound button).
    this.video.volume = savedVolume();
    this.zoom = new DigitalZoom(root.querySelector(".stage"), this.video, this.compact);
    this.player = new Player(this);
    this.timeline = new Timeline(root.querySelector(".timeline"), (date) => this.seek(date));
    // A click on the round badge of an event plays that event (or the recording around it).
    this.timeline.onEvent = (ev) => this._jumpTo(ev, this.player.position ?? Date.now());
    // Events of a clip count as seen once it has actually played for a second: not while it is
    // only loading, and not when the list is scrolled to it with previous or next.
    this._readTimer = null;
    root.querySelector(".controls").addEventListener("click", (e) => this._click(e));
    // The PTZ buttons sit on the picture: a press there is no tap, pan or pinch of the digital
    // zoom (which would also capture the pointer and take the click away from the button).
    const ptz = root.querySelector(".ptz");
    for (const type of ["pointerdown", "pointerup", "dblclick", "wheel"]) {
      ptz.addEventListener(type, (e) => e.stopPropagation());
    }
    ptz.addEventListener("click", (e) => this._ptzPress(e.target.closest("[data-ptz]")));
    // Event kinds switched off in the legend leave the timeline and the previous/next buttons.
    this.hiddenEvents = savedHiddenEvents();
    root.querySelector(".legend").addEventListener("click", (e) => {
      const kind = e.target.closest("[data-kind]")?.dataset.kind;
      if (kind) this.toggleEvent(kind);
    });
    // Seek bar of the recording file playing now: dragging shows the time, letting go seeks.
    const clipRange = root.querySelector(".clip input");
    clipRange.addEventListener("input", () => {
      this._clipDrag = true;
      const shown = this._clip;
      const wanted = Number(clipRange.value) * 1000;
      // The time of day is shown here only in the clip list; the timeline carries it at its playhead.
      const dayTime = shown && this.view === "clips" ? ` · ${clock(new Date(shown.start + wanted))}` : "";
      root.querySelector(".clip-at").textContent = duration(wanted) + dayTime;
    });
    clipRange.addEventListener("change", () => {
      this._clipDrag = false;
      const clip = this._clip;
      if (clip) this.seek(new Date(clip.start + Number(clipRange.value) * 1000));
    });
    root.querySelector(".volume").addEventListener("input", (e) => this.setVolume(Number(e.target.value)));
    for (const range of root.querySelectorAll('input[type="range"]')) range.addEventListener("input", () => fillRange(range));
    root.querySelector(".clips").addEventListener("click", (e) => this._click(e));
    // Scrolling the clip list by hand (not the list scrolling itself) holds back its following.
    for (const type of ["wheel", "touchstart", "touchmove", "pointerdown"]) {
      root.querySelector(".clips").addEventListener(type, () => (this._clipsTouched = performance.now()), { passive: true });
    }
    this._cameraMenu(root.querySelector(".pick-cams"), root.querySelector(".cam-menu"));
    this._previewDialog();
    this._clipSize = savedNumber(CLIP_SIZE_KEY, (v) => v in CLIP_SIZES, CLIP_SIZE_DEFAULT);
    this._signed = new Map(); // path of a picture -> its signed address and when that was made
    // A restart of Home Assistant makes them invalid, and it counts each use as a failed login.
    this._forgetSigned = () => this._signed.clear();
    this._connection = this.hass.connection;
    this._connection?.addEventListener?.("disconnected", this._forgetSigned);
    this._pictureMisses = new Map(); // camera and source -> misses in a row, -1 once it had one
    this._splitter(root.querySelector(".splitter"));
    this.view = savedView();
    this._clips = [];
    this._unreadOnly = false; // the clip list shows only clips with unread detections (#135)
    this._readSince = new Set(); // detections read since then: their clips stay until it is switched
    this._clipSignature = null;
    this._clipObserver = null;
    this._activeClip = -1;
    this._applyView();
    root.querySelector(".quality").addEventListener("change", (e) => this.setQuality(e.target.value));
    root.querySelector(".speed").addEventListener("change", (e) => this.setSpeed(Number(e.target.value)));
    root.querySelector(".source").addEventListener("change", (e) => {
      this.source = e.target.value;
      this.loadTimeline();
      if (this.mode === "playback") this.seek(new Date(this.player.position ?? Date.now()));
    });
    this._days = new Map();
    this.calendar = new Calendar(root.querySelector(".date-button"), root.querySelector(".calendar"), (day) => this.setDay(day));
    this.calendar.days = (year, month) => this._recordedDays(year, month);
    this.video.addEventListener("pause", () => this.update());
    this.video.addEventListener("play", () => this.update());
    this.video.addEventListener("volumechange", () => this._soundButton());
    this.video.addEventListener("loadedmetadata", () => this._fit());
    this.video.addEventListener("resize", () => this._fit());
    this._stageSize = new ResizeObserver(() => {
      this._fit();
      this.zoom.zoomTo(this.zoom.view.scale);
    });
    this._stageSize.observe(root.querySelector(".stage"));
    this._stageSize.observe(this.video); // a resized video keeps its zoom inside the new box
    this._tick = setInterval(() => this._frame(), 250);
    this._refresh = setInterval(() => {
      if (isoDay(this.day) === isoDay(new Date())) this.loadTimeline();
    }, 60e3);
    loadTexts(hass).then((resources) => {
      this.t = makeTranslator(resources);
      this._label();
      this.update();
      this._renderClips(true); // a list that came before the texts has the names of the kinds only now
    });
    this._label();
  }

  // Dragging the upper edge of the clip list (or the arrow keys on it) shares out the height
  // between the video and the list; the height is remembered in this browser (#135).
  _splitter(bar) {
    const box = this.root.querySelector(".clips");
    const apply = (height) => {
      const wanted = Math.round(Math.max(CLIPS_HEIGHT_MIN, height));
      box.style.setProperty("--hb-clips-height", `${wanted}px`);
      return wanted;
    };
    const saved = savedNumber(CLIPS_HEIGHT_KEY, (v) => v >= CLIPS_HEIGHT_MIN, 0);
    if (saved) apply(saved);
    // The list may show less than asked for (small window): what it shows is what counts.
    const keep = () => rememberNumber(CLIPS_HEIGHT_KEY, apply(box.offsetHeight));
    let from = null;
    bar.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      e.preventDefault();
      bar.setPointerCapture(e.pointerId);
      from = { y: e.clientY, height: box.offsetHeight };
    });
    bar.addEventListener("pointermove", (e) => {
      if (from) apply(from.height + from.y - e.clientY);
    });
    for (const type of ["pointerup", "pointercancel"]) {
      bar.addEventListener(type, () => {
        if (from) keep();
        from = null;
      });
    }
    bar.addEventListener("keydown", (e) => {
      const step = { ArrowUp: 24, ArrowDown: -24 }[e.key];
      if (!step) return;
      e.preventDefault();
      apply(box.offsetHeight + step);
      keep();
    });
  }

  // The zoom buttons change the timeline, or the size of the pictures in the clip list (#135).
  _zoomView(direction) {
    if (this.view !== "clips") {
      this.timeline.zoom(direction);
      return;
    }
    this._clipSize = Math.min(CLIP_SIZES.length - 1, Math.max(0, this._clipSize + direction));
    rememberNumber(CLIP_SIZE_KEY, this._clipSize);
    this._showClipSize();
    this._markClip(this.player.position ?? this.timeline.playhead, true);
  }

  _showClipSize() {
    const clips = this.view === "clips";
    this.root.querySelector(".clips").style.setProperty("--hb-clip-size", `${CLIP_SIZES[this._clipSize]}px`);
    this.root.querySelector('[data-action="zoom-in"]').disabled = clips && this._clipSize === CLIP_SIZES.length - 1;
    this.root.querySelector('[data-action="zoom-out"]').disabled = clips && this._clipSize === 0;
  }

  destroy() {
    clearInterval(this._tick);
    clearInterval(this._refresh);
    this._stageSize.disconnect();
    this._previewSize.disconnect();
    this._connection?.removeEventListener?.("disconnected", this._forgetSigned);
    this.timeline.destroy();
    this._clipObserver?.disconnect();
    if (this._closeMenu) document.removeEventListener("click", this._closeMenu);
    this._othersRun = (this._othersRun || 0) + 1; // cameras still being read are dropped
    this.player.stop();
  }

  _fit() {
    fitShape(this.video, this.camera);
  }

  // The button shows whether sound plays and offers the opposite; without a sound track in
  // the stream there is nothing to switch on, so it is disabled.
  _soundButton() {
    const button = this.root.querySelector('[data-action="sound"]');
    const muted = this.video.muted;
    const silent = this.hasAudio === false;
    button.innerHTML = muted || silent ? ICONS.soundOff : ICONS.soundOn;
    button.disabled = silent;
    const label = this.t.ui(silent ? "no_sound" : muted ? "sound_on" : "sound_off");
    button.title = label;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(!muted && !silent));
    // The volume slider shows 0 while muted, like Home Assistant's own player.
    const slider = this.root.querySelector(".volume");
    slider.value = String(muted || silent ? 0 : this.video.volume);
    fillRange(slider);
    slider.disabled = silent;
    slider.title = this.t.ui("volume");
    slider.setAttribute("aria-label", this.t.ui("volume"));
  }

  // From the volume slider: 0 mutes, anything above sets that volume and switches sound on.
  setVolume(value) {
    if (this.hasAudio === false) return;
    if (value > 0) {
      this.video.volume = value;
      rememberVolume(value);
    }
    this.sound = value > 0;
    this.video.muted = !this.sound;
  }

  // Called by the player once it knows the sound track of the stream (null: not yet known).
  setAudio(value) {
    this.hasAudio = value;
    this._soundButton();
  }

  // A picture started: an error shown for an earlier attempt no longer applies.
  clearError() {
    if (this._error == null) return;
    this._error = null;
    this._overlay();
  }

  _label() {
    const t = this.t.ui;
    const titles = {
      prev: "previous_event",
      back: "back",
      forward: "forward",
      next: "next_event",
      download: "download",
      fullscreen: "fullscreen",
      "day-prev": "previous_day",
      "day-next": "next_day",
      "zoom-in": "zoom_in",
      "zoom-out": "zoom_out",
    };
    for (const [action, key] of Object.entries(titles)) {
      const button = this.root.querySelector(`[data-action="${action}"]`);
      button.title = t(key);
      button.setAttribute("aria-label", t(key));
    }
    this.root.querySelector(".live-button span").textContent = t("live");
    this.root.querySelector(".live-button").title = t("live");
    this._soundButton();
    this.root.querySelector(".today").textContent = t("today");
    for (const view of ["timeline", "clips"]) {
      const button = this.root.querySelector(`[data-action="view-${view}"]`);
      button.querySelector(".lbl").textContent = t(`view_${view}`);
      button.title = t(`view_${view}`);
      button.setAttribute("aria-label", t(`view_${view}`));
    }
    this.root.querySelector(".splitter").setAttribute("aria-label", t("view_clips"));
    const picker = this.root.querySelector(".date-button");
    picker.title = t("pick_day");
    picker.setAttribute("aria-label", t("pick_day"));
    this.calendar.t = t;
    this.calendar.language = this.hass?.language || "en";
    this.calendar.firstDay = firstWeekday(this.hass);
    this._dateLabel();
    this.timeline.kindName = (k) => this.t.recording(k);
    this.timeline.eventName = (k) => this.t.event(k);
    this._qualityOptions();
    this._speedOptions();
    this._legend();
    this._unreadBar();
    this._ptzButtons();
    this._cameraPicker();
  }

  // The PTZ buttons of the camera whose button entities are on (#101), shown on the live picture.
  _ptzButtons() {
    const box = this.root.querySelector(".ptz");
    const moves = this.camera?.ptz || {};
    box.innerHTML = PTZ_GROUPS.map((group) => group.filter((direction) => moves[direction]))
      .filter((group) => group.length)
      .map(
        (group) =>
          `<div class="group">${group
            .map((direction) => `<button class="icon-button" data-ptz="${direction}">${PTZ_ICONS[direction]}</button>`)
            .join("")}</div>`,
      )
      .join("");
    for (const button of box.querySelectorAll("[data-ptz]")) {
      const label = this.t.ptz(button.dataset.ptz);
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    box.hidden = this.mode !== "live" || !box.childElementCount;
  }

  // One press of a PTZ button: the button entity moves the camera a short step. Presses while
  // one is still under way are dropped, so the camera does not go on moving after the last one.
  async _ptzPress(button) {
    const entity = button && this.camera?.ptz?.[button.dataset.ptz];
    if (!entity || button.classList.contains("busy")) return;
    button.classList.add("busy");
    button.classList.remove("failed");
    try {
      await this.hass.callService("button", "press", { entity_id: entity });
      button.title = this.t.ptz(button.dataset.ptz);
    } catch (err) {
      button.classList.add("failed");
      button.title = `${this.t.ptz(button.dataset.ptz)}: ${err?.message || err}`;
    } finally {
      button.classList.remove("busy");
    }
  }

  _speedOptions() {
    const select = this.root.querySelector(".speed");
    select.innerHTML = SPEEDS.map((s) => `<option value="${s}">${s}x</option>`).join("");
    select.title = this.t.ui("speed");
    select.value = String(this.player.speed);
  }

  setSpeed(speed) {
    this.player.setSpeed(speed);
    this.update();
  }

  _qualityOptions() {
    const select = this.root.querySelector(".quality");
    const t = this.t.ui;
    const options = this.mode === "live" ? ["auto", "low", "high"] : ["auto", "original", "compatible"];
    if (!options.includes(this.quality)) this.quality = "auto";
    select.innerHTML = options.map((o) => `<option value="${o}">${t(o)}</option>`).join("");
    select.title = t("quality");
    select.value = this.quality;
  }

  _legend() {
    const listed = this._listedCameras();
    const kinds = new Set(listed.flatMap((l) => l.data.recordings.map((r) => r.kind)));
    const events = new Set(listed.flatMap((l) => l.data.events.map((e) => e.kind)));
    this.root.querySelector(".legend").innerHTML = legendHtml(kinds, events, this.hiddenEvents, this.t);
  }

  // Events of the kinds shown: the timeline and previous/next use only these.
  _shownEvents() {
    return this.data.events.filter((e) => !this.hiddenEvents.has(e.kind));
  }

  toggleEvent(kind) {
    if (this.hiddenEvents.has(kind)) this.hiddenEvents.delete(kind);
    else this.hiddenEvents.add(kind);
    rememberHiddenEvents(this.hiddenEvents);
    this.timeline.events = this._shownEvents();
    this.timeline.draw();
    this._legend();
    // Detections switched off in the legend get no clip of their own either.
    this._renderClips();
  }

  // The recordings of the day joined into clips, as the clip list shows them.
  _joinedClips() {
    if (this._joinedOf !== this.data.recordings) {
      this._joinedOf = this.data.recordings;
      this._joined = clipsOf(this.data.recordings);
    }
    return this._joined;
  }

  // The recording file that contains a moment, if any.
  _recordingAt(time) {
    return this.data.recordings.find((r) => r.start <= time && time < r.end) || null;
  }

  setHass(hass) {
    this.hass = hass;
  }

  // ---- several cameras in one clip list (#138)

  // The cameras the list can show, from the panel.
  setCameras(cameras) {
    this.cameras = cameras;
    try {
      const known = new Set(cameras.map(cameraKey));
      const stored = JSON.parse(localStorage.getItem(CLIP_CAMERAS_KEY) || "[]");
      this._shared = new Set(stored.filter((key) => known.has(key)).slice(0, CLIP_CAMERAS_MAX));
    } catch (_err) {
      /* storage unavailable: only the camera playing */
    }
    this._cameraPicker();
  }

  // The cameras in the clip list besides the one playing.
  _alsoListed() {
    if (this.view !== "clips" || !this.camera) return [];
    const own = cameraKey(this.camera);
    return this.cameras.filter((c) => cameraKey(c) !== own && this._shared.has(cameraKey(c)) && c.sources.length);
  }

  // Recordings and events of the day of every camera on screen: the one playing, and in the clip
  // list the others whose answer has come.
  _listedCameras() {
    const listed = this.camera ? [{ camera: this.camera, source: this.source, data: this.data }] : [];
    for (const camera of this._alsoListed()) {
      const other = this._others.get(cameraKey(camera));
      if (other?.day === this.day.getTime()) listed.push(other);
    }
    return listed;
  }

  _dataOf(clip) {
    if (this.camera && clip.cam === cameraKey(this.camera)) return this.data;
    return this._others.get(clip.cam)?.data ?? NO_DATA;
  }

  // Reads the day of the other cameras, one after the other: they are often on the same recorder.
  async _loadOthers() {
    const run = (this._othersRun = (this._othersRun || 0) + 1);
    const day = this.day;
    for (const camera of this._alsoListed()) {
      const source = camera.sources.includes(this.source) ? this.source : camera.sources[0];
      const result = await this._readDay(camera, source, day).catch(() => null);
      if (run !== this._othersRun || this.day !== day) return;
      const key = cameraKey(camera);
      const kept = this._others.get(key);
      // As in loadTimeline: a camera that does not answer keeps the clips it has.
      if (!result || (result.error && kept?.day === day.getTime())) continue;
      this._others.set(key, { camera, source, day: day.getTime(), data: { recordings: result.recordings, events: result.events } });
      this._showListed();
    }
  }

  _showListed() {
    this._legend();
    this._unreadBar();
    this._renderClips();
    this._hint();
  }

  _cameraMenu(button, menu) {
    if (POPOVER) {
      menu.popover = "auto";
      button.popoverTargetElement = menu;
      menu.addEventListener("toggle", (e) => {
        if (e.newState === "open") placePopup(button, menu, 280, 240);
      });
    } else {
      menu.classList.add("fallback");
      button.addEventListener("click", () => menu.classList.toggle("open"));
      this._closeMenu = (e) => {
        if (!e.composedPath().some((el) => el === menu || el === button)) menu.classList.remove("open");
      };
      document.addEventListener("click", this._closeMenu);
    }
    menu.addEventListener("change", (e) => this._shareCamera(e.target.value, e.target.checked));
  }

  // The button that says how many cameras are in the list, and its menu.
  _cameraPicker() {
    const cameras = this.cameras.filter((c) => c.sources.length);
    const picker = this.root.querySelector(".cam-picker");
    picker.hidden = this.view !== "clips" || cameras.length < 2;
    const count = this._alsoListed().length + 1;
    const button = picker.querySelector(".pick-cams");
    button.classList.toggle("shared", count > 1);
    button.querySelector(".lbl").textContent = this.t.ui("cameras");
    button.querySelector(".count").textContent = String(count);
    button.title = `${this.t.ui("view_clips")}: ${this.t.ui("cameras")}`;
    button.setAttribute("aria-label", `${button.title} (${count})`);
    const menu = picker.querySelector(".cam-menu");
    menu.setAttribute("aria-label", button.title);
    const own = this.camera && cameraKey(this.camera);
    const devices = new Set(cameras.map((c) => c.entry_id)).size > 1;
    // The boxes are kept while the menu is open: a new one would lose the keyboard focus.
    const shown = [...menu.querySelectorAll("input")];
    if (shown.map((box) => box.value).join() !== cameras.map(cameraKey).join()) {
      menu.replaceChildren(
        ...cameras.map((camera) => {
          const box = Object.assign(document.createElement("input"), { type: "checkbox", value: cameraKey(camera) });
          const name = Object.assign(document.createElement("span"), { textContent: `${camera.name} ` });
          if (devices) name.append(Object.assign(document.createElement("span"), { className: "of", textContent: camera.device }));
          const label = document.createElement("label");
          label.append(box, name);
          return label;
        }),
      );
    }
    for (const box of menu.querySelectorAll("input")) {
      // The camera playing is always in the list.
      box.checked = box.value === own || this._shared.has(box.value);
      box.disabled = box.value === own || (!box.checked && count >= CLIP_CAMERAS_MAX);
    }
  }

  _shareCamera(key, on) {
    if (!this.camera) return;
    const own = cameraKey(this.camera);
    // The camera playing now stays in the list when a clip of another one plays.
    if (on) this._shared.add(own).add(key);
    else this._shared.delete(key);
    if (!this._alsoListed().length) this._shared.clear();
    try {
      localStorage.setItem(CLIP_CAMERAS_KEY, JSON.stringify([...this._shared]));
    } catch (_err) {
      /* storage unavailable: applies until the page is reloaded */
    }
    this._cameraPicker();
    this._showListed();
    this._loadOthers();
  }

  // Plays a clip of the list; one of another camera changes to that camera.
  async _playClip(clip) {
    this._going = clip;
    this.onCamera?.(clip.camera);
    try {
      if (clip.cam === cameraKey(this.camera)) {
        this._turn = (this._turn || 0) + 1; // a change to another camera still under way is dropped
        await this.seek(new Date(clip.start));
      } else await this.setCamera(clip.camera, clip.start);
    } finally {
      if (this._going === clip) this._going = null;
    }
  }

  // The clip of the camera playing that holds a moment, the later one where two overlap.
  _clipAt(time) {
    const own = this._clips.filter((c) => c.cam === cameraKey(this.camera) && time < c.end);
    return own.filter((c) => c.start <= time).pop() ?? own.find((c) => c.start - CLIP_EARLY <= time) ?? null;
  }

  // Previous and next in a list of several cameras go by its order: their clips overlap in time.
  _clipStep(direction, position) {
    const at = this._going ?? this._clipAt(position);
    const index = at ? this._clips.findIndex((c) => c.cam === at.cam && c.start === at.start) : -1;
    if (direction === "next") return index >= 0 ? this._clips[index + 1] : this._clips.find((c) => c.start > position);
    if (index < 0) return this._clips.filter((c) => c.start < position).pop();
    // A clip played more than 2 s starts over first.
    return !this._going && position > at.start + 2000 ? at : this._clips[index - 1];
  }

  // `at` is the moment to play there; without it the camera follows the one before.
  async setCamera(camera, at = null) {
    if (this.camera && camera && cameraKey(this.camera) === cameraKey(camera)) return;
    // During playback the next camera continues at the recorded time now shown.
    const resume = at ?? (this.camera && this.mode === "playback" ? (this._target?.time ?? this.player.position ?? this.timeline.playhead) : null);
    const paused = at == null && this.video.paused;
    const turn = (this._turn = (this._turn || 0) + 1);
    await this.player.stop();
    if (turn !== this._turn) return; // another camera was chosen meanwhile
    // What is known of the day stays in the clip list, and is there at once on the way back.
    if (this.camera && this._loadedKey) {
      this._others.set(cameraKey(this.camera), { camera: this.camera, source: this.source, day: this.day.getTime(), data: this.data });
    }
    this.camera = camera;
    this.zoom.zoomTo(VIDEO_ZOOM_MIN); // another camera starts with the whole picture
    this._ptzButtons();
    if (!camera) {
      this.showMessage(this.t.ui("select_camera"));
      return;
    }
    // Keep the recording source when the next camera has it too.
    this.source = camera.sources.includes(this.source) ? this.source : camera.sources[0] || null;
    const select = this.root.querySelector(".source");
    select.hidden = camera.sources.length < 2;
    select.innerHTML = camera.sources.map((s) => `<option value="${s}">${this.t.source(s)}</option>`).join("");
    select.title = this.t.ui("source");
    if (this.source) select.value = this.source;
    const known = this._others.get(cameraKey(camera));
    if (known && known.day === this.day.getTime() && known.source === this.source) {
      this._timelineKey = this._loadedKey = this._dayKey();
      this.data = known.data;
      this._showDay();
    } else {
      this.data = { recordings: [], events: [] };
      this._loadedKey = null;
    }
    this._cameraPicker();
    this.loadTimeline();
    if (resume == null || !camera.sources.length) return this.goLive();
    await this.seek(new Date(resume));
    if (paused && this.camera === camera && this.mode === "playback") this.video.pause();
  }

  _dateLabel() {
    showDate(this.root.querySelector(".date-button"), this.day, this.hass?.language || "en");
    this.calendar.selected = this.day;
    this._dayButtons();
  }

  // There is no day after today.
  _dayButtons() {
    const next = this.root.querySelector('[data-action="day-next"]');
    if (next) next.disabled = isoDay(this.day) >= isoDay(new Date());
  }

  _recordedDays(year, month) {
    const camera = this.camera;
    if (!camera || !this.source) return Promise.resolve(null);
    const key = `${camera.entry_id}/${camera.channel_id}/${this.source}/${year}-${month}`;
    const now = new Date();
    const current = year === now.getFullYear() && month === now.getMonth() + 1;
    const cached = this._days.get(key);
    // The running month gains days; ask again after a while.
    if (cached && (!current || Date.now() - cached.at < 10 * 60e3)) return cached.days;
    const days = this.hass
      .callWS({ type: `${DOMAIN}/days`, entry_id: camera.entry_id, channel_id: camera.channel_id, source: this.source, year, month })
      .then((result) => (result.days ? new Set(result.days) : null))
      .catch(() => null)
      .then((found) => {
        // No answer this time (device busy with a playback): ask again next time.
        if (!found && this._days.get(key)?.days === days) this._days.delete(key);
        return found;
      });
    this._days.set(key, { at: Date.now(), days });
    return days;
  }

  setDay(day) {
    this.day = startOfDay(day);
    this._dateLabel();
    this.timeline.setDay(this.day);
    this.loadTimeline();
  }

  _dayKey() {
    return `${cameraKey(this.camera)}/${this.source}/${this.day.getTime()}`;
  }

  _readDay(camera, source, day) {
    return readDay(this.hass, camera, source, day);
  }

  // Puts the day of the camera on the timeline and into the clip list.
  _showDay() {
    this.timeline.loading = this.loading = false;
    this.timeline.recordings = this.data.recordings;
    this.timeline.events = this._shownEvents();
    this.timeline.draw();
    this._showListed();
  }

  async loadTimeline() {
    const camera = this.camera;
    if (!camera) return;
    const day = this.day;
    if (this.timeline.dayStart !== day.getTime()) this.timeline.setDay(day);
    this._dateLabel();
    const key = this._dayKey();
    // A day not shown yet is loading until its search answers; the minute refresh of today
    // keeps the recordings on screen meanwhile.
    if (key !== this._timelineKey) {
      this._timelineKey = key;
      this._loadedKey = null;
      this._readSince.clear();
      this.data = { recordings: [], events: [] };
      this.timeline.recordings = [];
      this.timeline.events = [];
      this.timeline.loadingText = this.t.ui("loading");
      this.timeline.loading = this.loading = true;
      this.timeline.draw();
      this._renderClips();
      this._hint();
      this._unreadBar();
    }
    try {
      const result = await this._readDay(camera, this.source, day);
      if (key !== this._timelineKey) return;
      // A refresh the device did not answer keeps what is on screen: an empty answer would drop
      // the whole list, and the next one load every picture again (#137).
      if (result.error && this._loadedKey === key) return;
      this._loadedKey = result.error ? null : key;
      this.data = { recordings: result.recordings, events: result.events };
    } catch (_err) {
      if (key !== this._timelineKey || this._loadedKey === key) return;
      this.data = { recordings: [], events: [] };
    }
    this._showDay();
    this._loadOthers();
  }

  // Events of the day not read yet, with the button that marks them all read.
  _unreadBar() {
    const count = this._listedCameras().reduce((sum, l) => sum + l.data.events.filter((ev) => !ev.read).length, 0);
    const badge = this.root.querySelector(".unread");
    const button = this.root.querySelector(".mark-read");
    badge.textContent = `${this.t.ui("unread")}: ${count}`;
    button.textContent = this.t.ui("mark_all_read");
    // In the clip list the count is a button that leaves only those clips; while it is on it
    // stays, to switch it off again.
    const clips = this.view === "clips";
    badge.disabled = !clips;
    badge.setAttribute("aria-pressed", String(clips && this._unreadOnly));
    badge.hidden = count === 0 && !(clips && this._unreadOnly);
    button.hidden = count === 0;
    this._clipDots();
  }

  // A clip counts as seen once it has played for a second. The timer is set when the video
  // starts; if it is paused or seeking again by then, nothing is marked.
  onPlaying() {
    clearTimeout(this._readTimer);
    this._readTimer = setTimeout(() => {
      if (this.view !== "clips" || this.mode !== "playback" || this.video.paused || this.video.seeking) return;
      const position = this.player.position;
      const own = cameraKey(this.camera);
      const clip = position == null ? null : this._clips.find((c) => c.cam === own && c.start <= position && position < c.end);
      if (!clip) return;
      const unread = this.data.events.filter((ev) => !ev.read && ev.start < clip.end && ev.end >= clip.start);
      if (unread.length) this._markRead(unread);
    }, 1000);
  }

  // A moment without a recording (an event the recorder kept no video of) is seen once it is
  // chosen: its events are read at once.
  _opened(time) {
    const opened = this.data.events.filter((ev) => !ev.read && ev.start <= time && time <= ev.end);
    if (opened.length) this._markRead(opened);
  }

  // An event is read once the playhead plays through it. Clips start before their events
  // (the recorder keeps the seconds before), so opening a clip alone does not read them. A
  // short event between two frames still counts: the playhead covers the stretch it moved.
  _playedThrough(position) {
    const last = this._readUpTo;
    this._readUpTo = position;
    const from = last != null && position >= last && position - last < 2000 ? last : position;
    const played = this.data.events.filter((ev) => !ev.read && ev.start <= position && ev.end >= from);
    if (played.length) this._markRead(played);
  }

  _markRead(events, read = true, camera = this.camera) {
    if (!camera || !events.length) return;
    for (const ev of events) {
      ev.read = read;
      if (read && this._unreadOnly) this._readSince.add(`${ev.entity_id}|${ev.iso}`);
    }
    this.timeline.draw();
    this._unreadBar();
    this.hass
      .callWS({
        type: `${DOMAIN}/events/read`,
        entry_id: camera.entry_id,
        channel_id: camera.channel_id,
        events: events.map((ev) => ({ entity_id: ev.entity_id, start: ev.iso })),
        read,
      })
      .catch(() => {});
  }

  async _markAll() {
    const day = this.day;
    // Those of every camera in the list: they are in the count next to the button.
    for (const { camera } of this._listedCameras()) {
      if (!this._dataOf({ cam: cameraKey(camera) }).events.some((ev) => !ev.read)) continue;
      try {
        await this.hass.callWS({
          type: `${DOMAIN}/events/read_all`,
          entry_id: camera.entry_id,
          channel_id: camera.channel_id,
          start: day.toISOString(),
          end: new Date(day.getTime() + DAY).toISOString(),
        });
      } catch (_err) {
        continue;
      }
      // Another camera or day may be on screen by now: only what is still shown changes.
      if (this.day !== day) return;
      for (const ev of this._dataOf({ cam: cameraKey(camera) }).events) ev.read = true;
    }
    this.timeline.draw();
    this._unreadBar();
    if (this._unreadOnly) this._toggleUnreadOnly(); // nothing left to show
  }

  _toggleUnreadOnly() {
    this._unreadOnly = !this._unreadOnly;
    this._readSince.clear();
    this._unreadBar();
    this._renderClips();
  }

  // Read or unread, turned round for a whole clip.
  _toggleRead(clip) {
    const events = this._eventsOf(clip);
    const unread = events.filter((ev) => !ev.read);
    this._markRead(unread.length ? unread : events, unread.length > 0, clip.camera);
  }

  // ---- clip list: one picture per recording, loaded when it scrolls into view

  _setView(view) {
    if (this.view === view) return;
    this.view = view;
    rememberView(view);
    this._applyView();
  }

  _applyView() {
    const clips = this.view === "clips";
    this.root.querySelector(".controls").classList.toggle("clips-view", clips);
    this.root.querySelector(".timeline").hidden = clips;
    this.root.querySelector(".clips").hidden = !clips;
    this.root.querySelector(".splitter").hidden = !clips;
    this._showClipSize();
    this._legend();
    this._unreadBar();
    this._cameraPicker();
    for (const button of this.root.querySelectorAll("[data-action^='view-']")) {
      button.classList.toggle("active", button.dataset.action === `view-${this.view}`);
    }
    if (clips) {
      this._renderClips(true);
      // The clip playing is shown at once, not after the list was left alone for FOLLOW_RESUME.
      this._markClip(this.player.position ?? this.timeline.playhead, true);
      this._loadOthers();
    }
  }

  // What the clip list leaves out (#135, #138): clips with nothing but detections switched off in
  // the legend, and with "unread" on those with nothing unread. Continuous recordings stay with
  // the legend: they are there without any detection too.
  _clipWanted(clip) {
    const events = this._dataOf(clip).events.filter((ev) => ev.start < clip.end && ev.end >= clip.start);
    const shown = events.filter((ev) => !this.hiddenEvents.has(ev.kind));
    if (events.length && !shown.length && clip.kind !== "continuous") return false;
    return !this._unreadOnly || shown.some((ev) => !ev.read || this._readSince.has(`${ev.entity_id}|${ev.iso}`));
  }

  // The clips of one camera, as the list shows them.
  _clipsOfCamera({ camera, source, data }) {
    if (!source) return [];
    // Recorders mark event recordings just "event": the kinds of the events in a clip tell
    // what set it off (motion, intrusion, ...), the most telling first (#64).
    const eventKinds = (clip) =>
      [...new Set(data.events.filter((ev) => ev.start < clip.end && ev.end >= clip.start).map((ev) => ev.kind))].sort(
        (a, b) => eventRank(b) - eventRank(a),
      );
    const cam = cameraKey(camera);
    const base = `${cam}/${source}`;
    const shown = data.events.filter((ev) => !this.hiddenEvents.has(ev.kind));
    // The picture the device kept at the most telling detection of a clip; the file of an event
    // recording starts seconds before that, often without anything to see yet.
    const moment = (clip) => {
      if (clip.at != null) return tellingMoment(clip, shown);
      return clip.kind === "continuous" ? null : tellingMoment(clip, data.events);
    };
    const picture = (at) => `/api/${DOMAIN}/detection_picture/${base}/${Math.floor(at / 1000)}`;
    return clipListOf(data.recordings, shown)
      .map((clip) => ({ ...clip, cam, camera }))
      .filter((clip) => this._clipWanted(clip))
      .map((clip) => {
        const first = `/api/${DOMAIN}/thumbnail/${base}/${clip.token}`;
        const at = moment(clip);
        return {
          ...clip,
          base,
          key: `${base}|${clip.start}|${at ?? ""}`, // the picture a card shows
          events: eventKinds(clip),
          thumb: at != null ? picture(at) : first,
          // Without such a picture the first one of the file; for a detection in a continuous
          // recording that would show another moment.
          fallback: at != null && clip.at == null ? first : null,
        };
      });
  }

  _renderClips(force = false) {
    const box = this.root.querySelector(".clips");
    const listed = this._listedCameras();
    const several = this._alsoListed().length > 0;
    // Clips of several cameras by time; those that start together in the order of the cameras,
    // whichever of them plays.
    const rank = new Map(this.cameras.map((c, i) => [cameraKey(c), i]));
    this._clips = listed
      .flatMap((one) => this._clipsOfCamera(one))
      .sort((a, b) => a.start - b.start || (rank.get(a.cam) ?? 0) - (rank.get(b.cam) ?? 0));
    const signature = `${several}#${listed.length ? cameraKey(listed[0].camera) : ""}#${this._clips
      .map((c) => `${c.base}|${c.start}|${c.end}|${c.kind}|${c.token}|${c.thumb}|${c.events.join(",")}`)
      .join(";")}`;
    if (!force && signature === this._clipSignature) return;
    this._clipSignature = signature;
    this._activeClip = -1;
    this._clipObserver?.disconnect();
    this._clipObserver = null;
    // Pictures already asked for move to the new cards: only those of new clips are loaded (#137).
    const earlier = new Map();
    for (const img of box.querySelectorAll("img")) if (img.clip) earlier.set(img.clip.key, img);
    const first = !box.childElementCount;
    const scrolled = box.scrollTop;
    box.innerHTML = this._clips
      .map((clip, index) => {
        const time = `${clock(new Date(clip.start))} - ${clock(new Date(clip.end))}`;
        const kind = clip.events.length ? clip.events.map((k) => this.t.event(k)).join(", ") : this.t.recording(clip.kind);
        const label = clip.events.length
          ? `<span class="clip-events">${clip.events
              .map((k) => `<span style="--c:${EVENT_COLORS[k] || "var(--hb-accent)"}">${symbolIcon(k)}</span>`)
              .join("")}</span>${kind}`
          : kind;
        return `<div class="clip-item"><button class="clip-card" data-action="clip" data-index="${index}" style="--c:${KIND_COLORS[clip.kind] || KIND_COLORS.other}" aria-label="${time} ${kind}">
          <span class="thumb"><img alt="" data-index="${index}"><span class="none">${this.t.ui("no_picture")}</span></span>
          <span class="clip-time">${time}</span><span class="clip-camera"></span><span class="clip-kind${clip.events.length ? " with-events" : ""}">${label}</span>
        </button><button class="icon-button expand" data-action="preview" data-index="${index}" title="${this.t.ui("preview")}" aria-label="${this.t.ui("preview")} ${time}">${ICONS.expand}</button><button class="icon-button mark" data-action="clip-read" data-index="${index}"></button></div>`;
      })
      .join("");
    if (several) {
      // Names come from the user: never through innerHTML.
      box.querySelectorAll(".clip-card").forEach((card, index) => {
        const { name } = this._clips[index].camera;
        card.querySelector(".clip-camera").textContent = name;
        card.setAttribute("aria-label", `${name} ${card.getAttribute("aria-label")}`);
      });
    }
    this._clipDots();
    const images = [...box.querySelectorAll("img")].filter((img) => {
      const clip = this._clips[Number(img.dataset.index)];
      const old = earlier.get(clip.key);
      // A picture that was missing is asked for again once the clip has grown.
      if (!old || (old.failed && old.clip.end !== clip.end)) return true;
      old.dataset.index = img.dataset.index;
      img.replaceWith(old);
      old.closest(".clip-card").classList.toggle("failed", Boolean(old.failed));
      return false;
    });
    box.scrollTop = scrolled;
    // Before the pictures are watched: a new list goes to the clip playing first, and loads those
    // around it instead of all on the way there.
    if (this.view === "clips") this._markClip(this.player.position ?? this.timeline.playhead, first);
    if (typeof IntersectionObserver === "function") {
      this._clipObserver = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            this._clipObserver.unobserve(entry.target);
            this._loadCard(entry.target);
          }
        },
        { root: box, rootMargin: "160px" },
      );
      for (const img of images) this._clipObserver.observe(img);
    } else {
      for (const img of images) this._loadCard(img);
    }
  }

  // Clips with events not read yet get a dot, like those events on the timeline (#70).
  _clipDots() {
    const box = this.root.querySelector(".clips");
    this._clips.forEach((clip, index) => {
      const mark = box.querySelector(`.mark[data-index="${index}"]`);
      if (!mark) return;
      const events = this._eventsOf(clip);
      const unread = events.some((ev) => !ev.read);
      mark.parentElement.classList.toggle("has-state", events.length > 0);
      mark.parentElement.classList.toggle("has-unread", unread);
      mark.title = this.t.ui(unread ? "mark_read" : "mark_unread");
      mark.setAttribute("aria-label", mark.title);
    });
  }

  _loadCard(img) {
    const clip = this._clips[Number(img.dataset.index)];
    if (!clip) return;
    this._loadPicture(img, clip, () => this._shapePicture(img), () => {
      img.failed = true;
      // Looked up now: the picture may have moved to a new card meanwhile.
      img.closest(".clip-card")?.classList.add("failed");
    });
  }

  // The signed address of a picture: requests of pictures carry no login header.
  _signPicture(path) {
    const now = Date.now();
    const known = this._signed.get(path);
    if (known && now - known.at < SIGNED_FOR) return known.address;
    const address = this.hass.callWS({ type: "auth/sign_path", path, expires: 3600 }).then((signed) => signed.path);
    const entry = { at: now, address };
    for (const [old, { at }] of this._signed) if (now - at >= SIGNED_FOR) this._signed.delete(old);
    this._signed.set(path, entry);
    address.catch(() => {
      if (this._signed.get(path) === entry) this._signed.delete(path);
    });
    return address;
  }

  // Loads the picture of a clip into an image, then calls `shown`, or `failed` without one. The
  // preview uses one image for every clip: what comes late for an earlier clip is dropped.
  async _loadPicture(img, clip, shown, failed) {
    img.clip = clip;
    const load = async (path) => {
      try {
        const address = await this._signPicture(path);
        if (img.clip === clip) img.src = address;
      } catch (_err) {
        if (img.clip === clip) failed();
      }
    };
    const misses = this._pictureMisses;
    let kept = clip.fallback != null; // asking for a picture the device kept, with another to fall back on
    if (kept && misses.get(clip.base) >= PICTURE_MISSES) kept = false;
    img.onload = () => {
      shown();
      img.classList.add("loaded");
      if (kept) misses.set(clip.base, -1);
    };
    img.onerror = () => {
      if (!kept) return failed();
      kept = false;
      const count = misses.get(clip.base) ?? 0;
      if (count >= 0) misses.set(clip.base, count + 1);
      return load(clip.fallback);
    };
    await load(kept || clip.fallback == null ? clip.thumb : clip.fallback);
  }

  // The stills a recorder takes itself can be 4CIF, a wide picture squeezed into 4:3 (#133). As
  // the video does (_fit), such a picture gets the camera's shape back; it covers its 16:9 card.
  _shapePicture(img) {
    const shape = cameraShape(img.clip?.camera);
    const own = img.naturalHeight ? img.naturalWidth / img.naturalHeight : 0;
    const squeezed = shape && own && Math.abs(shape / own - 1) >= 0.05;
    img.classList.toggle("squeezed", Boolean(squeezed));
    if (!squeezed) return;
    const cover = shape / (16 / 9);
    img.style.setProperty("--w", `${100 * Math.max(1, cover)}%`);
    img.style.setProperty("--h", `${100 * Math.max(1, 1 / cover)}%`);
  }

  // ---- large picture of a clip, with the clips before and after it (#135)

  _previewDialog() {
    const dialog = this.root.querySelector(".preview");
    const img = dialog.querySelector("img");
    this._previewZoom = new DigitalZoom(dialog.querySelector(".preview-stage"), img);
    dialog.addEventListener("click", (e) => {
      const action = e.target.closest("[data-preview]")?.dataset.preview;
      if (action) this._previewAction(action);
    });
    dialog.addEventListener("keydown", (e) => {
      const action = { ArrowLeft: "prev", ArrowRight: "next" }[e.key];
      if (!action) return;
      e.preventDefault();
      this._previewAction(action);
    });
    dialog.addEventListener("close", () => {
      this._previewed = null;
      this._ahead = null;
      img.clip = null;
      img.removeAttribute("src");
    });
    this._previewSize = new ResizeObserver(() => this._fitPreview());
    this._previewSize.observe(dialog.querySelector(".preview-stage"));
  }

  _previewAction(action) {
    const clip = this._previewed;
    if (!clip) return;
    if (action === "close" || action === "play") {
      this.root.querySelector(".preview").close();
      if (action === "play") this._playClip(clip);
    } else if (action === "read") {
      this._toggleRead(clip);
      this._previewBar();
    } else {
      const other = this._previewStep(action);
      if (other) this._preview(other, action);
    }
  }

  // The clip before or after the one shown. The list may have been read again meanwhile, so it
  // goes by time and not by place in the list.
  _previewStep(direction) {
    const { cam, start: at } = this._previewed;
    const index = this._clips.findIndex((c) => c.cam === cam && c.start === at);
    if (index >= 0) return this._clips[index + (direction === "next" ? 1 : -1)] ?? null;
    if (direction === "next") return this._clips.find((c) => c.start > at) ?? null;
    return this._clips.filter((c) => c.start < at).pop() ?? null;
  }

  // The events in a clip that can be read or unread; those of the recorder have no such state.
  _eventsOf(clip) {
    return this._dataOf(clip).events.filter((ev) => !ev.recorder && ev.start < clip.end && ev.end >= clip.start);
  }

  // Shows a clip's picture large. Its events are read then: they have been looked at.
  _preview(clip, direction = "next") {
    const dialog = this.root.querySelector(".preview");
    const img = dialog.querySelector("img");
    this._previewed = clip;
    dialog.classList.remove("failed");
    img.classList.remove("loaded");
    this._previewZoom.zoomTo(VIDEO_ZOOM_MIN);
    if (!dialog.open) dialog.showModal();
    const shown = () => {
      this._fitPreview();
      // The one a press further is loaded ahead, for going through many quickly (#138).
      const following = this._previewed === clip && this._previewStep(direction);
      if (!following) return;
      this._ahead = new Image();
      this._loadPicture(this._ahead, following, () => {}, () => {});
    };
    this._loadPicture(img, clip, shown, () => dialog.classList.add("failed"));
    const unread = this._eventsOf(clip).filter((ev) => !ev.read);
    if (unread.length) this._markRead(unread, true, clip.camera);
    this._previewBar();
  }

  _previewBar() {
    const clip = this._previewed;
    const dialog = this.root.querySelector(".preview");
    const t = this.t.ui;
    const kinds = clip.events.length ? clip.events.map((k) => this.t.event(k)).join(", ") : this.t.recording(clip.kind);
    dialog.querySelector(".none").textContent = t("no_picture");
    const text = dialog.querySelector(".preview-text");
    text.textContent = `${clock(new Date(clip.start))} - ${clock(new Date(clip.end))} `;
    if (this._alsoListed().length) text.prepend(`${clip.camera.name} · `);
    text.append(Object.assign(document.createElement("span"), { textContent: kinds }));
    const labels = { prev: "previous_event", play: "play", next: "next_event", close: "close" };
    for (const [action, key] of Object.entries(labels)) {
      const button = dialog.querySelector(`[data-preview="${action}"]`);
      button.title = t(key);
      button.setAttribute("aria-label", t(key));
      if (action === "play" || action === "close") continue;
      const last = !this._previewStep(action);
      // A disabled button takes the focus with it, and the arrow keys would stop working.
      if (last && button.matches(":focus")) dialog.querySelector('[data-preview="play"]').focus();
      button.disabled = last;
    }
    const events = this._eventsOf(clip);
    const read = dialog.querySelector(".preview-read");
    read.hidden = !events.length;
    // A switch named "Unread", to fit on a phone; its hint says what a press does.
    const unread = events.some((ev) => !ev.read);
    read.textContent = t("unread");
    read.title = t(unread ? "mark_read" : "mark_unread");
    read.setAttribute("aria-pressed", String(unread));
  }

  // The picture as large as fits, in the camera's shape (see _shapePicture).
  _fitPreview() {
    const img = this.root.querySelector(".preview img");
    if (!img.naturalHeight) return;
    const own = img.naturalWidth / img.naturalHeight;
    const camera = cameraShape(this._previewed?.camera);
    const shape = camera && Math.abs(camera / own - 1) >= 0.05 ? camera : own;
    const stage = img.parentElement;
    const width = Math.min(stage.clientWidth, stage.clientHeight * shape);
    img.style.width = `${width}px`;
    img.style.height = `${width / shape}px`;
    this._previewZoom.zoomTo(this._previewZoom.view.scale);
  }

  // In the clip list the clip of a detection goes on to the next clip once it has played to its
  // end, over the continuous recording between them in which nothing was detected (#133). Only
  // when the video plays across the end: a jump past it stays where it went.
  _nextDetection(position) {
    const last = this._clipPosition;
    this._clipPosition = position;
    if (position == null || last == null || this.mode !== "playback" || this.video.paused || this._target) return;
    if (position < last || position - last > 2000) return;
    const own = cameraKey(this.camera);
    const several = this._alsoListed().length > 0;
    const ended = this._clips.find((c) => c.cam === own && (c.at != null || several) && last < c.end && position >= c.end);
    if (!ended) return;
    if (several) {
      // By the order of the list; a clip of this camera that has begun already plays on.
      const following = this._clips[this._clips.indexOf(ended) + 1];
      if (following && (following.cam !== own || following.start > position + 1000)) this._playClip(following);
      return;
    }
    const next = this._clips.find((c) => c.start >= ended.end);
    if (next && next.start > position + 1000) this.seek(new Date(next.start));
  }

  // Highlights the clip the playhead is in.
  _markClip(position, force = false) {
    const own = this.camera && cameraKey(this.camera);
    const index = position == null ? -1 : this._clips.findIndex((c) => c.cam === own && c.start <= position && position < c.end);
    const box = this.root.querySelector(".clips");
    if (index !== this._activeClip || force) {
      this._activeClip = index;
      box.querySelector(".clip-card.active")?.classList.remove("active");
      box.querySelector(`.clip-card[data-index="${index}"]`)?.classList.add("active");
    }
    // The list follows the clip playing, at once when the view is opened, else after the user
    // has left it alone for FOLLOW_RESUME.
    this._followClip(box, force);
  }

  // The list scrolls to show the whole picture of the clip playing, unless the user scrolled it
  // by hand less than FOLLOW_RESUME ago: then it waits, as the timeline does, and catches up
  // once the list was left alone for that long.
  _followClip(box, force = false) {
    const card = box.querySelector(".clip-card.active");
    if (!card || box.hidden) return;
    if (!force && performance.now() - (this._clipsTouched || 0) < FOLLOW_RESUME) return;
    const outer = box.getBoundingClientRect();
    const inner = card.getBoundingClientRect();
    // Scrolling smoothly over a long list would load every picture on the way (#137).
    const behavior = force ? "instant" : "smooth";
    if (inner.top < outer.top) box.scrollTo({ top: box.scrollTop + inner.top - outer.top - 4, behavior });
    else if (inner.bottom > outer.bottom) box.scrollTo({ top: box.scrollTop + inner.bottom - outer.bottom + 4, behavior });
  }

  _hint() {
    const hint = this.root.querySelector(".hint");
    let text = "";
    if (this.camera && !this.camera.sources.length) text = "";
    else if (this.loading) text = this.t.ui("loading");
    else if (this.camera && !this._listedCameras().some((l) => l.data.recordings.length)) text = this.t.ui("no_recordings");
    else if (this.mode === "playback" && this.player.level === "original" && !this.player.playsOriginal(this.camera))
      text = this.t.ui("hevc_hint");
    hint.textContent = text;
    hint.hidden = !text;
  }

  async goLive() {
    this.mode = "live";
    this._target = null;
    this._qualityOptions();
    this.clearMessage();
    if (isoDay(this.day) !== isoDay(new Date())) this.setDay(new Date());
    await this._withBadges(this.player.live(this.camera, this.quality));
    this.update();
  }

  async seek(date) {
    if (!this.camera || !this.camera.sources.length) return;
    if (date.getTime() > Date.now()) return this.goLive();
    // A chosen moment brings the view back to the playhead.
    this.timeline.followPlayhead = true;
    this._brokeOff = null;
    this._readUpTo = null;
    // A moment without a recording (a gap, or an event the recorder kept no video of) goes on
    // to the next recording of the day, as the clips of the day show it. After the last one the
    // device is asked as before.
    const requested = date.getTime();
    let time = requested;
    const dayStart = this.day.getTime();
    if (time >= dayStart && time < dayStart + DAY && !this._recordingAt(time)) {
      const next = [...this.data.recordings].sort((a, b) => a.start - b.start).find((r) => r.start > time);
      if (next) time = next.start;
    }
    const wasLive = this.mode === "live";
    // Until the video shows the chosen moment, the playhead stays there: the player still
    // reports live time or the previous session meanwhile. This has to be set before the live
    // picture is stopped: until then the live time moved the view to now.
    const target = { time, done: false };
    this._target = target;
    this.timeline.playhead = time;
    // A moment out of sight is shown at once, so the view moves once and not twice.
    const view = this.timeline;
    if (view.span < DAY && (time < view.viewStart || time > view.viewStart + view.span * 0.9)) view.center(time);
    view.draw();
    this.mode = "playback";
    this.root.querySelector(".ptz").hidden = true; // a recording cannot be moved
    if (wasLive) {
      await this.player.stop();
      this._qualityOptions();
    }
    this.clearMessage();
    try {
      if (wasLive || !this.player.session) await this._withBadges(this.player.play(this.camera, this.source, target.time, this.quality));
      else await this._withBadges(this.player.seek(target.time));
    } finally {
      target.done = true;
    }
    // The events at the moment played from are read once the video plays them (_playedThrough),
    // not when the jump is made. A moment without recording has no video to wait for.
    if (requested !== target.time) this._opened(requested);
    this.update();
  }

  setQuality(quality) {
    this.quality = quality;
    if (!this.camera) return;
    if (this.mode === "live") this._withBadges(this.player.live(this.camera, quality));
    else this._withBadges(this.player.play(this.camera, this.source, this.player.position ?? Date.now(), quality));
  }

  // The video stopped on something it cannot decode (see Player.decodeProblem). The clip starts
  // again past the damaged part: DECODE_SKIPS[0] after the stop; if it stops again within 30 s,
  // the next, longer skip. After the last skip, or near the end of the recording, the rest of it
  // is given up and the next recording plays. The last picture stays on screen meanwhile (see
  // Player._freeze).
  onDecodeError(error) {
    if (this.mode !== "playback" || !this.player.session || this.player.starting != null) return;
    const position = this.player.position;
    if (position == null) return;
    this.player._stuck = null;
    const session = this.player.session;
    // Given up on this recording already: the stopped video stays as it is (no next recording).
    if (this._decodeGaveUp === session.session_id) return;
    // Not damaged: the browser does not play this picture size at all. Skipping would not help.
    if (this.player.refused()) {
      console.info("[hikvision-bridge] the browser does not play this H.265 recording", this.camera.resolution || "", this.player._refusal.message || "");
      this._decodeFail = null;
      if (this.quality === "auto") {
        this.player.play(this.camera, this.source, position, this.quality, position, true);
      } else {
        this._decodeGaveUp = session.session_id;
        this.showMessage(this.t.ui("hevc_hint"));
      }
      return;
    }
    const now = Date.now();
    const last = this._decodeFail;
    const level = last && last.camera === this.camera && now - last.time < 30e3 ? last.level + 1 : 0;
    const step = DECODE_SKIPS[level];
    const target = step == null ? null : position + step;
    console.info(
      "[hikvision-bridge] playback stopped on something it cannot decode",
      JSON.stringify({
        at: new Date(position).toISOString(),
        time: Number(this.video.currentTime.toFixed(2)),
        error: error ? `${error.code} ${error.message || ""}`.trim() : "stuck with picture buffered ahead",
        step: level + 1,
        then: target == null || target >= session.end - 500 ? "give up" : `restart at ${new Date(target).toISOString()}`,
      }),
    );
    const notice = (text) => {
      this.showMessage(text);
      setTimeout(() => {
        if (this._message === text) this.clearMessage();
      }, 4000);
    };
    if (target == null || target >= session.end - 500) {
      // Nothing playable left in this recording: on to the next one.
      this._decodeFail = null;
      this._decodeGaveUp = session.session_id;
      notice(this.t.ui("decode_failed"));
      this._brokeOff = position;
      this.onEnded();
      return;
    }
    this._decodeFail = { time: now, level, camera: this.camera, target };
    this._brokeOff = null;
    notice(this.t.ui("decode_skipped"));
    this.player.play(this.camera, this.source, target, this.quality, target);
  }

  onEnded() {
    // End of a stretch of recordings: continue with the next one.
    if (this.mode !== "playback" || !this.player.session) return;
    // The old video may end while a seek starts a new session; the seek wins.
    if (this.player.starting != null) return;
    // A session ends early when the device broke off the download: carry on from there.
    // A new session starts at the key frame before that point, so a file whose end the device
    // never sends ended at the same spot again and again, jumping back a few seconds each time.
    // If the last restart got no further, the rest of that file is skipped.
    const position = this.player.position;
    const last = this._brokeOff;
    const stuck = last != null && position != null && position < last + 2000;
    // What the video held when it ended, for reports of clips that stop early (#91).
    const video = this.video;
    const ranges = [];
    for (let i = 0; i < video.buffered.length; i += 1) ranges.push(`${video.buffered.start(i).toFixed(1)}-${video.buffered.end(i).toFixed(1)}`);
    const ended = {
      at: position != null ? new Date(position).toISOString() : null,
      time: Number(video.currentTime.toFixed(1)),
      base: this.player.base,
      buffered: ranges.join(" ").slice(0, 200),
      stuck,
    };
    const session = this.player.session;
    // Also in Home Assistant's debug log, next to how the file was read.
    const report = (then) => {
      console.info(
        "[hikvision-bridge] recording ended",
        JSON.stringify({ ...ended, session: [new Date(session.start).toISOString(), new Date(session.end).toISOString()], then }),
      );
      this.hass.callWS({ type: `${DOMAIN}/playback/ended`, session_id: session.session_id, ...ended, then }).catch(() => {});
    };
    if (position != null && position < this.player.session.end - 5000 && !stuck) {
      report("resume");
      this._brokeOff = position;
      this.player.play(this.camera, this.source, position, this.quality, position);
      return;
    }
    this._brokeOff = null;
    if (this.view === "clips" && this._alsoListed().length) {
      // The next clip of the list, which may be one of another camera.
      const until = position ?? session.end;
      const own = cameraKey(this.camera);
      const at = this._clips.filter((c) => c.cam === own && c.start <= until && until <= c.end + 2000).pop();
      const following = at ? this._clips[this._clips.indexOf(at) + 1] : this._clips.find((c) => c.start > until);
      report(following ? "next" : "none");
      if (following) this._playClip(following);
      return;
    }
    const from = stuck ? position : this.player.session.end;
    const current = this._recordingAt(stuck ? position : this.player.session.end - 1000);
    // Recordings of back-to-back events overlap (pre-record time): the next one may start
    // before this one ends. It plays on from where this one stopped (#86).
    // The clip list goes on to the next clip it shows, past those its filter leaves out.
    const listed = (r) => this.view !== "clips" || r.kind === "continuous" || this._clips.some((c) => c.start < r.end && c.end > r.start);
    const next = [...this.data.recordings]
      .sort((a, b) => a.start - b.start)
      .find((r) => r !== current && r.end > from + 1000 && (!current || r.start > current.start) && listed(r));
    report(next ? "next" : "none");
    if (!next) return;
    // Events in the gap before the next recording have no video to watch: they count as seen.
    const skipped = this.data.events.filter(
      (ev) => !ev.read && ev.end >= from && ev.start < next.start && !this.data.recordings.some((r) => r.start < ev.end && r.end > ev.start),
    );
    if (skipped.length) this._markRead(skipped);
    if (next.start >= from - 1000) this.player.play(this.camera, this.source, next.start, this.quality);
    else this.player.play(this.camera, this.source, from, this.quality, from);
  }

  /*
   * Click on an event badge: an event in another recording file plays that file from its start,
   * so the moments recorded before the event are seen too. Inside the file playing now, the
   * jump goes to the event itself.
   */
  _jumpTo(ev, position) {
    const clip = this._recordingAt(ev.start);
    const current = this._recordingAt(position);
    // Long files (continuous recording) would start far before the event: those go to the event.
    if (!clip || clip === current || clip.start >= ev.start || ev.start - clip.start > EVENT_LEAD_MAX) {
      this.seek(new Date(ev.start));
      return;
    }
    this.seek(new Date(clip.start));
  }

  /*
   * Where previous/next go from a moment (timeline view). The stops are the starts of the clips
   * and the starts of the events that have video, in time order: clip 1, its events, clip 2, its
   * events, and so on. Next goes to the first stop more than 1 s ahead, previous to the last
   * stop at least 2 s behind: pressed again within 2 s of a stop, previous goes on to the stop
   * before it, not back to the one that just started. In live view the playhead is now.
   * An event the recorder kept no video of starts outside every recording and is no stop (a jump
   * to it would land on the next recording, where the player already is). Returns a time (ms),
   * or null when there is nowhere to go.
   */
  _stepTarget(direction, position) {
    const stops = clipsOf(this.data.recordings).map((c) => c.start);
    for (const ev of this._shownEvents()) if (this._recordingAt(ev.start)) stops.push(ev.start);
    stops.sort((a, b) => a - b);
    if (direction === "next") return stops.find((t) => t > position + 1000) ?? null;
    return [...stops].reverse().find((t) => t <= position - 2000) ?? null;
  }

  _click(e) {
    const action = e.target.closest("[data-action]")?.dataset.action;
    if (!action) return;
    // A jump still under way (the video has not started at the new moment yet) counts as the
    // playhead: previous/next work before the video plays, and quick presses go on from where the
    // jump lands, not from the old video or from the same stop again.
    const position = this._target?.time ?? this.player.position ?? Date.now();
    switch (action) {
      case "toggle":
        if (this.video.paused) this.player.resume();
        else this.video.pause();
        break;
      case "sound":
        if (this.hasAudio === false) break;
        this.sound = this.video.muted;
        this.video.muted = !this.sound;
        if (this.video.paused) this.player.resume();
        break;
      case "back":
        this.seek(new Date(position - 10e3));
        break;
      case "forward":
        this.seek(new Date(position + 10e3));
        break;
      case "prev": {
        if (this.view === "clips" && this._alsoListed().length) {
          const before = this._clipStep("prev", position);
          if (before) this._playClip(before);
          break;
        }
        if (this.view === "clips") {
          // In the clip list the buttons go by clip: a clip played more than 2 s starts over first.
          const prevClip = [...this._clips].sort((a, b) => b.start - a.start).find((c) => c.start < position - 2000);
          if (prevClip) this.seek(new Date(prevClip.start));
          break;
        }
        const previous = this._stepTarget("prev", position);
        if (previous != null) this.seek(new Date(previous));
        break;
      }
      case "next": {
        if (this.view === "clips" && this._alsoListed().length) {
          const after = this._clipStep("next", position);
          if (after) this._playClip(after);
          break;
        }
        if (this.view === "clips") {
          const nextClip = [...this._clips].sort((a, b) => a.start - b.start).find((c) => c.start > position + 1000);
          if (nextClip) this.seek(new Date(nextClip.start));
          break;
        }
        const following = this._stepTarget("next", position);
        if (following != null) this.seek(new Date(following));
        break;
      }
      case "view-timeline":
      case "view-clips":
        this._setView(action.slice("view-".length));
        break;
      case "clip": {
        const clip = this._clips[Number(e.target.closest("[data-action]").dataset.index)];
        if (clip) this._playClip(clip);
        break;
      }
      case "preview": {
        const clip = this._clips[Number(e.target.closest("[data-action]").dataset.index)];
        if (clip) this._preview(clip);
        break;
      }
      case "live":
        this.goLive();
        break;
      case "download":
        this._download(position);
        break;
      case "fullscreen": {
        const stage = this.root.querySelector(".stage");
        if (document.fullscreenElement) document.exitFullscreen();
        else if (stage.requestFullscreen) stage.requestFullscreen();
        else if (this.video.webkitEnterFullscreen) this.video.webkitEnterFullscreen();
        break;
      }
      case "day-prev":
        this.setDay(new Date(this.day.getTime() - DAY / 2));
        break;
      case "day-next":
        if (this.day.getTime() + DAY <= Date.now()) this.setDay(new Date(this.day.getTime() + DAY * 1.5));
        break;
      case "today":
        this.setDay(new Date());
        break;
      case "calendar":
        this.calendar.toggle();
        break;
      case "clip-read": {
        const clip = this._clips[Number(e.target.closest("[data-action]").dataset.index)];
        if (clip) this._toggleRead(clip);
        break;
      }
      case "unread-only":
        this._toggleUnreadOnly();
        break;
      case "mark-all-read":
        this._markAll();
        break;
      case "zoom-in":
        this._zoomView(1);
        break;
      case "zoom-out":
        this._zoomView(-1);
        break;
      default:
    }
  }

  async _download(position) {
    const recording =
      this.data.recordings.find((r) => r.start <= position && r.end > position) ||
      this.data.recordings.find((r) => r.start > position);
    if (!recording || !this.camera) return;
    // Compatible playback means the browser lacks the codec: download as H.264 then too. A picture
    // only too large for the graphics card keeps its full size: other players show the file.
    const large = this.quality === "auto" && this.player.canHevc;
    const format = this.player.level === "compatible" && !large ? "h264" : "mp4";
    const path = `/api/${DOMAIN}/recording/${this.camera.entry_id}/${this.camera.channel_id}/${this.source}/${format}/${recording.token}?download=1`;
    const signed = await this.hass.callWS({ type: "auth/sign_path", path, expires: 3600 });
    const link = document.createElement("a");
    link.href = signed.path;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  // ---- state shown

  busy(on) {
    this._busy = on;
    this._overlay();
  }

  showError(code) {
    this._busy = false;
    this._error = this.t.ui(code);
    this._overlay();
  }

  showMessage(text) {
    this._error = null;
    this._message = text;
    this._overlay();
  }

  clearMessage() {
    this._error = null;
    this._message = null;
    this._overlay();
  }

  _overlay() {
    const overlay = this.root.querySelector(".overlay");
    const text = this._error || this._message;
    if (text) {
      // Messages can carry card config values, so they never go through innerHTML.
      const box = document.createElement("div");
      box.className = this._error ? "message error" : "message";
      box.textContent = text;
      overlay.replaceChildren(box);
    } else if (this._busy) overlay.innerHTML = `<div class="spinner"></div>`;
    else overlay.replaceChildren();
  }

  update() {
    this._dayButtons();
    const live = this.mode === "live";
    const t = this.t.ui;
    this.root.querySelector(".live-button").classList.toggle("active", live);
    // PTZ moves only make sense on the live picture.
    const ptz = this.root.querySelector(".ptz");
    ptz.hidden = !live || !ptz.childElementCount;
    const toggle =this.root.querySelector('[data-action="toggle"]');
    toggle.innerHTML = this.video.paused ? ICONS.play : ICONS.pause;
    toggle.title = t(this.video.paused ? "play" : "pause");
    const recorded = Boolean(this.camera && this.camera.sources.length);
    for (const action of ["prev", "back", "next", "download"]) {
      this.root.querySelector(`[data-action="${action}"]`).disabled = !recorded;
    }
    this.root.querySelector('[data-action="forward"]').disabled = !recorded || live;
    const speed = this.root.querySelector(".speed");
    speed.hidden = live || !recorded;
    speed.value = String(this.player.speed);
    const badges = [];
    if (live) badges.push(`<span class="badge live">${t("live")}</span>`);
    if (this.player.level) {
      const level = t(this.player.level === "low" ? "low" : this.player.level);
      badges.push(`<span class="badge">${this.quality === "auto" ? `${t("auto")} · ` : ""}${level}</span>`);
    }
    const badgeHtml = badges.join("");
    // While live/clip/quality is changing the badges wait, so they show once, with the new values.
    if (!this._badgeHold && badgeHtml !== this._badgeHtml) {
      this._badgeHtml = badgeHtml;
      this.root.querySelector(".badges").innerHTML = badgeHtml;
      this._flashBadges();
    }
    this._hint();
  }

  // The live/quality badges on the picture show for a moment, then fade away.
  _flashBadges() {
    const box = this.root.querySelector(".badges");
    box.classList.add("show");
    clearTimeout(this._badgeTimer);
    this._badgeTimer = setTimeout(() => box.classList.remove("show"), 3000);
  }

  // Holds the badges while `task` (a stream start) runs, then shows them once.
  async _withBadges(task) {
    const id = (this._holdId = (this._holdId || 0) + 1);
    this._badgeHold = true;
    try {
      await task;
    } finally {
      if (id === this._holdId) {
        this._badgeHold = false;
        this._badgeHtml = null;
        this.update();
      }
    }
  }

  // Seek bar of the clip playing now, with the position and length in it. A clip is the same as
  // in the clip list: recorders list one recording in several parts (one per trigger), and a
  // bar of the part alone grew in steps while the clip played. Continuous recording would join
  // into a whole day, so it keeps the bar of its file.
  _clipBar(position) {
    const bar = this.root.querySelector(".clip");
    const recording = this.mode === "playback" && position != null ? this._recordingAt(position) : null;
    const clip =
      recording && recording.kind !== "continuous"
        ? this._joinedClips().find((c) => c.start <= position && position < c.end) || recording
        : recording;
    this._clip = clip;
    bar.hidden = !clip;
    if (!clip || this._clipDrag) return;
    const range = bar.querySelector("input");
    const length = (clip.end - clip.start) / 1000;
    if (range.max !== String(length)) range.max = String(length);
    range.value = String(Math.min(length, Math.max(0, (position - clip.start) / 1000)));
    fillRange(range);
    // The place in the recording; in the clip list also the time of day of this moment (the timeline shows it at its playhead).
    bar.querySelector(".clip-at").textContent = duration(position - clip.start) + (this.view === "clips" ? ` · ${clock(new Date(position))}` : "");
    bar.querySelector(".clip-length").textContent = duration(clip.end - clip.start);
  }

  _frame() {
    this.timeline.showTime = this.mode === "playback";
    // A timeline scrolled by hand goes back to following the playhead after a while without use.
    if (!this.timeline.followPlayhead && this.timeline.span < DAY && performance.now() - this.timeline.touched > FOLLOW_RESUME) {
      this.timeline.followPlayhead = true;
    }
    if (this.view === "clips") {
      this._markClip(this.player.position ?? this.timeline.playhead);
      this._nextDetection(this.player.position);
    }
    const target = this._target;
    // Reading the position also sets the player's base, which a pending seek waits for.
    // Without this read, a seek from a timeline click never finished and the playhead stuck.
    const position = this.player.position;
    if (this.mode === "playback" && this.player.session) this.player.hopGap();
    if (this.player.decodeProblem()) this.onDecodeError(this.video.error);
    if (target && (!target.done || this.player.base == null || this.video.seeking)) {
      this.timeline.playhead = target.time;
      this.timeline.draw();
      return;
    }
    this._target = null;
    this._clipBar(position);
    if (position != null && this.camera) {
      if (this.mode === "playback" || isoDay(this.day) === isoDay(new Date())) {
        this.timeline.playhead = position;
        // Follow the playhead when zoomed in, unless the user has panned or zoomed by hand.
        if (this.timeline.span < DAY && this.timeline.followPlayhead) {
          const { viewStart, span } = this.timeline;
          if (position < viewStart || position > viewStart + span * 0.9) this.timeline.center(position);
        }
        this.timeline.draw();
      }
      // Events are read as the video plays through them, not while it still loads or is paused
      // at the moment jumped to.
      if (this.mode === "playback" && this.player.session && !this.video.paused && this.video.readyState >= 3) this._playedThrough(position);
      if (this.mode === "playback" && this.player.session && position >= this.player.session.end - 500 && !this.video.paused) {
        this.video.pause();
        this.onEnded();
      } else if (this.mode === "playback" && this.player.session && this.player.endStall(position)) {
        // The video is stuck at the end of the recording: go on as if it had ended.
        this.video.pause();
        this.onEnded();
      }
    }
  }
}

/* -------------------------------------------------------------- camera wall */

// Timeline with one lane per camera, for the wall.
class LaneTimeline extends Timeline {
  _laneAt(y) {
    const lanes = this.lanes || [];
    return lanes[Math.floor((y - LANE_TOP) / LANE_HEIGHT)] || null;
  }

  _eventsAt(y) {
    return this._laneAt(y)?.events || [];
  }

  _nameAt(y) {
    const lane = this._laneAt(y);
    return lane ? `${lane.name} · ` : "";
  }

  draw() {
    const view = this._begin();
    if (!view) return;
    const { ctx, width, x, line, muted, accent } = view;
    const lanes = this.lanes || [];
    const axisEnd = LANE_TOP + lanes.length * LANE_HEIGHT;
    this._ticks(view, LANE_TOP, axisEnd);
    lanes.forEach((lane, index) => {
      const y = LANE_TOP + index * LANE_HEIGHT + 1;
      const h = LANE_HEIGHT - 4;
      const bar = (item, color, least) => {
        const a = Math.max(0, Math.floor(x(item.start)));
        const b = Math.min(width, Math.ceil(x(item.end)));
        if (x(item.end) < 0 || a > width) return;
        ctx.fillStyle = color;
        ctx.fillRect(a, y, Math.max(least, b - a), h);
      };
      ctx.fillStyle = line;
      ctx.fillRect(0, y, width, h);
      for (const rec of joinRecordings(lane.recordings)) bar(rec, KIND_COLORS[rec.kind] || KIND_COLORS.other, 2);
      // People and vehicles on top of the other detections.
      for (const ev of [...lane.events].sort((a, b) => eventRank(a.kind) - eventRank(b.kind))) bar(ev, EVENT_COLORS[ev.kind] || accent, 3);
      if (lane.loading) {
        ctx.fillStyle = muted;
        ctx.font = "11px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(this.loadingText, width / 2, y + h - 3);
      }
    });
    this._cursor(view, axisEnd);
  }
}

/*
 * One camera of the wall. It has a player of its own; in playback it follows the clock of the
 * wall. Always without sound: the sound of several cameras at once helps nobody, and converting
 * it would cost a process per camera.
 */
class Tile {
  constructor(wall, camera) {
    this.wall = wall;
    this.camera = camera;
    this.source = camera.sources[0] || null;
    this.sound = false;
    this.hasAudio = null;
    this.slow = false; // did not keep up: the others no longer wait for it
    this._turn = 0;
    this.sought();
    this.box = document.createElement("div");
    this.box.className = "tile";
    this.box.innerHTML = `
      <video playsinline muted></video>
      <div class="overlay"></div>
      <div class="tile-bar"><span class="tile-name"></span><span class="now"></span></div>
      <button class="tile-open"></button>`;
    this.box.querySelector(".tile-name").textContent = camera.name;
    const open = this.box.querySelector(".tile-open");
    open.title = camera.name;
    open.setAttribute("aria-label", camera.name);
    open.addEventListener("click", () => wall.onOpen?.(camera, wall.moment));
    this.video = this.box.querySelector("video");
    this.video.muted = true;
    for (const type of ["loadedmetadata", "resize"]) this.video.addEventListener(type, () => this.fit());
    this.player = new Player(this);
  }

  // ---- what the player asks of its host

  get hass() {
    return this.wall.hass;
  }

  setAudio(value) {
    this.hasAudio = value;
  }

  update() {}

  onEnded() {} // seen in follow()

  onDecodeError() {} // seen in follow()

  busy(on) {
    this._busy = on;
    this._overlay();
  }

  clearError() {
    this._say(null);
  }

  showError(code) {
    if (this.wall.mode === "live") {
      this._retryAt = performance.now() + WALL_LIVE_RETRY;
      this._say(code);
    } else this._failed(code);
  }

  // ---- shown on the picture

  _say(code) {
    if (code) this._busy = false;
    this._code = code;
    this._overlay();
  }

  _overlay() {
    const wanted = this._code ? this.wall.t.ui(this._code) : this._busy ? " " : "";
    if (wanted === this._shown) return;
    this._shown = wanted;
    const box = document.createElement("div");
    box.className = this._code ? "message" : "spinner";
    box.textContent = this._code ? wanted : "";
    this.box.querySelector(".overlay").replaceChildren(...(wanted ? [box] : []));
  }

  fit() {
    fitShape(this.video, this.camera);
  }

  active(force = false) {
    showActive(this.box.querySelector(".now"), this.hass, this.camera, this.wall.t, force);
  }

  destroy() {
    this._turn += 1;
    this.player.stop();
    this.box.remove();
  }

  // ---- live

  live() {
    this._turn += 1;
    this._starting = false;
    this._retryAt = Infinity;
    this._say(null);
    // The sub stream, or the main one where there is no other. Without the sound fields the
    // player never asks for the picture with converted sound.
    this.player.live({ ...this.camera, audio: {}, audio_codec: {} }, "low");
  }

  // A live picture that failed is tried again now and then. Not without a connection to Home
  // Assistant: see HikvisionBridgePanel._thumbs.
  keepLive(now) {
    if (now >= this._retryAt && this.hass.connected !== false) this.live();
  }

  // ---- playback

  // The user chose another moment: earlier failures no longer count.
  sought() {
    this.slow = false;
    this._sought = true;
    this._tries = 0;
    this._gaveUp = false;
    this._retryAt = 0;
    this._skipTo = 0;
    this._clip = null;
  }

  _failed(code, skipTo = 0) {
    this._tries += 1;
    this._gaveUp = this._tries > WALL_TRIES || !WALL_RETRY.has(code);
    this._retryAt = performance.now() + 3000 * this._tries;
    this._startedAt = 0; // counted here already
    this._skipTo = skipTo;
    this.player.stop();
    this._say(code);
  }

  async _start(time) {
    const now = performance.now();
    // A device that ends the video right after its start is not asked again and again.
    if (!this._sought && now - (this._startedAt || 0) < 10e3) {
      this._tries += 1;
      if (this._tries > WALL_TRIES) {
        this._failed("playback_failed");
        return;
      }
    }
    this._startedAt = now;
    this._asked = time;
    this._sought = false;
    this._starting = true;
    this._say(null);
    this.busy(true);
    const turn = (this._turn += 1);
    const player = this.player;
    if (player.mode === "live") await player.stop();
    if (this.camera.codec?.includes("265") && player.canHevc) await player._askSize(this.camera);
    if (turn !== this._turn) return;
    this._starting = false;
    // Converting a recording keeps a small machine busy already; the wall never does it for several.
    if (!player.playsOriginal(this.camera)) {
      player.mode = "playback";
      this._failed("hevc_wall");
      return;
    }
    player.speed = this.wall.speed;
    await player.play(this.camera, this.source, time, "original", time);
  }

  /*
   * Brings the tile to the time of the wall. Returns where it stands:
   * "none" no recording at this time, "wait" starting or loading, "ready" shows this time,
   * "failed" cannot be played now.
   */
  follow(time, now) {
    const { player, video } = this;
    if (this._starting || player.starting != null) return "wait";
    if (this._gaveUp && this._clip && time >= this._clip.start && time < this._clip.end) return "failed";
    const session = player.mode === "playback" ? player.session : null;
    const inside = session && time >= session.start - 1500 && time < session.end - 300;
    if (!inside) {
      if (!this.source) return this._idle();
      const clips = this.wall.clipsAt(this, time);
      if (!clips) {
        this.busy(true);
        return "wait";
      }
      const clip = clips.find((c) => c.start <= time && time < c.end);
      if (!clip) return this._idle();
      if (clip.end - time < 1000) return "ready"; // too little left for a start of its own
      if (this._clip?.start !== clip.start) {
        this._tries = 0;
        this._gaveUp = false;
      }
      this._clip = clip;
    }
    if (this._gaveUp || now < this._retryAt || time < this._skipTo) return "failed";
    // The device may have nothing before a later moment than its list says: wait for that one.
    if (session && time >= this._asked && time < session.start - 1500) return "none";
    // The server keeps all video of a session: a new one from time to time frees the disk.
    const part = (at) => Math.floor(at / WALL_RENEW); // the same moments for all tiles: they wait only once
    if (!inside || (part(time) !== part(this._asked) && time - this._asked > WALL_RENEW / 2)) {
      this._start(time);
      return "wait";
    }
    if (player._refusal) {
      this._failed("hevc_wall");
      this._gaveUp = true;
      return "failed";
    }
    if (player.decodeProblem()) {
      this._failed("decode_failed", time + DECODE_SKIPS[0]);
      return "failed";
    }
    player.hopGap();
    const position = player.position;
    const nearEnd = session.end - time < 3000;
    if (video.ended) {
      if (nearEnd) return "ready";
      this._failed("playback_failed");
      return "failed";
    }
    if (position == null || player.base == null) return nearEnd ? "ready" : "wait";
    const drift = position - time;
    if (!video.seeking && Math.abs(drift) > 1000 * Math.max(1, this.wall.speed)) {
      if (!player.jump(time) && this._sought) this._start(time);
      else this.busy(!nearEnd);
      return nearEnd ? "ready" : "wait";
    }
    if (video.seeking || video.readyState < 3) return nearEnd ? "ready" : "wait";
    this._sought = false;
    if (this._busy) this.busy(false);
    if (this._code) this._say(null);
    // Small differences are made up by playing a little faster or slower.
    const trim = Math.abs(drift) < 80 ? 1 : 1 - Math.max(-0.1, Math.min(0.1, drift / 5000));
    const rate = this.wall.speed * trim;
    if (Math.abs(video.playbackRate - rate) > 0.01) video.playbackRate = rate;
    return "ready";
  }

  _idle() {
    if (this.player.session || this.player.mode === "live") {
      this.player.stop();
      this.player.mode = "playback";
    }
    this._clip = null;
    this._say("no_recording_now");
    return "none";
  }

  // The next moment after `time` with something to play, if any.
  nextStart(time) {
    const starts = (this.wall.clipsAt(this, time) || []).map((c) => c.start);
    if (this.player.session) starts.push(this.player.session.start);
    return Math.min(...starts.filter((start) => start > time));
  }

  // Plays or pauses as the wall does. A tile still loading may play on: it has to catch up.
  apply(run, state) {
    const { player, video } = this;
    if (player.mode !== "playback" || !player.session || this._starting || player.starting != null || video.ended) return;
    if (run && (state === "ready" || state === "wait")) {
      if (video.paused) player.resume();
    } else if (!video.paused && (state === "ready" || state === "none")) video.pause();
  }
}

/*
 * Several cameras side by side, as on the screens of a guard: live, or their recordings of the
 * same moment. One clock leads the playback. It waits for a camera that loads, at most
 * WALL_HOLD, and passes over times without a recording of any camera shown.
 */
class Wall {
  constructor(root, hass) {
    this.root = root;
    this.hass = hass;
    this.t = makeTranslator({});
    this.cameras = [];
    this.tiles = [];
    this.first = 0;
    this.grid = savedNumber(WALL_SIZE_KEY, (v) => WALL_SIZES.includes(v), WALL_SIZES[0]);
    this.mode = "live";
    this.playing = true;
    this.speed = 1;
    this.clock = null;
    this.day = startOfDay(new Date());
    this.hiddenEvents = savedHiddenEvents();
    this._days = new Map(); // camera key -> Map of day -> { recordings, events, clips, at, error }
    this._loading = new Map(); // day -> the tiles it is being read for
    root.innerHTML = `
      <div class="viewer wall">
        <div class="wall-stage"><div class="wall-grid"></div></div>
        <div class="controls">
          <div class="panel playback">
            <button class="icon-button" data-action="prev">${ICONS.prev}</button>
            <button class="icon-button seek" data-action="back">${ICONS.back}</button>
            <button class="icon-button" data-action="toggle">${ICONS.pause}</button>
            <button class="icon-button seek" data-action="forward">${ICONS.forward}</button>
            <button class="icon-button" data-action="next">${ICONS.next}</button>
          </div>
          <div class="panel source-bar">
            <button class="live-button" data-action="live">${ICONS.live}<span></span></button>
            <div class="date-group">
              <button class="icon-button" data-action="day-prev">${ICONS.left}</button>
              <div class="date-picker">
                <button class="date-button" data-action="calendar">${ICONS.calendar}<span class="long"></span><span class="short"></span></button>
                <div class="calendar" role="dialog"></div>
              </div>
              <button class="icon-button" data-action="day-next">${ICONS.right}</button>
            </div>
          </div>
          <div class="panel tools">
            <select class="speed" hidden></select>
            <select class="wall-size"></select>
            <button class="icon-button" data-action="fullscreen">${ICONS.fullscreen}</button>
          </div>
          <i class="brk brk1"></i><i class="grow"></i><i class="brk brk2"></i>
          <div class="day-bar">
            <button class="icon-button zoom" data-action="zoom-in">${ICONS.zoomIn}</button>
            <button class="icon-button zoom" data-action="zoom-out">${ICONS.zoomOut}</button>
            <div class="legend"></div>
            <div class="pager">
              <button class="icon-button" data-action="page-prev">${ICONS.left}</button>
              <span class="page"></span>
              <button class="icon-button" data-action="page-next">${ICONS.right}</button>
            </div>
          </div>
        </div>
        <div class="wall-lanes"><div class="lane-names"></div><div class="timeline"></div></div>
      </div>`;
    this.box = root.querySelector(".wall");
    this.timeline = new LaneTimeline(root.querySelector(".timeline"), (date) => this.seek(date.getTime()));
    this.timeline.setDay(this.day);
    this.calendar = new Calendar(root.querySelector(".date-button"), root.querySelector(".calendar"), (day) => this.setDay(day));
    this.calendar.days = (year, month) => this._recordedDays(year, month);
    root.querySelector(".controls").addEventListener("click", (e) => this._click(e));
    root.querySelector(".speed").addEventListener("change", (e) => this._setSpeed(Number(e.target.value)));
    root.querySelector(".wall-size").addEventListener("change", (e) => {
      this.grid = Number(e.target.value);
      rememberNumber(WALL_SIZE_KEY, this.grid);
      this._page();
    });
    root.querySelector('[data-action="fullscreen"]').hidden = !this.box.requestFullscreen;
    this._size = new ResizeObserver(() => this.tiles.forEach((tile) => tile.fit()));
    this._size.observe(root.querySelector(".wall-grid"));
    this._last = performance.now();
    this._timer = setInterval(() => this._tick(), 250);
    this._refresh = setInterval(() => this._load(startOfDay(new Date()).getTime(), true), 60e3);
    this._label();
    loadTexts(hass).then((resources) => {
      this.t = makeTranslator(resources);
      this._label();
      this.tiles.forEach((tile) => {
        tile._overlay();
        tile.active(true);
      });
    });
  }

  destroy() {
    this._gone = true;
    clearInterval(this._timer);
    clearInterval(this._refresh);
    this._size.disconnect();
    this.timeline.destroy();
    this.calendar.close();
    for (const tile of this.tiles) tile.destroy();
    this.tiles = [];
  }

  setHass(hass) {
    this.hass = hass;
    this.tiles.forEach((tile) => tile.active());
  }

  // The recorded time shown (ms), or null while live: a camera opened from here goes on there.
  get moment() {
    return this.mode === "playback" ? this.clock : null;
  }

  // The recorder plays only so many recordings at once, and so does the browser.
  get size() {
    return this.mode === "playback" ? Math.min(this.grid, WALL_PLAYBACK_MAX) : this.grid;
  }

  // The cameras to show. `camera` is on the page shown first, `time` starts the playback there.
  show(cameras, camera = null, time = null) {
    this.cameras = cameras;
    if (camera) this.first = Math.max(0, cameras.indexOf(camera));
    if (time != null) this.seek(time);
    else this._page();
  }

  // ---- cameras on screen

  _page(step = 0) {
    const { size, cameras } = this;
    const last = Math.max(0, cameras.length - 1);
    const at = Math.max(0, Math.min(last, this.first + step * size));
    this.first = Math.floor(at / size) * size;
    const shown = cameras.slice(this.first, this.first + size);
    const kept = new Map(this.tiles.map((tile) => [cameraKey(tile.camera), tile]));
    const tiles = shown.map((camera) => {
      const tile = kept.get(cameraKey(camera));
      kept.delete(cameraKey(camera));
      return tile || new Tile(this, camera);
    });
    for (const tile of kept.values()) tile.destroy();
    const grid = this.root.querySelector(".wall-grid");
    // Tiles that stay are not moved: a video taken out of the page stops.
    tiles.forEach((tile, i) => {
      if (grid.children[i] !== tile.box) grid.insertBefore(tile.box, grid.children[i] || null);
    });
    const added = tiles.filter((tile) => !this.tiles.includes(tile));
    this.tiles = tiles;
    const columns = Math.ceil(Math.sqrt(tiles.length)) || 1;
    grid.parentElement.style.setProperty("--cols", columns);
    grid.parentElement.style.setProperty("--rows", Math.ceil(tiles.length / columns) || 1);
    for (const tile of added) {
      tile.active(true);
      if (this.mode === "live") tile.live();
    }
    this._load(this.day.getTime());
    this._lanes();
    this._update();
  }

  // ---- recordings of the day

  _entry(tile, day) {
    return this._days.get(cameraKey(tile.camera))?.get(day);
  }

  // Reads a day of the cameras shown, one after the other: they are often on the same recorder.
  async _load(day, again = false) {
    const tiles = this.tiles;
    if (this._loading.get(day) === tiles) return;
    this._loading.set(day, tiles);
    for (const tile of tiles) {
      const known = this._entry(tile, day);
      if (!tile.source || (known && !known.error && !again)) continue;
      const data = await readDay(this.hass, tile.camera, tile.source, new Date(day)).catch(() => null);
      if (this._gone || this.tiles !== tiles) return;
      // A camera that does not answer keeps what it has.
      if ((!data || data.error) && known) continue;
      const key = cameraKey(tile.camera);
      if (!this._days.has(key)) this._days.set(key, new Map());
      const recordings = data?.recordings || [];
      this._days.get(key).set(day, { recordings, events: data?.events || [], clips: clipsOf(recordings), at: Date.now(), error: !data || Boolean(data.error) });
      this._lanes();
    }
    if (this._loading.get(day) === tiles) this._loading.delete(day);
  }

  // The recordings of a tile on the day of `time`; null while they are read.
  clipsAt(tile, time) {
    const day = startOfDay(new Date(time)).getTime();
    const entry = this._entry(tile, day);
    if (!entry) {
      this._load(day);
      return null;
    }
    // A recording still going on is longer than when the day was read.
    return entry.clips.map((c) => (c.end >= entry.at - 15e3 ? { ...c, end: Math.max(c.end, Date.now()) } : c));
  }

  _lanes() {
    const day = this.day.getTime();
    this.timeline.loadingText = this.t.ui("loading");
    this.timeline.lanes = this.tiles.map((tile) => {
      const entry = this._entry(tile, day);
      return {
        name: tile.camera.name,
        recordings: entry?.recordings || [],
        events: (entry?.events || []).filter((ev) => !this.hiddenEvents.has(ev.kind)),
        loading: !entry && Boolean(tile.source),
      };
    });
    this.root.querySelector(".wall-lanes").style.setProperty("--lanes", this.tiles.length);
    this.root.querySelector(".lane-names").replaceChildren(
      ...this.tiles.map((tile) => {
        const name = document.createElement("span");
        name.textContent = name.title = tile.camera.name;
        return name;
      }),
    );
    const entries = this.tiles.map((tile) => this._entry(tile, day)).filter(Boolean);
    this.root.querySelector(".legend").innerHTML = legendHtml(
      new Set(entries.flatMap((e) => e.recordings.map((r) => r.kind))),
      new Set(entries.flatMap((e) => e.events.map((ev) => ev.kind))),
      this.hiddenEvents,
      this.t,
    );
    this.timeline.draw();
  }

  // Days on which any of the cameras shown recorded.
  async _recordedDays(year, month) {
    const found = new Set();
    let known = false;
    for (const tile of this.tiles.filter((one) => one.source)) {
      const { entry_id, channel_id } = tile.camera;
      const result = await this.hass.callWS({ type: `${DOMAIN}/days`, entry_id, channel_id, source: tile.source, year, month }).catch(() => null);
      // One camera that cannot tell: no day may be ruled out.
      if (!result?.days) return null;
      known = true;
      result.days.forEach((day) => found.add(day));
    }
    return known ? found : null;
  }

  setDay(day) {
    this.day = startOfDay(day);
    this.timeline.setDay(this.day);
    this._load(this.day.getTime());
    this._lanes();
    this._update();
  }

  // ---- clock

  goLive() {
    this.mode = "live";
    this.clock = null;
    this.timeline.playhead = null;
    this.playing = true;
    this._page();
    this.tiles.forEach((tile) => tile.live());
    this.setDay(new Date());
  }

  seek(time) {
    if (time >= Date.now()) {
      this.goLive();
      return;
    }
    if (this.mode === "live" || this._ended) this.playing = true;
    this._ended = false;
    this.mode = "playback";
    this.clock = time;
    this._held = null;
    this.timeline.followPlayhead = true;
    this._page(); // fewer cameras at once than live
    this.tiles.forEach((tile) => tile.sought());
    const day = startOfDay(new Date(time));
    if (day.getTime() !== this.day.getTime()) this.setDay(day);
    else this._load(day.getTime());
    this._update();
    this._tick();
  }

  _tick() {
    const now = performance.now();
    const passed = Math.min(now - this._last, 1000);
    this._last = now;
    if (this.mode === "live") {
      this.tiles.forEach((tile) => tile.keepLive(now));
      this.timeline.draw();
      return;
    }
    const states = this.tiles.map((tile) => tile.follow(this.clock, now));
    const waiting = this.tiles.filter((tile, i) => states[i] === "wait" && !tile.slow);
    this._held = waiting.length ? (this._held ?? now) : null;
    if (this._held != null && now - this._held > WALL_HOLD && states.includes("ready")) {
      waiting.forEach((tile) => (tile.slow = true));
      this._held = null;
    }
    let run = this.playing && !document.hidden && this._held == null;
    const idle = states.every((state) => state === "none" || state === "failed");
    if (states.every((state) => state === "none")) {
      run = false;
      if (!this._pass()) return;
    } else if (idle && Date.now() - this.clock < 120e3) {
      // The device has not finished the newest minutes yet.
      this.goLive();
      return;
    }
    if (run) this.clock += passed * this.speed;
    if (this.clock >= Date.now() - 2000) {
      this.goLive();
      return;
    }
    this.tiles.forEach((tile, i) => tile.apply(run, states[i]));
    this._showTime();
  }

  // Nobody recorded at this time: on to the next recording. False when the wall went live.
  _pass() {
    const next = Math.min(...this.tiles.map((tile) => tile.nextStart(this.clock)));
    const day = startOfDay(new Date(this.clock)).getTime();
    const tomorrow = startOfDay(new Date(day + 1.5 * DAY)).getTime();
    if (Number.isFinite(next)) this.clock = next;
    else if (tomorrow > Date.now()) {
      this.goLive();
      return false;
    } else if (this.clock > tomorrow - 60e3) this.clock = tomorrow; // continuous recording over midnight
    else if (this.playing) {
      this.playing = false;
      this._ended = true; // stopped by itself: the next moment chosen plays again
      this._update();
    }
    return true;
  }

  _showTime() {
    const { timeline, clock: time } = this;
    // Playback that runs into the next day takes the timeline along.
    if (timeline.playhead != null && timeline.playhead < this.day.getTime() + DAY && startOfDay(new Date(timeline.playhead)).getTime() === this.day.getTime()) {
      const day = startOfDay(new Date(time));
      if (day > this.day) this.setDay(day);
    }
    timeline.playhead = time;
    timeline.showTime = true;
    if (!timeline.followPlayhead && performance.now() - timeline.touched > FOLLOW_RESUME) timeline.followPlayhead = true;
    const inDay = time >= timeline.dayStart && time < timeline.dayStart + DAY;
    if (inDay && timeline.span < DAY && timeline.followPlayhead && (time < timeline.viewStart || time > timeline.viewStart + timeline.span * 0.9)) timeline.center(time);
    timeline.draw();
  }

  // Starts of the recordings and detections of all cameras shown, as in Viewer._stepTarget.
  _step(direction) {
    const from = this.clock ?? Date.now();
    const day = startOfDay(new Date(from)).getTime();
    const stops = [];
    for (const tile of this.tiles) {
      const entry = this._entry(tile, day);
      if (!entry) continue;
      stops.push(...entry.clips.map((c) => c.start));
      for (const ev of entry.events) {
        if (!this.hiddenEvents.has(ev.kind) && entry.clips.some((c) => c.start <= ev.start && ev.start < c.end)) stops.push(ev.start);
      }
    }
    stops.sort((a, b) => a - b);
    const target = direction === "next" ? stops.find((s) => s > from + 1000) : stops.reverse().find((s) => s <= from - 2000);
    if (target != null) this.seek(target);
  }

  _setSpeed(speed) {
    this.speed = speed;
    this.tiles.forEach((tile) => tile.player.setSpeed(speed));
  }

  // ---- controls

  _click(e) {
    const kind = e.target.closest("[data-kind]")?.dataset.kind;
    if (kind) {
      if (!this.hiddenEvents.delete(kind)) this.hiddenEvents.add(kind);
      rememberHiddenEvents(this.hiddenEvents);
      this._lanes();
      return;
    }
    const from = this.clock ?? Date.now();
    switch (e.target.closest("[data-action]")?.dataset.action) {
      case "toggle":
        if (this.mode === "live") this.seek(Date.now() - 10e3);
        else this.playing = !this.playing;
        this._update();
        break;
      case "prev":
        this._step("prev");
        break;
      case "next":
        this._step("next");
        break;
      case "back":
        this.seek(from - 10e3);
        break;
      case "forward":
        this.seek(from + 10e3);
        break;
      case "live":
        this.goLive();
        break;
      case "day-prev":
        this.setDay(new Date(this.day.getTime() - DAY / 2));
        break;
      case "day-next":
        if (this.day.getTime() + DAY <= Date.now()) this.setDay(new Date(this.day.getTime() + DAY * 1.5));
        break;
      case "calendar":
        this.calendar.toggle();
        break;
      case "zoom-in":
        this.timeline.zoom(1);
        break;
      case "zoom-out":
        this.timeline.zoom(-1);
        break;
      case "page-prev":
        this._page(-1);
        break;
      case "page-next":
        this._page(1);
        break;
      case "fullscreen":
        if (document.fullscreenElement) document.exitFullscreen();
        else this.box.requestFullscreen();
        break;
      default:
    }
  }

  _label() {
    const t = this.t.ui;
    const titles = {
      prev: "previous_event", back: "back", forward: "forward", next: "next_event", fullscreen: "fullscreen", "day-prev": "previous_day",
      "day-next": "next_day", "zoom-in": "zoom_in", "zoom-out": "zoom_out", "page-prev": "previous_cameras", "page-next": "next_cameras", live: "live", calendar: "pick_day",
    };
    for (const [action, key] of Object.entries(titles)) {
      const button = this.root.querySelector(`[data-action="${action}"]`);
      button.title = t(key);
      button.setAttribute("aria-label", t(key));
    }
    this.root.querySelector(".live-button span").textContent = t("live");
    const speed = this.root.querySelector(".speed");
    speed.innerHTML = WALL_SPEEDS.map((s) => `<option value="${s}">${s}x</option>`).join("");
    for (const [select, key] of [[speed, "speed"], [this.root.querySelector(".wall-size"), "wall_size"]]) {
      select.title = t(key);
      select.setAttribute("aria-label", t(key));
    }
    this.calendar.t = t;
    this.calendar.language = this.hass?.language || "en";
    this.calendar.firstDay = firstWeekday(this.hass);
    this.timeline.eventName = (kind) => this.t.event(kind);
    this._lanes();
    this._update();
  }

  _update() {
    const live = this.mode === "live";
    const find = (selector) => this.root.querySelector(selector);
    const button = (action) => find(`[data-action="${action}"]`);
    button("live").classList.toggle("active", live);
    const toggle = button("toggle");
    const playing = live || this.playing;
    toggle.innerHTML = playing ? ICONS.pause : ICONS.play;
    toggle.title = this.t.ui(playing ? "pause" : "play");
    toggle.setAttribute("aria-label", toggle.title);
    const recorded = this.tiles.some((tile) => tile.source);
    for (const action of ["prev", "back", "next", "toggle"]) button(action).disabled = !recorded;
    button("forward").disabled = !recorded || live;
    button("day-next").disabled = isoDay(this.day) >= isoDay(new Date());
    const speed = find(".speed");
    speed.hidden = live;
    speed.value = String(this.speed);
    showDate(find(".date-button"), this.day, this.hass?.language || "en");
    this.calendar.selected = this.day;
    const sizes = find(".wall-size");
    sizes.innerHTML = WALL_SIZES.map((n) => `<option value="${n}"${!live && n > WALL_PLAYBACK_MAX ? " disabled" : ""}>${Math.sqrt(n)} × ${Math.sqrt(n)}</option>`).join("");
    sizes.value = String(this.size);
    sizes.hidden = this.cameras.length <= WALL_SIZES[0];
    const pages = Math.ceil(this.cameras.length / this.size);
    const page = Math.floor(this.first / this.size);
    find(".pager").hidden = pages < 2;
    find(".page").textContent = `${page + 1} / ${pages}`;
    button("page-prev").disabled = page <= 0;
    button("page-next").disabled = page >= pages - 1;
  }
}

/* -------------------------------------------------------------------- panel */

class HikvisionBridgePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.cameras = [];
    this.selected = null;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._build();
    else (this.viewer || this.wall)?.setHass(hass);
    this._thumbs();
    this._activeEvents();
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = value;
    this.toggleAttribute("narrow", Boolean(value));
  }

  // Title and title bar as set in the integration options.
  set panel(panel) {
    this._panel = panel;
    this._applyConfig();
  }

  _applyConfig() {
    const config = (this._panel && this._panel.config) || {};
    this.toggleAttribute("no-header", config.header === false);
    const title = this.shadowRoot.querySelector("header h1");
    if (title) title.textContent = config.title || "Hikvision";
  }

  connectedCallback() {
    if (this._hass && !this.viewer && !this.wall) this._build();
  }

  disconnectedCallback() {
    (this.viewer || this.wall)?.destroy();
    this.viewer = this.wall = null;
    clearInterval(this._thumbTimer);
  }

  _build() {
    this.shadowRoot.innerHTML = `
      <style>
        ${STYLE}
        :host { display: block; height: 100%; background: var(--hb-bg); }
        .layout { display: grid; grid-template-columns: 280px minmax(0, 1fr); grid-template-rows: 56px minmax(0, 1fr); height: 100vh; height: 100dvh; }
        header { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; padding: 0 12px; background: var(--app-header-background-color, var(--hb-surface)); color: var(--app-header-text-color, var(--hb-text)); border-bottom: 1px solid var(--hb-line); }
        header h1 { font-size: 20px; font-weight: 600; letter-spacing: -.01em; margin: 0 0 0 4px; }
        header .menu { display: none; }
        :host([narrow]) header .menu { display: inline-flex; }
        aside { overflow-y: auto; border-right: 1px solid var(--hb-line); background: var(--hb-surface); }
        aside h2 { font-size: 14px; margin: 14px 16px 8px; font-weight: 600; }
        .list { padding-bottom: 8px; }
        .cam { display: flex; gap: 10px; align-items: center; width: calc(100% - 16px); margin: 0 8px 2px; padding: 6px; background: none; border: 0; border-radius: 10px; cursor: pointer; text-align: left; transition: background .15s; }
        .cam:hover { background: var(--hb-tint); }
        .cam.active { background: var(--hb-mine); }
        .cam.active .name { font-weight: 600; }
        .cam .pic { position: relative; display: block; flex: none; line-height: 0; }
        .cam img, .cam .noimg { width: 96px; height: 54px; object-fit: cover; border-radius: 6px; background: #000; flex: none; }
        /* Detections going on now (#140), on the preview. */
        .cam .now { position: absolute; right: 3px; bottom: 3px; }
        .cam > span:last-child { min-width: 0; }
        .cam .name { font-size: 14px; }
        .cam .sub { font-size: 12px; color: var(--hb-muted); }
        .cam.offline { opacity: .5; }
        .cam[hidden], .device-filter[hidden] { display: none; }
        .device-filter { display: block; box-sizing: border-box; width: calc(100% - 28px); margin: 0 14px 8px; text-overflow: ellipsis; }
        select.device-filter { display: flex; }
        .cam.all .pic { display: flex; align-items: center; justify-content: center; width: 96px; height: 54px; border-radius: 6px; background: color-mix(in srgb, var(--hb-text) 8%, transparent); }
        .cam.all svg { width: 28px; height: 28px; fill: currentColor; }
        main { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
        .view { display: contents; }
        /* The camera wall: equal tiles, controls and one timeline lane per camera below. */
        .wall { background: var(--hb-surface); }
        .wall-stage { position: relative; flex: 1; min-height: 0; background: #000; }
        .wall-grid { height: 100%; display: grid; gap: 2px; grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr)); grid-template-rows: repeat(var(--rows, 2), minmax(0, 1fr)); }
        .tile { position: relative; display: flex; align-items: center; justify-content: center; min-width: 0; min-height: 0; overflow: hidden; background: #101010; }
        .tile video, .tile .freeze { width: 100%; height: 100%; object-fit: contain; display: block; }
        .tile .freeze { position: absolute; inset: 0; pointer-events: none; }
        .tile .message { font-size: 13px; padding: 6px 12px; }
        .tile .spinner { width: 28px; height: 28px; border-width: 3px; }
        /* Hikvision cameras write the date at the top left and their name at the bottom right. */
        .tile-bar { position: absolute; bottom: 6px; left: 6px; right: 6px; display: flex; align-items: center; gap: 6px; pointer-events: none; }
        .tile-name { background: rgba(0,0,0,.6); color: #fff; font-size: 12px; padding: 3px 8px; border-radius: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .tile .now { flex: none; }
        .tile-open { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0; background: none; border: 0; cursor: zoom-in; }
        .tile-open:hover { box-shadow: inset 0 0 0 2px rgba(255,255,255,.45); }
        .tile-open:focus-visible { outline: 3px solid var(--hb-accent); outline-offset: -3px; }
        .wall [hidden] { display: none !important; }
        .wall .pager { display: flex; align-items: center; gap: 2px; flex: none; margin-left: auto; font-size: 13px; font-variant-numeric: tabular-nums; white-space: nowrap; }
        .wall-lanes { display: flex; flex: none; gap: 8px; padding: 0 12px 4px; height: calc(24px + var(--lanes, 1) * 18px); background: var(--hb-surface); }
        .lane-names { flex: none; max-width: 120px; padding-top: 8px; font-size: 12px; line-height: 18px; color: var(--hb-muted); }
        .lane-names span { display: block; height: 18px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .wall .timeline { flex: 1; min-width: 0; height: auto; padding: 0; }
        @container (max-width: 860px) {
          .viewer.wall .controls .wall-size { order: 78; }
          .viewer.wall .controls .pager { order: 105; margin: 0; }
          .wall-lanes { padding: 0 8px 4px; }
          .lane-names { max-width: 76px; }
        }
        .viewer { display: flex; flex-direction: column; height: 100%; min-height: 0; }
        .stage { flex: 1; }
        .controls, .day-bar { background: var(--hb-surface); }
        .controls { border-top: 1px solid var(--hb-line); }
        .day-bar { display: flex; align-items: center; gap: 4px; padding: 0 8px; }
        .unread { font-size: 13px; color: var(--hb-muted); white-space: nowrap; font-variant-numeric: tabular-nums; margin-right: 4px; }
        .mark-read { background: none; }
        .timeline { height: 84px; background: var(--hb-surface); padding: 0 12px; }
        .clips { height: var(--hb-clips-height, 200px); max-height: max(120px, calc(100% - 260px)); flex: none; box-sizing: border-box; }
        .splitter:not([hidden]) { display: flex; align-items: center; justify-content: center; flex: none; height: 10px; background: var(--hb-surface); cursor: ns-resize; touch-action: none; }
        .splitter::before { content: ""; width: 44px; height: 4px; border-radius: 2px; background: var(--hb-line); }
        .splitter:hover::before, .splitter:focus-visible::before { background: var(--hb-accent); }
        .splitter:focus { outline: none; }
        .legend, .hint { background: var(--hb-surface); }
        .empty { padding: 24px; color: var(--hb-muted); }
        header .spacer { flex: 1; }
        .aside-head { display: flex; align-items: center; }
        .aside-head h2 { flex: 1; }
        .aside-head .layout-toggle { display: none; margin-right: 4px; }
        /* Without the title bar: the layout toggle sits by the camera list. On narrow
           screens the bar stays, it holds the button that opens the sidebar. */
        :host([no-header]:not([narrow])) header { display: none; }
        :host([no-header]:not([narrow])) .layout { grid-template-rows: minmax(0, 1fr); }
        :host([no-header]:not([narrow])) .aside-head .layout-toggle { display: inline-flex; }
        :host([no-header][cams-top]:not([narrow])) .layout { grid-template-rows: auto minmax(0, 1fr); }
        :host([no-header][cams-top]:not([narrow])) aside { display: flex; align-items: center; }
        :host([no-header][cams-top]:not([narrow])) .list { flex: 1; min-width: 0; overflow-x: auto; }
        :host([no-header][cams-top]:not([narrow])) .device-filter { flex: none; max-width: 200px; margin: 0 0 0 8px; }
        :host([no-header][cams-top]:not([narrow])) .aside-head { order: 2; position: sticky; right: 0; }
        /* Cameras above the video, in a row: chosen, or on narrow screens. */
        :host([cams-top]) .layout { grid-template-columns: minmax(0, 1fr); grid-template-rows: 56px auto minmax(0, 1fr); }
        :host([cams-top]) aside { border-right: 0; border-bottom: 1px solid var(--hb-line); overflow-x: auto; overflow-y: hidden; }
        :host([cams-top]) aside h2 { display: none; }
        /* The row of cameras scrolls on its own, so the device filter above it stays in place. */
        :host([cams-top]) .list { display: flex; overflow-x: auto; }
        :host([cams-top]) .device-filter { width: fit-content; max-width: calc(100% - 16px); margin: 8px 8px 0; }
        :host([cams-top]) .cam { flex: none; flex-direction: column; width: 112px; margin: 8px 0 8px 8px; gap: 6px; text-align: center; }
        :host([cams-top]) .cam > span:last-child { max-width: 100%; }
        :host([cams-top]) .cam .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        :host([cams-top]) .cam .sub { display: none; }
        @media (max-width: 860px) {
          .layout { grid-template-columns: minmax(0, 1fr); grid-template-rows: 48px auto minmax(0, 1fr); }
          main { overflow-y: auto; }
          header { padding: 0 4px; }
          header .layout-toggle { display: none; }
          :host([no-header]) header { display: flex; }
          :host([no-header]) .layout { grid-template-rows: 48px auto minmax(0, 1fr); }
          :host([no-header]) aside { display: block; }
          :host([no-header]) .aside-head .layout-toggle { display: none; }
          aside { border-right: 0; border-bottom: 1px solid var(--hb-line); overflow-x: auto; overflow-y: hidden; }
          aside h2 { display: none; }
          .list { display: flex; overflow-x: auto; }
          .device-filter { width: fit-content; max-width: calc(100% - 12px); margin: 6px 6px 0; }
          .cam, :host([cams-top]) .cam { flex: none; flex-direction: column; width: 96px; margin: 4px 0 4px 4px; gap: 4px; text-align: center; }
          .cam > span:last-child { max-width: 100%; }
          .cam img, .cam .noimg, .cam.all .pic { width: 80px; height: 45px; }
          .cam .name { font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
          .list { padding-bottom: 0; scrollbar-width: none; }
          .cam .sub { display: none; }
          .stage { min-height: 200px; }
          .timeline { height: 72px; padding: 0 6px; }
          .clips { height: var(--hb-clips-height, 170px); padding: 4px 6px 8px; }
          .day-bar { padding: 0 2px; }
        }
        @media (max-width: 860px) and (orientation: portrait) {
          .stage { flex: none; aspect-ratio: 16 / 9; }
          .wall-stage { flex: none; aspect-ratio: calc(var(--cols, 2) * 16) / calc(var(--rows, 2) * 9); }
          /* The clip list takes the room below the player and scrolls on its own: the player
             and its controls stay in place. Only a very short screen scrolls the page. */
          .clips { flex: 1 1 0; height: auto; max-height: none; min-height: 180px; }
          .splitter:not([hidden]) { display: none; }
        }
        /* A phone held sideways: the picture gets the height, with the playback buttons below it; the
           timeline follows on scrolling. The cameras are names without previews. */
        @media (max-height: 500px) {
          main { overflow-y: auto; }
          .viewer { height: auto; min-height: 100%; }
          .wall-stage { flex: none; height: max(200px, calc(100dvh - 156px)); }
          .stage { flex: none; height: max(200px, calc(100dvh - 190px)); }
          .splitter:not([hidden]) { display: none; }
        }
        @media (max-height: 500px) and (max-width: 860px) {
          aside, :host([no-header]) aside { display: flex; align-items: center; overflow: hidden; }
          .aside-head { display: none; }
          .list { flex: 1; min-width: 0; }
          .device-filter { flex: none; max-width: 180px; margin: 2px 0 2px 8px; }
          .cam .pic, .cam.all .pic { display: none; }
          .cam, :host([cams-top]) .cam { width: auto; min-height: 44px; margin: 2px 0 2px 4px; padding: 0 12px; justify-content: center; }
          .cam .name { font-size: 14px; }
        }
      </style>
      <div class="layout">
        <header>
          <button class="icon-button menu" title="Menu">${ICONS.menu}</button>
          <h1>Hikvision</h1>
          <span class="spacer"></span>
          <button class="icon-button layout-toggle"></button>
        </header>
        <aside><div class="aside-head"><h2></h2><button class="icon-button layout-toggle"></button></div><select class="device-filter" hidden></select><div class="list"></div></aside>
        <main></main>
      </div>`;
    this.shadowRoot.querySelector(".menu").addEventListener("click", () => {
      this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }));
    });
    this._single();
    this.texts = makeTranslator({});
    this._camsTop(this._stored("hikvision-bridge-cams") === "top");
    this._applyConfig();
    this.shadowRoot.querySelectorAll(".layout-toggle").forEach((toggle) =>
      toggle.addEventListener("click", () => {
        const top = !this.hasAttribute("cams-top");
        this._camsTop(top);
        try {
          localStorage.setItem("hikvision-bridge-cams", top ? "top" : "left");
        } catch (_err) {
          /* private mode */
        }
      }),
    );
    loadTexts(this._hass).then((r) => {
      this.texts = makeTranslator(r);
      this.shadowRoot.querySelector("aside h2").textContent = this.texts.ui("cameras");
      this._labelFilter();
      this._labelAll();
      this._activeEvents(true); // now with the names of the detections
      this._camsTop(this.hasAttribute("cams-top"));
    });
    this.shadowRoot.querySelector(".device-filter").addEventListener("change", (event) => {
      const device = event.target.value;
      try {
        localStorage.setItem(DEVICE_KEY, device);
      } catch (_err) {
        /* private mode */
      }
      this._filter(device);
      this._thumbs(true);
    });
    this._load();
    this._thumbTimer = setInterval(() => this._thumbs(true), 10e3);
  }

  async _load() {
    let cameras = [];
    try {
      ({ cameras } = await this._hass.callWS({ type: `${DOMAIN}/cameras` }));
    } catch (_err) {
      /* integration not loaded */
    }
    this.cameras = cameras;
    const list = this.shadowRoot.querySelector(".list");
    if (!cameras.length) {
      list.innerHTML = `<div class="empty">${TEXT.no_cameras}</div>`;
      this.viewer.setCamera(null);
      return;
    }
    // Devices by entry id, in the order of the list.
    const devices = new Map(cameras.map((c) => [c.entry_id, c.device]));
    // First of the list: all cameras side by side.
    const all = `<button class="cam all"${cameras.length < 2 ? " hidden" : ""}><span class="pic">${ICONS.grid}</span><span class="name"></span></button>`;
    list.innerHTML = all + cameras
      .map(
        (c, i) => `
        <button class="cam${c.online ? "" : " offline"}" data-index="${i}">
          <span class="pic"><img alt="" loading="lazy"><span class="now"></span></span>
          <span><div class="name"></div><div class="sub"></div></span>
        </button>`,
      )
      .join("");
    list.querySelectorAll(".cam[data-index]").forEach((button, i) => {
      const camera = cameras[i];
      button.querySelector(".name").textContent = camera.name;
      button.querySelector(".sub").textContent = [devices.size > 1 ? camera.device : null, camera.resolution].filter(Boolean).join(" · ");
      button.addEventListener("click", () => this._select(i));
    });
    list.querySelector(".all").addEventListener("click", () => this._showWall());
    this._labelAll();
    this._fillFilter(devices);
    // The panel opens with all cameras; a single one needs no wall.
    if (cameras.length > 1) this._showWall();
    else this._select(0);
    this._thumbs(true);
    this._activeEvents();
  }

  // The device filter above the camera list. It only helps when there is more than one device
  // and one of them has several cameras; else it would repeat the list.
  _fillFilter(devices) {
    const select = this.shadowRoot.querySelector(".device-filter");
    select.hidden = devices.size < 2 || devices.size === this.cameras.length;
    select.replaceChildren(new Option("", ""), ...[...devices].map(([id, name]) => new Option(name, id)));
    this._labelFilter();
    const stored = this._stored(DEVICE_KEY);
    // A device that was removed since shows all cameras again.
    const device = !select.hidden && devices.has(stored) ? stored : "";
    select.value = device;
    this._filter(device);
  }

  _labelFilter() {
    const select = this.shadowRoot.querySelector(".device-filter");
    if (select.options.length) select.options[0].textContent = this.texts.ui("all_devices");
    select.title = this.texts.ui("device_filter");
    select.setAttribute("aria-label", select.title);
  }

  // Shows the cameras of one device ("" for all). The camera that plays goes on, also when it
  // belongs to another device.
  _filter(device) {
    this.shadowRoot.querySelectorAll(".cam[data-index]").forEach((button, i) => {
      button.hidden = Boolean(device) && this.cameras[i].entry_id !== device;
    });
    this.wall?.show(this._visible());
  }

  // The cameras the list shows, which are those of the wall.
  _visible() {
    const buttons = [...this.shadowRoot.querySelectorAll(".cam[data-index]")];
    return this.cameras.filter((_camera, i) => !buttons[i].hidden);
  }

  _labelAll() {
    const name = this.shadowRoot.querySelector(".cam.all .name");
    if (name) name.textContent = this.texts.ui("all_cameras");
  }

  // A fresh place for a view. Each has its own, so a late answer never ends up in the other one.
  _place() {
    (this.viewer || this.wall)?.destroy();
    this.viewer = this.wall = null;
    const place = document.createElement("div");
    place.className = "view";
    this.shadowRoot.querySelector("main").replaceChildren(place);
    return place;
  }

  // The view of one camera.
  _single() {
    if (this.viewer) return this.viewer;
    this.viewer = new Viewer(this._place(), this._hass);
    // A clip of another camera plays from the clip list: the camera list follows.
    this.viewer.onCamera = (camera) => this._highlight(this.cameras.indexOf(camera));
    if (this.cameras.length) this.viewer.setCameras(this.cameras);
    return this.viewer;
  }

  // All cameras side by side. Playback goes on at the moment the single camera was at.
  _showWall() {
    if (this.wall) return;
    const { camera = null, mode, player, timeline } = this.viewer || {};
    const time = camera && mode === "playback" ? (player.position ?? timeline.playhead) : null;
    this.wall = new Wall(this._place(), this._hass);
    this.wall.onOpen = (one, moment) => this._select(this.cameras.indexOf(one), moment);
    const visible = this._visible();
    this.wall.show(visible, visible.includes(camera) ? camera : null, time);
    this.shadowRoot.querySelectorAll(".cam").forEach((b) => b.classList.toggle("active", b.classList.contains("all")));
  }

  _stored(key) {
    try {
      return localStorage.getItem(key);
    } catch (_err) {
      return null;
    }
  }

  // Cameras in a row above the video, or in a column beside it.
  _camsTop(top) {
    this.toggleAttribute("cams-top", top);
    const label = this.texts.ui(top ? "cameras_left" : "cameras_top");
    this.shadowRoot.querySelectorAll(".layout-toggle").forEach((button) => {
      button.innerHTML = top ? ICONS.camsLeft : ICONS.camsTop;
      button.title = label;
      button.setAttribute("aria-label", label);
    });
  }

  // Shows one camera. From the wall it goes on at the moment the wall was at.
  _select(index, moment = this.wall?.moment ?? null) {
    this._highlight(index);
    const viewer = this._single();
    if (moment != null) viewer.setDay(new Date(moment));
    viewer.setCamera(this.cameras[index], moment);
  }

  // Marks the camera playing in the list.
  _highlight(index) {
    if (!this.cameras[index]) return;
    this.shadowRoot.querySelectorAll(".cam").forEach((b) => b.classList.toggle("active", b.dataset.index === String(index)));
  }

  // Symbols of the detections going on now, on the preview of each camera (#140).
  _activeEvents(force = false) {
    if (!this.shadowRoot || !this.cameras.length) return;
    this.shadowRoot.querySelectorAll(".cam[data-index]").forEach((button, i) => {
      showActive(button.querySelector(".now"), this._hass, this.cameras[i], this.texts, force);
    });
  }

  // Not without a connection to Home Assistant: while it starts, it takes a picture asked for before
  // its camera is set up for a failed login, and a few of those ban the address of the browser.
  _thumbs(refresh = false) {
    if (!this.shadowRoot || !this.cameras.length || this._hass.connected === false) return;
    this.shadowRoot.querySelectorAll(".cam[data-index]").forEach((button, i) => {
      if (button.hidden) return;
      const camera = this.cameras[i];
      const entity = camera.live.low || camera.live.high;
      const state = entity && this._hass.states[entity];
      const img = button.querySelector("img");
      if (!state || state.state === "unavailable" || !state.attributes.entity_picture) return;
      if (!img.src || refresh) img.src = `${state.attributes.entity_picture}&t=${Math.floor(Date.now() / 10e3)}`;
    });
  }
}

/* --------------------------------------------------------------------- card */

class HikvisionBridgeCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  static getStubConfig(hass) {
    const camera = Object.keys(hass.states).find(
      (id) => id.startsWith("camera.") && hass.entities?.[id]?.platform === DOMAIN,
    );
    return { camera_entity: camera || "" };
  }

  setConfig(config) {
    if (!config || !config.camera_entity) throw new Error("camera_entity is required");
    this.config = config;
    if (this.viewer) this._pick();
  }

  getCardSize() {
    return 7;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: 7, min_rows: 5 };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._build();
    else if (this.viewer) this.viewer.setHass(hass);
  }

  disconnectedCallback() {
    if (this.viewer) this.viewer.destroy();
    this.viewer = null;
  }

  connectedCallback() {
    if (this._hass && !this.viewer) this._build();
  }

  _build() {
    this.shadowRoot.innerHTML = `
      <style>
        ${STYLE}
        ha-card, .card { overflow: hidden; height: 100%; display: flex; flex-direction: column; }
        .viewer { display: flex; flex-direction: column; flex: 1; min-height: 0; }
        .stage { aspect-ratio: 16 / 9; flex: 1; }
        .stage.armed::after { content: ""; position: absolute; inset: 0; border: 2px solid var(--hb-accent); pointer-events: none; }
        .day-bar { display: flex; align-items: center; gap: 2px; padding: 0 4px; }
        .unread { font-size: 12px; color: var(--hb-muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
        .mark-read { background: none; }
        .timeline { height: 64px; padding: 0 8px; }
      </style>
      <ha-card><div class="card"></div></ha-card>`;
    this.viewer = new Viewer(this.shadowRoot.querySelector(".card"), this._hass, { compact: true });
    this._pick();
  }

  async _pick() {
    let cameras = [];
    try {
      // Cameras hidden from the panel still show on dashboards.
      ({ cameras } = await this._hass.callWS({ type: `${DOMAIN}/cameras`, include_hidden: true }));
    } catch (_err) {
      /* integration not loaded */
    }
    const wanted = this.config.camera_entity;
    const camera = cameras.find((c) => c.live.high === wanted || c.live.low === wanted);
    if (camera) this.viewer.setCamera(camera);
    else this.viewer.showMessage(`${wanted}: ${TEXT.live_unavailable}`);
  }
}

if (!customElements.get("hikvision-bridge-panel")) customElements.define("hikvision-bridge-panel", HikvisionBridgePanel);
if (!customElements.get("hikvision-bridge-card")) {
  customElements.define("hikvision-bridge-card", HikvisionBridgeCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "hikvision-bridge-card",
    name: "Hikvision recordings",
    description: "Live view and recordings of a Hikvision Bridge camera with a timeline.",
    preview: false,
  });
}
