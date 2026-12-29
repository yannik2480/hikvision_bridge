<p align="center">
  <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/banner.svg" alt="Hikvision Bridge: local ISAPI integration for Home Assistant" width="100%">
</p>

<p align="center">
  <b>Hikvision cameras, recorders (NVR/DVR) and video intercoms in Home Assistant, fully local over ISAPI.</b><br>
  Push events, live streams, a recordings timeline, detection switches and image settings,<br>
  with optional Hik-Connect cloud status and alarm areas.
</p>

<p align="center">
  An alternative to the built-in Hikvision and ONVIF integrations,<br>
  for those who also want recordings, image settings, door stations and licence plates.
</p>

<p align="center">
  <a href="https://github.com/yannik2480/hikvision_bridge/releases/latest"><img src="https://img.shields.io/github/v/release/yannik2480/hikvision_bridge?style=for-the-badge&label=release&color=10306b" alt="Latest release"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/releases"><img src="https://img.shields.io/github/v/release/yannik2480/hikvision_bridge?include_prereleases&style=for-the-badge&label=beta&color=14a898" alt="Latest beta"></a>
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-Default-41BDF5?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=white" alt="HACS default repository"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.9%2B-18BCF2?style=for-the-badge&logo=homeassistant&logoColor=white" alt="Home Assistant 2026.9 or newer">
</p>

<p align="center">
  <a href="https://github.com/yannik2480/hikvision_bridge/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/yannik2480/hikvision_bridge/tests.yml?branch=main&style=flat-square&label=tests&logo=pytest&logoColor=white" alt="Tests"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/yannik2480/hikvision_bridge/validate.yml?branch=main&style=flat-square&label=hassfest%20%2B%20HACS&logo=githubactions&logoColor=white" alt="Validation"></a>
  <img src="https://img.shields.io/badge/IoT%20class-local%20push-0f8a7d?style=flat-square" alt="Local push">
  <img src="https://img.shields.io/badge/languages-30-7d8aa6?style=flat-square&logo=googletranslate&logoColor=white" alt="30 languages">
  <a href="https://github.com/yannik2480/hikvision_bridge/blob/main/LICENSE"><img src="https://img.shields.io/github/license/yannik2480/hikvision_bridge?style=flat-square&color=1f3f7a" alt="Apache 2.0 license"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/stargazers"><img src="https://img.shields.io/github/stars/yannik2480/hikvision_bridge?style=flat-square&logo=github&color=f2b01e" alt="GitHub stars"></a>
  <a href="https://analytics.home-assistant.io"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.hikvision_bridge.total&style=flat-square&label=used%20by&suffix=%20installs&logo=homeassistant&logoColor=white&color=18BCF2" alt="Active installs"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/commits/main"><img src="https://img.shields.io/github/last-commit/yannik2480/hikvision_bridge/main?style=flat-square&color=5b6780" alt="Last commit"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=yannik2480&repository=hikvision_bridge&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in HACS"></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=hikvision_bridge"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add integration"></a>
</p>

<p align="center">
  Just search for <b>Hikvision Bridge</b> in HACS.
</p>

<p align="center">
  <a href="https://yannik2480.github.io/hikvision_bridge/"><b>Website</b></a> ·
  <a href="#features"><b>Features</b></a> ·
  <a href="#compared-with-other-integrations"><b>Comparison</b></a> ·
  <a href="#installation"><b>Installation</b></a> ·
  <a href="#setup"><b>Setup</b></a> ·
  <a href="#recordings-panel-and-card"><b>Panel</b></a> ·
  <a href="#recordings"><b>Recordings</b></a> ·
  <a href="#example-automations"><b>Automations</b></a> ·
  <a href="#troubleshooting"><b>Troubleshooting</b></a> ·
  <a href="#development"><b>Contributing</b></a>
</p>

---

## Why Hikvision Bridge

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Everything stays local</h3>
      Events arrive by push over the device's alert stream. Nothing is polled once per second, and no cloud account is needed.
    </td>
    <td width="50%" valign="top">
      <h3>Your devices stay as they are</h3>
      The integration reads. Every change is either an entity you switch or a repair that asks first.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Recorders and cameras together</h3>
      Cameras behind an NVR become channel devices, and can additionally be reached directly for live view and image settings.
    </td>
    <td width="50%" valign="top">
      <h3>Careful with logins</h3>
      Hikvision locks users after failed logins, so a rejected password is never retried in a loop.
    </td>
  </tr>
</table>

## How it works

<p align="center">
  <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/architecture.svg" alt="Home Assistant talks ISAPI to the recorder; cameras can also be reached directly; Hik-Connect is optional" width="820">
</p>

Detections reach Home Assistant over the device's event stream (default) or a webhook, and show up
four ways at once, so you can pick whatever suits the automation:

<p align="center">
  <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/event-flow.svg" alt="A detection travels from the camera or recorder over the event stream or a webhook to Hikvision Bridge, which turns it into binary sensors, event entities, device triggers and the hikvision_bridge_event bus event" width="820">
</p>

## Features

<table>
  <tr>
    <td width="33%" valign="top">
      <h4>Detections and events</h4>
      Motion, line crossing, intrusion, region entrance/exit, tamper, video loss and more as binary sensors, event entities, device triggers and a bus event. Optional person/vehicle sensors and a picture of the last detection.
    </td>
    <td width="33%" valign="top">
      <h4>Live view and PTZ</h4>
      Main and sub stream per channel, snapshots, codec sensors. Pan/tilt/zoom buttons, preset select and park action. Encrypted H.264 live video is decrypted locally.
    </td>
    <td width="33%" valign="top">
      <h4>Recordings</h4>
      Recorder and memory-card recordings in the media browser, a sidebar viewer with a timeline to scrub through, a dashboard card and downloads to the media folder.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>Settings and switches</h4>
      Detections on/off, alarm outputs and inputs, holidays, privacy mask, plus day/night, supplement light, colour, WDR and other image settings per camera.
    </td>
    <td valign="top">
      <h4>Intercoms and doorbells</h4>
      Door unlock, call status, ringing sensor, doorbell event, door contacts, tamper alarms and the access log (card, password, exit button, remote).
    </td>
    <td valign="top">
      <h4>Deterrence and audio</h4>
      White light with brightness, strobe light, alarm siren with sound, volume and repeats, speaker and microphone volume.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>Plate recognition</h4>
      Last plate as a sensor with country, direction, confidence, colours and allow/block list, plus vehicle picture and plate close-up.
    </td>
    <td valign="top">
      <h4>Health and repairs</h4>
      Event connection and delay, storage, uptime, CPU and memory, and repairs that point to misconfigured devices before you go looking.
    </td>
    <td valign="top">
      <h4>Hik-Connect (optional)</h4>
      Cloud status per device, stream-encryption status and alarm control panels for security areas (arm away, arm home, disarm).
    </td>
  </tr>
</table>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/configuration.png" alt="Device page, Configuration: detection switches, alarm input, image settings, siren, strobe light and audio" width="300"><br>
      <sub><b>Configuration:</b> detection switches, image settings, siren, strobe light and audio</sub>
    </td>
    <td align="center" width="50%">
      <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/controls-sensors.png" alt="Device page, Controls and Sensors: alarm outputs, detections, streams and recording status" width="300"><br>
      <sub><b>Controls and sensors:</b> alarm outputs, detections, streams and recording status</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Every entity and function in detail</b></summary>

<br>

| Area | Entities / functions |
| --- | --- |
| Detections | Binary sensor per channel and detection kind (motion, line crossing, intrusion, region entrance/exit, tamper, video loss, scene change, defocus, audio exception); optional person/vehicle sensors |
| Event entities | One per channel, fires on every smart detection (good for automations that must not miss repeated triggers) |
| Combined view | A camera on recorders with the zero channel switched on (several cameras in one picture, set up in the recorder's web interface); disabled by default |
| Device triggers | Every detection a camera or channel reports, the doorbell of a door station and the alarm inputs of a recorder can be picked in the automation editor as a device trigger, without an entity id |
| Detection picture | *Last detection* image per channel (disabled by default): a still taken from the camera entity when a detection starts, with the detection kind as attribute |
| Plate recognition (ANPR) | On channels that report plate events: last plate as a sensor (country, direction, confidence, plate and vehicle colour, allow/block list as attributes), vehicle picture and plate close-up (close-up disabled by default); the plate details are also on the event entity and the `hikvision_bridge_event` bus event |
| Switches | Detections on/off including video loss on recorders (only the `enabled` flag is written back, everything else stays byte-identical); alarm outputs; arm/disarm alarm inputs; schedule holidays on/off (named holidays enabled, unused `HolidayN` slots disabled by default; start and end date as attributes); privacy mask on/off for cameras whose mask covers the whole frame (drawing it stays on the device) |
| Image settings | Day/night, supplement light, colour, WDR and more per channel (see [Image settings](#image-settings)) |
| Deterrence and audio | White light as a light entity (switches the supplement light to white light and back, with brightness), strobe light on/off, duration and frequency, alarm siren on/off, siren sound, volume and repeats, speaker and microphone volume (cameras that have them) |
| Cameras | Main/sub stream per channel, snapshots, codec and resolution as attributes and as codec sensors per stream (diagnostic, disabled by default) |
| PTZ | Pan/tilt/zoom step buttons and a preset select per PTZ channel (also through a recorder); motorised zoom lenses get the zoom buttons only. Behind recorders that refuse the PTZ request (e.g. DS-7604NI-K1, DS-7808NB-K2) pan, tilt, zoom, focus and autofocus buttons come through the recorder's proxy calls; they start disabled, since the recorder doesn't say which camera can move or has a motorised lens. The preset select appears there when the recorder lists the presets of the camera (disabled at first too); the `ptz_preset` action works either way. Park action: switch, idle time, action type (preset, patrol, pattern, scans) and its number, chosen from the stored presets, patrols 1–8 or patterns 1–4 (none for scans) |
| Recorder | One HA device per channel below the recorder, channel connected, recording per channel, storage status/free/capacity, alarm inputs |
| Health | Event connection, event delay, stream encryption, IP address, repairs for misconfigured devices (see [Recommended device settings](#recommended-device-settings)); uptime/last boot, CPU, memory and reboot count (diagnostic, disabled by default; firmware that reports a timestamp instead of a count shows it as the `reported_timestamp` attribute); memory card of directly connected cameras |
| Recordings | Recorder and memory-card recordings in the media browser, by day and kind, with thumbnails; seekable playback, or as MP4, as H.264 or streamed by the device; saving to the media folder (see [Recordings](#recordings)) |
| Panel and card | Sidebar viewer and dashboard card: camera list, live view, timeline of recordings and detections to scrub through, automatic quality ([details](#recordings-panel-and-card)) |
| Video Intercom & Doorbell | Remote door unlock button (Access Control relay pulse), call status sensor (`idle`, `ringing`, `on_call`), ringing binary sensor, and dedicated doorbell event entity with fast poll detection; door contact binary sensor per door where the door station reports its contact (polarity can be turned round in the options); tamper alarms, door and access events from the device's access event log (read every 5 seconds, like its web interface); the access event entity and the `hikvision_bridge_event` bus event carry the door, the log's `major`/`minor` codes, how the door was opened (`access`: card, password, exit button, remote, ...) and, when the event stream names it, the card number (`card`, kept out of the diagnostics); logins and status reads (the integration's own polling) are left out, and an entry the event stream and the log both bring fires once |
| Hik-Connect (optional) | Cloud connection per device, stream-encryption status, connection change events, alarm control panels for security areas/groups (arm away, arm home/silent, disarm), door opening for intercoms (unverified, see [Known limits](#known-limits)) |
| Actions | `add_center_links`, `isapi_request` (read-only unless confirmed), `restart_device`, `ptz_move`, `ptz_preset`, `set_notification_host`, `search_recordings`, `download_recording`, `cloud_create_area`, `cloud_update_area`, `cloud_delete_area` |

</details>

### Image settings

Read from each camera's image capabilities, so a camera only gets what it actually supports. The
settings in **bold** are enabled by default; the others exist but start disabled (enable them in the
entity list when you need them).

| Group | Entities | Type |
| --- | --- | --- |
| Day/night | **Day/night mode** (day, night, auto, schedule), day/night sensitivity, day/night delay | select, number |
| Supplement light | **Supplement light** (smart/event, white light, IR, off), **white light brightness**, **IR light brightness**, light brightness control (auto/manual), white light duration | select, number |
| Colour and detail | **Brightness**, **contrast**, **saturation**, **sharpness** | number |
| Backlight | **WDR** (off, on, auto), WDR level, backlight compensation and area, highlight compensation and level | select, number, switch |
| Noise and haze | Noise reduction and level, defog and level | select, number |
| White balance | White balance mode, red and blue gain | select, number |
| Exposure | Exposure mode, shutter, gain limit, overexposure suppression | select, number, switch |
| Other | Power line frequency, image flip and direction, image stabilization, lens distortion correction | select, switch |
| Strobe light | **Strobe light** (on flashes it for the set duration, off stops it; needs an admin account), **strobe light duration**, **strobe light frequency** (high, medium, low, steady on) | siren, number, select |
| Siren | **Alarm siren** (on plays the siren sound until turned off; cameras with an audible alarm), **siren sound** (names as the camera reports them), **siren volume**, siren repeats | siren, select, number |
| Two-way audio | **Speaker volume**, **microphone volume** | number |

How it behaves:

* **Mode-dependent settings are unavailable while their mode is off.** White light brightness, for
  example, is only adjustable while the supplement light uses white light or smart mode.
* **One value per change.** A change reads the section (for example only the colour settings), changes one
  element, writes it back and reads it again to confirm. Other settings are left alone.
* **Conflicts are reported, not resolved.** If the camera refuses a combination (for example WDR together
  with backlight compensation), you get an error message and nothing else changes.
* **Behind a recorder** the settings go through the recorder, or straight to the camera when a direct
  camera connection exists. Siren, strobe light on/off and two-way audio need a direct camera connection.

## Compared with other integrations

Hikvision Bridge is an alternative to Home Assistant's built-in Hikvision integration, to ONVIF and to
Hikvision Next, for when you want more than live view and motion.

| | [Built-in Hikvision](https://www.home-assistant.io/integrations/hikvision) | [ONVIF](https://www.home-assistant.io/integrations/onvif) | [Hikvision Next](https://github.com/maciej-or/hikvision_next) | Hikvision Bridge |
| --- | :---: | :---: | :---: | :---: |
| Installation | Built in | Built in | HACS | HACS |
| Works with other brands | Rebrands | ✅ | Rebrands | Rebrands (untested) |
| Live view and snapshots | ✅ | ✅ | ✅ | ✅ |
| Motion and smart detections | ✅ | Depends on the camera | ✅ | ✅ |
| Switch detections on and off | – | – | ✅ | ✅ |
| Alarm outputs | – | – | ✅ | ✅ |
| Restart the device | – | ✅ | ✅ | ✅ |
| Recorder storage | Disk errors | Storage failure | ✅ | ✅ |
| PTZ | – | ✅ (action) | – | ✅ (buttons, presets, action) |
| Image settings (day/night, WDR, light) | – | IR lamp, autofocus | – | ✅ |
| Play recordings, with a timeline | – | – | – | ✅ |
| Licence plates (ANPR) | – | – | – | ✅ |
| Door station: unlock, ringing, access log | – | – | – | ✅ |
| Siren and strobe light | – | – | – | ✅ |
| Hik-Connect status and alarm areas | – | – | – | ✅ (optional) |

<sub>As of December 2026, from the documentation and code of each project. – means not listed there. What you
get always depends on the model and firmware. Something wrong or outdated? Please open an issue.</sub>

**When another one fits better:** the built-in integration is enough for live view and simple motion
sensors and needs no HACS. ONVIF is the better pick for cameras of mixed brands. Hikvision Bridge needs
Home Assistant 2026.9 or newer.

## Installation

| Requirement | |
| --- | --- |
| Home Assistant | 2026.9 or newer |
| Devices | Hikvision cameras, NVRs/DVRs or door stations that speak ISAPI |
| Network | Home Assistant reaches the device over HTTP or HTTPS (and RTSP for live view) |
| Hik-Connect | Optional, only for cloud status and security areas |

### HACS (recommended)

1. Just search for **Hikvision Bridge** in HACS, or click **Open in HACS** above.
2. Download **Hikvision Bridge** and restart Home Assistant.
3. Click **Add integration** above, or go to **Settings → Devices & services → Add integration → Hikvision Bridge**.

<details>
<summary><b>Manual installation</b></summary>

<br>

Copy `custom_components/hikvision_bridge` into your `config/custom_components/` folder and restart
Home Assistant.

</details>

## Setup

**Settings → Devices & services → Add integration → *Hikvision Bridge***, then choose
**Camera or recorder in the local network** or **Hik-Connect account**.

### Devices

| Field | Meaning |
| --- | --- |
| Host | IP address or host name of the camera or recorder |
| Port (optional) | Empty means 80 (HTTP) or 443 (HTTPS) |
| Connection | *Automatic* (default), *HTTPS* or *HTTP* |
| Verify HTTPS certificate | Turn off for self-signed certificates |
| Username / Password | A dedicated operator user is recommended, see [User rights](#user-rights) |

Setup only reads from the device. Then the device is added with all its channels.

* **Discovery**: when a device with a Hikvision network card asks the DHCP server for an address, Home
  Assistant shows it under *Discovered* with the address filled in; only the login is asked for. Devices
  that are already set up (also cameras a recorder shows as channels) are not offered again, and an entry
  whose device got a new IP address by DHCP follows it. Devices with a fixed address are added by hand.
* **Connection**: *Automatic* tries HTTPS first and uses HTTP only if HTTPS cannot connect at all.
  An authentication error is never retried with the other scheme.
* **Credentials per device**: every device has its own username and password. A recorder and its
  cameras may use different users.
* **Each device once**: entries are keyed by serial number, not by address. A changed IP is fixed with
  **Reconfigure** (three-dot menu of the entry; DHCP addresses are followed by themselves); the
  integration refuses if the new address belongs to a different device.
* **Login failed**: when a device rejects the stored credentials, the integration stops trying and
  Home Assistant asks you to re-authenticate the entry. Enter the current username and password there.

### Cameras behind a recorder

Cameras connected to a recorder appear as channel devices of the recorder. If a camera is also
reachable directly (for example the recorder's PoE subnet is routed), add a **Direct camera connection**
to the recorder entry (*Add* on the recorder entry). It has its own address and credentials, or reuses the
recorder's, and is used for the live stream, image settings and detection switches, and optionally for
detections. The channel device is then listed under its connection.

| Field | Meaning |
| --- | --- |
| Recorder channel | The channel the camera is connected to (only channels without a direct connection) |
| Host | Address under which Home Assistant reaches the camera directly |
| Port, Connection, Verify HTTPS certificate | As for devices |
| RTSP port (optional) | Port of the camera's live stream. Empty uses the port above when the host is the recorder's own address (the recorder forwards a port to the camera, which carries RTSP as well), otherwise 554 |
| Use the recorder's username and password | Leave off if the camera has its own credentials |
| Username / Password | The camera's credentials |
| Take detections from | *Recorder* (default) or *Camera* |
| Take the live stream from | *Camera* (default) or *Recorder*: the recorder's own stream of this channel, for when the camera's RTSP stream is not reachable (for example behind the recorder's port forwarding). Settings, detections and snapshots still go to the camera |

A direct connection can be changed later with **Reconfigure** on the subentry, or removed again.

When you add such a camera as a normal device, the integration notices that a recorder already shows
it and asks:

* **Link to the recorder channel**: the camera becomes a direct connection of that channel (one device,
  stream directly from the camera).
* **Add as separate device**: the camera gets its own entry next to the recorder channel.

### Hik-Connect

> [!NOTE]
> Hik-Connect has no official third-party interface. Everything local works without it.

The integration logs in, reads the device list, status and the arming state of security areas every
30 seconds, and stores the password in Home Assistant. It only changes something in the cloud when you
arm, disarm or use an area action. Enter the account (e-mail or phone number) and password. If
Hik-Connect asks for a verification code, the flow shows the image and asks for the code. If the
password stops working, Home Assistant asks you to re-authenticate and enter the new password (and a
code, if needed). Cloud devices are shown as their own devices, placed below the matching local device
when there is one.

#### Security areas

<img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/arming-area.png" alt="Cloud security area alarm control panel entity" width="320" align="right">

Camera groups (security areas) of recorders appear as alarm control panels on the cloud device. They
support **Arm away** (defence mode 1), **Arm home / silent** (mode 2) and **Disarm** (mode 0). The
area's cameras are in the `camera_ids` attribute; the list is refreshed every 10 minutes.

The actions `hikvision_bridge.cloud_create_area`, `cloud_update_area` and `cloud_delete_area` manage
areas. Select the cloud device (or give its serial) and pass camera ids as `resource_ids`:

```yaml
action: hikvision_bridge.cloud_create_area
data:
  device_id: <Hik-Connect device>
  group_name: Ground floor
  resource_ids: ["<camera id>", "<camera id>"]
```

Hik-Connect has no call to change an area, so `cloud_update_area` deletes it and creates it again: the
area gets a new id (returned by the action) and a new panel entity. If creating fails, the old area is
restored. Deleted areas remove their panel.

<br clear="right">

### Options

**Configure** on a device entry (a Hik-Connect entry only shows the panel options):

| Option | Default | Meaning |
| --- | --- | --- |
| How events arrive | Event stream | *Event stream*: Home Assistant keeps a connection to the device's alert stream, no change on the device needed. *Webhook*: the device sends events to Home Assistant. *Both*: stream and webhook at the same time |
| Hold detections on for (seconds) | 5 | Many devices only report the start of a detection. The sensor stays on this long after the last report (1–300); each new report extends it |
| RTSP port (optional) | empty | Empty uses the port reported by the device, otherwise 554. Applies to the device's own streams; direct camera connections have their own RTSP port |
| RTSP transport | TCP | *TCP* is reliable; *UDP* can have less delay but shows artefacts on packet loss |
| Separate sensors for people and vehicles | off | Adds person and vehicle binary sensors for detections with a target filter |
| Playback in the media browser | Seekable (MP4 as recorded for devices added before 0.9.20) | *Seekable*, *MP4 as recorded*, *Convert to H.264* or *Stream from the device*, see [Recordings](#recordings) |
| Recording times | Automatic | The clock the device gives its recording times on: most devices use their own clock, some older cameras real UTC. *Automatic* finds it out from recordings in progress and from the recordings events started |
| Show the Hikvision panel in the sidebar | on | Removes the sidebar entry when off; the dashboard card keeps working. Applies to all entries of the integration |
| Only administrators see the panel | off | Hides the sidebar entry from users without administrator rights. Applies to all entries of the integration |
| Panel title | Hikvision | Name of the sidebar entry and of the panel's title bar. Empty goes back to *Hikvision*. Applies to all entries of the integration |
| Show the title bar in the panel | on | Off gives the cameras more vertical room. On narrow screens the bar stays, it holds the menu button. Applies to all entries of the integration |
| Cameras hidden in the sidebar panel | none | Cameras selected here are left out of the panel's camera list, for example IP cameras that do not record or unused recorder inputs. The dashboard card and the entities are not affected. Cameras are named as in Home Assistant, so renames show in the panel |

> [!NOTE]
> With *Webhook* or *Both*, the next step shows the address `/api/webhook/<id>` where notifications
> are accepted (local network only, POST or PUT). Point the device there in its web interface
> (*Network → Advanced → HTTP Listening / Alarm server*) or with the action
> `hikvision_bridge.set_notification_host`.

## Recordings panel and card

The sidebar entry **Hikvision** opens a viewer for all cameras: the camera list on the left, the
picture in the middle and a timeline of the day at the bottom.

<p align="center">
  <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/panel-mockup.jpg" alt="Mockup of the Hikvision panel: camera list, live picture, controls and day timeline" width="820"><br>
  <sub><b>Mockup</b> (AI-generated illustration of the layout, not a screenshot; labels and picture are not real)</sub>
</p>

| | |
| --- | --- |
| **Cameras** | With several recorders or cameras set up, a filter above the camera list shows the cameras of one device only; the browser remembers it. The small pictures show a symbol for every detection that is going on at that camera |
| **Timeline** | Recordings coloured by kind and the detections of the event sensors (from Home Assistant's history). Events the recorder kept no video of are drawn faded. Events count as seen once the video plays them |
| **Navigate** | Click or drag to jump in time; scroll or pinch with two fingers to zoom from 24 hours down to about 2 minutes. After scrolling or zooming by hand the view stays put and follows the playhead again after 15 seconds |
| **Clips** | The clip list shows one card per recording. An event recording shows the picture the recorder stored at the detection (a person or vehicle before plain motion, the camera's own picture before a still of the recorder), or else the first picture of the file. In a continuous recording every detection gets a card of its own, from 5 seconds before it to 10 seconds after it, with the picture the recorder stored at that moment (when it stores pictures, on a schedule or on detection). A detection's card plays on into the next one, past the quiet stretch in between |
| **Several cameras** | The camera button in the clip list adds the clips of other cameras (up to 8 together), sorted by time. A clip plays to its end and then the next one of the list, whichever camera it is from. The filters, *Unread* and *Mark all read* count for all cameras in the list; the browser remembers the choice |
| **Clip size** | In the clip list the + and - buttons change the size of the pictures; dragging the bar below the video gives the list more or less height. The browser remembers both |
| **Large picture** | The button on a clip's picture shows it over the whole window. Wheel or pinch zooms, the arrow keys or buttons go to the clip before or after, *Play* starts the recording. The clip's events count as read then, a button makes them unread again |
| **Filter** | In the clip list the legend also hides the clips that hold only detections of the kinds switched off, and a click on *Unread* leaves only the clips with unread detections. The dot on a card marks its detections read or unread without opening it |
| **Step** | The buttons step through the starts of the clips and of the events with video (in the clip list from clip to clip), or 10 seconds back and forward. *Live* returns to the live picture |
| **Download** | Saves the recording that is playing |
| **Sound** | Speaker button and volume slider (the browser remembers it; phones and tablets use their own volume buttons). The viewer starts muted, because browsers only play sound after a click on the page |
| **PTZ** | The camera's PTZ buttons that are enabled (pan/tilt, zoom, focus, autofocus) sit on the live picture, also in full screen. A button enabled later shows after the panel is opened again |
| **Robust playback** | When a recording stops on a part the browser cannot decode, the viewer skips a few seconds past it and plays on |

Quality defaults to **Auto**:

* **Live** starts with the sub stream, which loads fastest, and switches to the main stream once the
  picture runs smoothly and the connection is fast enough; it goes back to the sub stream when the
  picture stalls. *Low* and *High* fix one stream.
* **Playback** plays the recording as recorded (*Original*). Recordings only exist in the main stream's
  quality, so there is no fast low-quality version of them. A browser without H.265 support gets
  *Compatible*, which converts to H.264 on the fly; on a Raspberry Pi this is slower than real time for
  4K recordings.

Playback downloads the recordings from the chosen moment on, decrypts them if needed (see
[encrypted recordings](#recordings)) and passes them to the browser as HLS. The download is much faster
than real time, so playback starts within about a second and seeking within the loaded part is
instant; it stays about a minute ahead of the player. Devices that do not offer such downloads play
over RTSP instead (no decryption, except for H.264). That runs in real time, but where the device can,
the first 20 seconds come faster, so playback starts sooner. A second viewer of the same camera's
recordings replaces the first.

The options *Show the Hikvision panel in the sidebar* and *Only administrators see the panel*
(see [Options](#options)) remove the entry or limit it to administrators. *Panel title* renames the
sidebar entry and the panel's title bar, and *Show the title bar in the panel* turned off leaves more room
for the picture (the camera layout button then sits next to the camera list; on narrow screens the bar
stays, it holds the menu button).

The same viewer is available as a **dashboard card**:

```yaml
type: custom:hikvision-bridge-card
camera_entity: camera.front_yard_main   # a camera entity of the channel
```

## Recordings

*Media → Hikvision Bridge* lists the recordings of every recorder and of cameras with a memory card:

```text
device → channel → day → kind (continuous, motion, alarm input, smart event, …) → recorded file
```

For a recorder channel with a [direct camera connection](#cameras-behind-a-recorder) whose camera has a
memory card, the channel first asks which store to open: *Recorder* or *Memory card*. Days come from the
device's calendar; files show their first picture as thumbnail (days with up to 60 files).

Devices record into an MPEG program stream with H.265 or H.264 video; downloading always returns the
whole recorded file (often 10 minutes and several hundred MB on recorders). Home Assistant converts it
while it downloads, using its ffmpeg:

| Format | What happens | Use |
| --- | --- | --- |
| **Seekable** (default for devices added from 0.9.20 on) | The file as HLS video on demand, made like the [panel's playback](#recordings-panel-and-card): video copied, audio to AAC | Shows the length of the file and seeks anywhere in it; H.265 needs a browser with hardware support |
| **MP4 as recorded** (default for devices added before) | Video copied into MP4, audio to AAC; almost no CPU | Plays at once; H.265 needs a browser with hardware support (Safari, Chrome/Edge on most current PCs) |
| **H.264** | Decoded and encoded again, at most 1080p | Plays in every browser and on casting devices; slow on small machines, especially with 4K recordings |
| **Stream from the device** | The device plays the file over RTSP, Home Assistant serves it as HLS; falls back to MP4 when Home Assistant cannot set up the stream | Long continuous recordings; plays in real time, no seeking, restarts at the end |
| **MPEG-TS as recorded** | Video copied into MPEG-TS | Saving only |
| **Original file** | The device's bytes, unchanged (`.ps`, plays in VLC) | Saving only |

The first four are the option *Playback in the media browser*. The action
`hikvision_bridge.download_recording` saves all files of a period (up to one day, at most 50 files) to
`/media/hikvision_bridge/<device>/` in any of the formats and, except for the original file, cuts them
to the period. `hikvision_bridge.search_recordings` returns the list without downloading.

```yaml
action: hikvision_bridge.download_recording
data:
  device_id: <camera or channel device>
  start: "2026-10-22 08:00:00"
  end: "2026-10-22 08:15:00"
  format: mp4        # mp4, h264, ts, original
  source: auto       # auto (recorder first), recorder, card
```

**Seekable playback.** The player shows the whole length of the file and can jump anywhere in it.
Jumps close to what already plays are instant; a far jump takes a few seconds, as in the panel. On
recorders that send files only from their start, the first far jump into a file can take about 10
seconds; if the player gives up, jump again. Devices added before 0.9.20 keep *MP4 as recorded*;
choose *Seekable* in the options to use it.

> [!IMPORTANT]
> **Encrypted recordings.** With *stream encryption* on (*Network → Platform Access*), the device
> encrypts the video it records, and files recorded while it was on stay encrypted. The integration
> decrypts them with the device's verification code, which it reads from the device. Many cameras do
> not report the code; enter it in the integration options (*Verification code*) then. If no code
> fits, playback says so instead of returning a broken file. The media browser mode *Stream from the
> device* cannot decrypt.

When the sidebar player cannot download efficiently from the selected time, it falls back to recorded
RTSP playback. With a verification code configured on the local device entry and a known H.264 codec,
that fallback also uses the decryption relay, so DVR encryption can stay enabled. The relay closes when
playback stops, is replaced, or fails to start. The media browser's separate *Stream from the device*
mode is unchanged.

<details>
<summary><b>Advanced Camera Card</b>: browse and play these recordings in a card</summary>

<br>

The [Advanced Camera Card](https://github.com/dermotduffy/advanced-camera-card) can browse and play
these recordings through its `folders` with the Home Assistant media browser as source. A channel's
folder is `media-source://hikvision_bridge/<config entry id>/<channel's device id>`; day folders are named by
date (`2026-11-08`), files by their time (`08:32:15 - 11:26:52`). Days with recordings of several kinds
have one more level: *All* and one folder per kind.

```yaml
type: custom:advanced-camera-card
profiles:
  - scrubbing
cameras:
  - camera_entity: camera.front_yard_main
    media:
      type: folder
folders:
  - type: ha
    title: Recordings
    ha:
      path:
        - id: media-source://hikvision_bridge
        - {}
        - matchers:
            - type: template
              value_template: "{{ (acc.camera | device_id) in acc.media.id }}"
        - parsers:
            - type: date
              format: yyyy-MM-dd
        - parsers:
            - type: startdate
              regexp: '(?<value>\d{2}:\d{2}:\d{2}) -'
              format: HH:mm:ss
            - type: enddate
              regexp: '- (?<value>\d{2}:\d{2}:\d{2})'
              format: HH:mm:ss
```

</details>

## Recommended device settings

The integration reads, it does not reconfigure your devices on its own. Repairs point you to settings
that keep events from arriving; fixes that change the device always ask first.

> [!IMPORTANT]
> **Notify surveillance center** must be ticked in the linkage of each detection you want in Home
> Assistant (*Event → … → Linkage Method*). Without it the device detects but never reports. The
> repair *“… is not reported”* or the action `add_center_links` can tick it for you (preview first).

1. **Draw the line or area**: a line crossing or intrusion detection without a drawn line/area never triggers.
2. **Recorder motion target filter**: some recorders report motion only for people/vehicles. The repair names the filter.
3. **Time**: configure NTP; event times are corrected, recordings are not.
4. **Digest authentication** (*System → Security → Authentication*) or HTTPS, so passwords are not sent in clear text.
5. **Hik-Connect stream encryption** (*Network → Platform Access*): encrypted local H.264 live video can
   be decoded without changing this setting. Enter the device's verification code in the local camera
   or recorder entry's options (details below).

<details>
<summary><b>Live video with stream encryption on</b></summary>

<br>

The integration uses a token-protected RTSP relay on loopback, decrypts marked video units and
preserves their timestamps; Home Assistant's normal player handles playback without transcoding. The
relay uses TCP and supports video only; encrypted H.265 and audio are not supported. Direct camera
connections keep their existing stream path. Only an explicitly configured verification code and a
known H.264 codec select the relay. *Try the live stream even with encryption on* alone keeps the
normal source URL; H.265 and unknown codecs do too.

**Older devices that do not report encryption status:** entering a verification code also opts into
the relay for known H.264 streams when that status is missing. An explicit *encryption off* response
keeps the normal source URL. Once running, the relay checks the video packets: only units carrying
Hikvision's encryption marker are decrypted; unmarked video passes through unchanged.

See [Encrypted live video implementation](#encrypted-live-video-implementation) for how the relay is built.

</details>

### User rights

Use a dedicated user per device (an *Operator* is enough, except for the strobe light). Do not share the
user with another integration: some devices invalidate a login when another client of the same user logs
in. When the account lacks a right, Home Assistant says so in the error of the action.

| Function | Remote right needed |
| --- | --- |
| Discovery, sensors, events | Remote: Parameters settings (read), Notify surveillance center / alarm |
| Live view, snapshots | Remote: Live view |
| Detection switches, image settings, alarm outputs, repairs that tick linkage | Remote: Parameters settings |
| PTZ buttons, preset select and actions | Remote: PTZ control |
| Park action | Remote: PTZ control and Remote: Parameters settings |
| Strobe light on/off | An administrator account: cameras refuse it to operators, whatever rights they have |
| Recordings: browse, play, save | Remote: Playback/Download (on the camera too when its memory card is used) |
| Restart button (disabled by default) | Remote: Shutdown/Reboot |

## Example automations

Replace the entity ids with your own.

> [!TIP]
> The blueprint [`detection_snapshot.yaml`](https://github.com/yannik2480/hikvision_bridge/blob/main/blueprints/automation/hikvision_bridge/detection_snapshot.yaml)
> saves a snapshot to the media folder when a detection event fires and sends it to a phone. Copy it to
> `config/blueprints/automation/hikvision_bridge/` and create an automation from it, or import it directly:
>
> [![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyannik2480%2Fhikvision_bridge%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fhikvision_bridge%2Fdetection_snapshot.yaml)

<details>
<summary><b>Turn on the white light when someone crosses the line at night</b></summary>

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.front_yard_line_crossing
    to: "on"
conditions:
  - condition: state
    entity_id: sun.sun
    state: below_horizon
actions:
  - action: select.select_option
    target:
      entity_id: select.front_yard_supplement_light
    data:
      option: colorvuwhitelight
```

</details>

<details>
<summary><b>Force night mode while the house is armed</b></summary>

```yaml
triggers:
  - trigger: state
    entity_id: alarm_control_panel.home
    to: armed_away
actions:
  - action: select.select_option
    target:
      entity_id: select.front_yard_day_night_mode
    data:
      option: night
```

</details>

<details>
<summary><b>React to every smart detection, also repeated ones</b></summary>

```yaml
triggers:
  - trigger: state
    entity_id: event.front_yard_detection
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.attributes.event_type == 'intrusion' }}"
actions:
  - action: notify.notify
    data:
      message: "Intrusion in the front yard"
```

</details>

<details>
<summary><b>Notify on a detection with a device trigger (no entity id)</b></summary>

```yaml
triggers:
  - trigger: device
    domain: hikvision_bridge
    device_id: 0123456789abcdef0123456789abcdef
    type: line_crossing
actions:
  - action: notify.mobile_app_phone
    data:
      message: Someone crossed the line
```

</details>

<details>
<summary><b>Open the gate for plates on the camera's allow list</b></summary>

Ready-made as a blueprint, also with your own list of plates and a lowest confidence:

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fyannik2480%2Fhikvision_bridge%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fhikvision_bridge%2Fplate_gate.yaml)

Or as a plain automation:

```yaml
triggers:
  - trigger: state
    entity_id: event.driveway_detection
conditions:
  - condition: template
    value_template: >-
      {{ trigger.to_state.attributes.event_type == 'anpr'
         and trigger.to_state.attributes.list == 'allow' }}
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.driveway_alarm_output_1
```

</details>

## Tested devices

| Type | Model | Firmware |
| --- | --- | --- |
| NVR | DS-7608NXI-I2/8P/S | V5.04.066 |
| NVR | DS-7608NXI-I2/8P/4S | V4.1.18 build 200120 |
| DVR | DS-7104HQHI-K1 (stream encryption) | V3.5.37 build 180928 |
| Camera | DS-2CD2387G3-LIS2UY/SL (ColorVu G3, strobe light and speaker) | V5.8.32 |
| Camera | DS-2CD2T166G3-IS2UY/SL (G3, strobe light and speaker) | V5.8.3 |
| Camera | DS-2CD2187G3-LIS2UY (ColorVu G3) | V5.8.40 |
| Camera | DS-2CD20126G3-IUY (G3) | V5.8.3 |
| Camera | DS-2CD2387G2P-LSU/SL (ColorVu G2) | V5.7.20 |
| Camera | DS-2CD2T87G2-L (ColorVu G2) | V5.7.23 |
| Camera | DS-2CD2346G2-ISU/SL (AcuSense G2, strobe light and speaker) | V5.7.23 build 260320 |
| PTZ | DS-2DE5425IW-AE(T5)(B) | V5.8.13 build 260402 |
| Camera | DS-2CD2023G2-IU | V5.7.0 build 241023 |
| Camera | DS-I253M(C) | V5.7.3 build 260403 |
| ANPR camera | iDS-2CD7A46G0/P-IZHSY (reported by a user) | not reported |
| Doorbell | DS-KD8003-IME1(B) (Video Intercom Door Station) | V3.7.3 build 260915 |
| Doorbell | DS-KV6113-PE1(C) (Villa Door Station) | V3.7.0 |

Other ISAPI devices should work. Please [report models](https://github.com/yannik2480/hikvision_bridge/issues/new/choose) that do or do not.

## Common questions

**How do I watch the recordings of a Hikvision NVR in Home Assistant?**
Add the recorder, then open the sidebar viewer or the media browser. Recordings stay on the recorder or
memory card and are played from there, see [Recordings](#recordings).

**Do I need Hik-Connect or a cloud account?**
No. Cameras, recorders and door stations are reached in the local network. Hik-Connect is only for cloud
status and alarm areas.

**Do I have to add every camera behind an NVR?**
No, the recorder brings all its channels along. A direct camera connection is optional and adds, for
example, the siren and two-way audio volume, see [Cameras behind a recorder](#cameras-behind-a-recorder).

**Can a licence plate open my gate?**
Yes, with a camera that reads plates itself (ANPR). There is an example that checks the camera's allow list
under [Example automations](#example-automations).

**Can I open the door of a Hikvision door station?**
Yes, with the door unlock button. Ringing and call status are entities too, and door stations with an
access log also report who opened and how.

**Why do I get no motion events?**
Mostly because *Notify surveillance center* is not ticked for the detection on the device. A repair points
to it, see [Recommended device settings](#recommended-device-settings).

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| **“Login locked”** | Hikvision devices lock a user/IP after several failed logins. The integration stops at the first rejection, never retries, and waits for the lock to expire. Correct the password via the reauthentication notice |
| **No events** | Check the *Event connection* sensor and the repairs; most often the linkage *Notify surveillance center* is missing or no area is drawn |
| **Camera shows no video, snapshots work** | With stream encryption enabled, enter the verification code in the local device's options and use an H.264 stream (see [above](#recommended-device-settings)). A rejected live-stream password or verification code stops retries until the entry is reloaded; correct the corresponding credentials/options first |
| **Main stream does not play in the browser** | 4K H.265 streams need a browser with H.265 support; use the sub stream otherwise |
| **A recording does not play** | *“The recording is encrypted and the verification code does not fit”* means stream encryption with an unknown code; enter the code in the options (see [Recordings](#recordings)). A black or missing picture with H.265 means the browser cannot decode it; choose *Convert to H.264* in the options. Converting needs Home Assistant's ffmpeg |
| **Recordings off by the time zone** | The timeline shows recordings hours away from when they were made, or a click plays a different time. Set *Recording times* in the options to the other clock |
| **“answers the event stream request without events” in the log after every restart** | The device has no event stream on its firmware (seen on a DS-KV8113-WME1(C) with V2.2.78; the same model with V3.7.2 has one). The doorbell still works, it comes from polling the call status, but detections that only come over the stream (like motion) stay off. Look for newer firmware for your exact model. To stop the warning, set *How events arrive* to *Webhook*: the stream is then not asked for, the doorbell polling goes on |
| **Motion on the wrong camera of a DVR** | Some hybrid DVRs send the motion of analog input N as channel 32 + N (and sometimes once more with a wrong channel number). The integration puts channel 32 + N on input N; *events.recent* and *events.unknown_channels* in the diagnostics show the numbers the DVR really sent |
| **Events late** | Compare the *Event delay* sensor; large values usually mean a wrong device clock |
| **A setting is unavailable** | It belongs to a mode that is not active (see [Image settings](#image-settings)) |

**Diagnostics:** *Download diagnostics* on the entry. Passwords, usernames, serial numbers, MAC
addresses, IP addresses, webhook ids and cloud sessions are removed.

For a bug report, enable debug logging for a while:

```yaml
logger:
  logs:
    custom_components.hikvision_bridge: debug
```

> [!WARNING]
> Logged requests never contain passwords, but still check the log before attaching it to an issue.

## Known limits

* Hik-Connect is undocumented and may change; errors show as *cloud request failed* rather than crashes.
* Door opening for intercoms through Hik-Connect is implemented but not yet verified on real hardware.
* Hik-Connect areas: changing an area recreates it with a new id (see [Security areas](#security-areas)).
* Session login (cookie based) is not implemented; Digest and Basic authentication are.
* Encrypted live video is supported for local H.264 RTSP/TCP streams only. Cloud-only
  Hik-Connect live streams, encrypted H.265 and live audio decryption are not supported.
* In the media browser, only *Seekable* playback seeks; *MP4 as recorded* and *Convert to H.264* start at the beginning of the recorded file. *Seekable* plays recordings as recorded (no conversion to H.264).
* Cameras play one recording at a time; recordings exist only in main stream quality.
* Plate recognition (ANPR) needs a camera that reads plates itself. Plate entities appear when the device lists `ANPR` or `vehicleDetection` among a channel's events; plate events from other channels still reach the bus event.

## Encrypted live video implementation

<details>
<summary><b>How the decryption relay works</b></summary>

<br>

The local relay opens on demand and closes on entry unload. Its URL contains a random
256-bit path token rather than the DVR credentials or verification code; it listens only
on `127.0.0.1` in Home Assistant's network namespace. Decrypted video is available inside
that namespace and is served to viewers through Home Assistant's normal authentication.
Other processes sharing that namespace are not isolated by loopback alone.

RTSP messages and fragmented video units have size limits. Incomplete fragmented units
are dropped, and rejected credentials stop further login attempts for that relay until
reload. A Digest challenge marked `stale=true` is retried once with the fresh nonce per
request before it is treated as a rejection. Advertised stream URLs are matched by the
configured stream path, so an internal address or omitted port does not bypass the relay.
If SDP reports another codec, its SDP and RTP pass through without decryption. The decryption
sanity check is not cryptographic authentication of the footage. No cloud service, vendor SDK
or additional runtime dependency is required.

The H.264 RTP encryption format was informed by the MIT-licensed protocol notes in
[Sentinel Eye](https://github.com/dsameendra/sentinel-eye/blob/main/tools/NOTES.md) and
[homebridge-hikvision-dvr](https://github.com/matthewdeaves/homebridge-hikvision-dvr/blob/main/lib/hikcrypt.js).
Neither reference application is installed or executed.

Hardware validation: DS-7104HQHI-K1, V3.5.37 build 180928, with encryption enabled;
main stream H.264 1920×1080 and sub stream H.264 704×480. Browser playback through Home
Assistant was also confirmed. Encrypted H.265 and other recorder encryption variants
have not been verified.

</details>

## Development

<p>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=bug_report.yml"><img src="https://img.shields.io/badge/Report%20a%20bug-d73a49?style=for-the-badge&logo=github&logoColor=white" alt="Report a bug"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=feature_request.yml"><img src="https://img.shields.io/badge/Request%20a%20feature-14a898?style=for-the-badge&logo=github&logoColor=white" alt="Request a feature"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=question.yml"><img src="https://img.shields.io/badge/Ask%20a%20question-1f3f7a?style=for-the-badge&logo=github&logoColor=white" alt="Ask a question"></a>
</p>

Home Assistant does not run on Windows, so tests run in a container:

```sh
sh scripts/test.sh
```

Tests use simulated devices; no test talks to real hardware.

**Issue status.** Every time work on a GitHub issue starts, the issue gets the `in progress` label
and a short comment saying what is being worked on (branch or PR if there is one). The label comes off
when the fix ships in a release or the work stops. A comment on a closed issue no longer reopens it;
open a new issue and link the old one instead.

### Languages

The interface is translated into 30 languages. Home Assistant picks the language set in your profile.
Apart from English and German the texts are machine-assisted; corrections are welcome as pull requests.

<details>
<summary>All 30 languages</summary>

<br>

Arabic, Bengali, Chinese (Simplified), Czech, Danish, Dutch, English, Finnish, French, German, Greek,
Hindi, Hungarian, Indonesian, Italian, Japanese, Korean, Norwegian Bokmål, Persian, Polish, Portuguese
(Portugal and Brazil), Romanian, Russian, Spanish, Swedish, Turkish, Ukrainian, Urdu and Vietnamese.

</details>

## License

[Apache License 2.0](https://github.com/yannik2480/hikvision_bridge/blob/main/LICENSE). The panel includes [hls.js](https://github.com/video-dev/hls.js)
(Apache License 2.0, see [`hls.js.LICENSE.txt`](https://github.com/yannik2480/hikvision_bridge/blob/main/custom_components/hikvision_bridge/frontend/hls.js.LICENSE.txt)).

<p align="center">
  <sub>Not affiliated with or endorsed by Hikvision. Hikvision and Hik-Connect are trademarks of their owners.</sub><br>
  <sub><a href="#top">↑ Back to top</a></sub>
</p>
