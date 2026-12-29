<p align="center">
  <a href="https://yannik2480.github.io/hikvision_bridge/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/website-card.webp" alt="Try the recordings viewer in your browser: open the website" width="100%"></a><br>
  <a href="https://yannik2480.github.io/hikvision_bridge/"><b>Website with a live demo and all guides</b></a><br>
  <a href="https://yannik2480.github.io/hikvision_bridge/">English</a>, <a href="https://yannik2480.github.io/hikvision_bridge/de/">Deutsch</a>, <a href="https://yannik2480.github.io/hikvision_bridge/fr/">Français</a>, <a href="https://yannik2480.github.io/hikvision_bridge/es/">Español</a>, <a href="https://yannik2480.github.io/hikvision_bridge/it/">Italiano</a>, <a href="https://yannik2480.github.io/hikvision_bridge/nl/">Nederlands</a>
</p>

<p align="center">
  <a href="https://yannik2480.github.io/hikvision_bridge/setup/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/setup.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/setup/"><b>Setup</b></a> &nbsp;&nbsp;
  <a href="https://yannik2480.github.io/hikvision_bridge/recordings/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/recordings.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/recordings/"><b>Recordings</b></a> &nbsp;&nbsp;
  <a href="https://yannik2480.github.io/hikvision_bridge/door-station/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/doors.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/door-station/"><b>Door stations</b></a> &nbsp;&nbsp;
  <a href="https://yannik2480.github.io/hikvision_bridge/license-plates/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/plates.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/license-plates/"><b>License plates</b></a> &nbsp;&nbsp;
  <a href="https://yannik2480.github.io/hikvision_bridge/automations/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/automations.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/automations/"><b>Automations</b></a> &nbsp;&nbsp;
  <a href="https://yannik2480.github.io/hikvision_bridge/help/"><img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/help.svg" width="23" height="23" align="absmiddle" alt=""></a> <a href="https://yannik2480.github.io/hikvision_bridge/help/"><b>Help</b></a>
</p>

<p align="center">
  Hikvision cameras, recorders (NVR/DVR) and door stations in Home Assistant, local over ISAPI.<br>
  Live view, detections and your recordings on a timeline. No cloud account needed.
</p>

<p align="center">
  <a href="https://github.com/yannik2480/hikvision_bridge/releases/latest"><img src="https://img.shields.io/github/v/release/yannik2480/hikvision_bridge?style=for-the-badge&label=release&color=10306b" alt="Latest release"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/releases"><img src="https://img.shields.io/github/v/release/yannik2480/hikvision_bridge?include_prereleases&style=for-the-badge&label=beta&color=14a898" alt="Latest beta"></a>
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-Default-41BDF5?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=white" alt="HACS default repository"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.9%2B-18BCF2?style=for-the-badge&logo=homeassistant&logoColor=white" alt="Home Assistant 2026.9 or newer">
</p>

## Features

| Feature | What you get |
| --- | --- |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/detections.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Detections](https://yannik2480.github.io/hikvision_bridge/entities/#detections)** | Motion, line crossing, intrusion and more, as sensors, events and device triggers |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/recordings.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Recordings](https://yannik2480.github.io/hikvision_bridge/recordings/)** | Played from the recorder or memory card, on a timeline, in the media browser and as a dashboard card |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/doors.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Door&nbsp;stations](https://yannik2480.github.io/hikvision_bridge/door-station/)** | Bell, call status, door release and access log |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/plates.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[License&nbsp;plates](https://yannik2480.github.io/hikvision_bridge/license-plates/)** | The last plate as a sensor, with the allow list of the camera |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/settings.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Camera&nbsp;settings](https://yannik2480.github.io/hikvision_bridge/entities/#image-settings)** | Day and night mode, light, WDR, picture, PTZ, detections on or off |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/siren.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Light&nbsp;and&nbsp;siren](https://yannik2480.github.io/hikvision_bridge/entities/#deterrence-and-audio)** | White light, strobe light and alarm sound, where the camera has them |

Events are pushed by the device, video stays on your recorder. The integration only changes something on a
device when you switch an entity, call an action or confirm a repair.

## Installation

You need Home Assistant 2026.9 or newer.

1. Search for **Hikvision Bridge** in HACS and download it.
2. Restart Home Assistant.
3. Add the integration and enter the address and login of your device. A separate user is best.

<p>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=yannik2480&repository=hikvision_bridge&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in HACS"></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=hikvision_bridge"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add integration"></a>
</p>

Without HACS, copy `custom_components/hikvision_bridge` into your `config/custom_components/` folder.

## Documentation

| Page | What it covers |
| --- | --- |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/setup.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Setup](https://yannik2480.github.io/hikvision_bridge/setup/)** | Every field and option, direct camera connections, user rights, Hik-Connect |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/nvr.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[NVR&nbsp;and&nbsp;DVR](https://yannik2480.github.io/hikvision_bridge/nvr/)** | Add a recorder with all channels |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/devices.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Tested&nbsp;devices](https://yannik2480.github.io/hikvision_bridge/devices/)** | Models and firmware versions that were tested |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/viewer.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Viewer&nbsp;and&nbsp;formats](https://yannik2480.github.io/hikvision_bridge/panel/)** | Controls, quality, encrypted recordings, Advanced Camera Card |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/list.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[All&nbsp;functions](https://yannik2480.github.io/hikvision_bridge/entities/)** | Every entity and action |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/automations.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Automations](https://yannik2480.github.io/hikvision_bridge/automations/)** | Ready to copy, for example the doorbell with picture and door button |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/help.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Help](https://yannik2480.github.io/hikvision_bridge/help/)** | No events, no picture, login locked, known limits |
| <img src="https://raw.githubusercontent.com/yannik2480/hikvision_bridge/main/images/icons/compare.svg" width="23" height="23" align="absmiddle" alt="">&nbsp; **[Comparison](https://yannik2480.github.io/hikvision_bridge/comparison/)** | Next to the built-in integration, ONVIF and Hikvision Next |

## Troubleshooting

No motion events? Mostly **Notify surveillance center** is not ticked for the detection on the device. Home
Assistant shows a repair that names it. Everything else is on the [help page](https://yannik2480.github.io/hikvision_bridge/help/).

<p>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=bug_report.yml"><img src="https://img.shields.io/badge/Report%20a%20bug-d73a49?style=for-the-badge&logo=github&logoColor=white" alt="Report a bug"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=feature_request.yml"><img src="https://img.shields.io/badge/Request%20a%20feature-14a898?style=for-the-badge&logo=github&logoColor=white" alt="Request a feature"></a>
  <a href="https://github.com/yannik2480/hikvision_bridge/issues/new?template=question.yml"><img src="https://img.shields.io/badge/Ask%20a%20question-1f3f7a?style=for-the-badge&logo=github&logoColor=white" alt="Ask a question"></a>
</p>

Please attach the diagnostics of the entry to a bug report. Passwords, addresses and serial numbers are removed.

## Development

Home Assistant does not run on Windows, so the tests run in a container, with simulated devices:

```sh
sh scripts/test.sh
```

Pull requests go to the `dev` branch. An issue that is being worked on has the `in progress` label.

## Languages

The interface is translated into 30 languages. Apart from English and German the texts are machine-assisted;
corrections are welcome as pull requests.

<details>
<summary>All 30 languages</summary>

Arabic, Bengali, Chinese (Simplified), Czech, Danish, Dutch, English, Finnish, French, German, Greek,
Hindi, Hungarian, Indonesian, Italian, Japanese, Korean, Norwegian Bokmål, Persian, Polish, Portuguese
(Portugal and Brazil), Romanian, Russian, Spanish, Swedish, Turkish, Ukrainian, Urdu and Vietnamese.

</details>

## License

[Apache License 2.0](https://github.com/yannik2480/hikvision_bridge/blob/main/LICENSE). The panel includes [hls.js](https://github.com/video-dev/hls.js)
(Apache License 2.0, see [`hls.js.LICENSE.txt`](https://github.com/yannik2480/hikvision_bridge/blob/main/custom_components/hikvision_bridge/frontend/hls.js.LICENSE.txt)).

<p align="center">
  <sub>Not affiliated with or endorsed by Hikvision. Hikvision and Hik-Connect are trademarks of their owners.</sub><br>
  <sub>Icons: <a href="https://pictogrammers.com/library/mdi/">Material Design Icons</a>, Apache License 2.0</sub>
</p>
