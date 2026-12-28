# Bloomin8 Home Assistant Add-ons

Home Assistant add-on repository for **Bloomin8 Canvas** - control a
Bloomin8 e-ink Canvas directly over your LAN (no cloud, no account) from
inside Home Assistant: push images, manage on-device galleries/playlists,
render widgets (crypto prices, weather, countdown), and cron-schedule
recurring refreshes.

Prefer a desktop app? The same feature set is available as a macOS/Windows
Tauri app: [custom-bloomin8-canvas-desktop](https://github.com/Dopiz/custom-bloomin8-canvas-desktop).

> **Unofficial — personal research project.** This is a hobby project I built
> to study my own device. It is **not an official BLOOMIN8 / ARPOBOT product
> and has no connection to them whatsoever**: not affiliated with, endorsed by,
> sponsored by, or supported by them, nor by Home Assistant / Nabu Casa. See
> the [Disclaimer](#disclaimer).

The add-on is **battery-friendly**: the Canvas is a sleepy, battery-powered
device and any request keeps it awake, so the add-on never polls it. The UI
shows the last-known status, fetches live info only when you press Refresh,
and wakes the device only for a push or the Wake button.

## Add this repository to Home Assistant

In Home Assistant: **Settings -> Add-ons -> Add-on Store -> ⋮ (top right)
-> Repositories**, then paste:

```
https://github.com/Dopiz/custom-bloomin8-canvas-home-assistant-addon
```

Then find **Bloomin8 Canvas** in the store and install it.

## Local installation (without the store)

Copy the `bloomin8/` folder into your Home Assistant host's local add-ons
directory (`/addons/bloomin8/`, e.g. via the Samba or SSH add-on), then
refresh the Add-on Store - it will appear under "Local add-ons".

## Add-ons in this repository

| Add-on | Description |
| --- | --- |
| [Bloomin8 Canvas](bloomin8/DOCS.md) | LAN control, galleries/playlists, widgets, and cron scheduling for the Bloomin8 e-ink Canvas. |

## Local Docker testing (no Home Assistant required)

The runtime image is built on the Home Assistant **Debian** base (glibc), so
Playwright's Chromium renderer works (the Alpine base has no musllinux
Playwright wheels). Inside Home Assistant the supervisor injects `BUILD_ARCH`
automatically, so the right base is picked per architecture. For manual
builds, pass `BUILD_ARCH` yourself (defaults to `amd64`):

```bash
# amd64 (default)
docker build --platform linux/amd64 -t local/bloomin8 ./bloomin8

# arm64
docker build --platform linux/arm64 --build-arg BUILD_ARCH=aarch64 \
  -t local/bloomin8 ./bloomin8

docker run --rm \
  -v /tmp/bloomin8_data:/data \
  -p 8099:8099 \
  local/bloomin8
```

Then open http://localhost:8099/ in a browser. This bypasses Ingress and
the Supervisor API, so it's useful for verifying the FastAPI/React app
itself; BLE access additionally requires mounting the host D-Bus socket
and running with the appropriate capabilities.

## Releasing

**Actions → Release → Run workflow** (`.github/workflows/release.yml`) bumps
`version` in `bloomin8/config.yaml`, updates `bloomin8/CHANGELOG.md`, tags the
commit and publishes a GitHub Release. Home Assistant offers the update once
that version is on `main`.

## Disclaimer

This is an **unofficial, personal research and hobby project**, made purely for
my own study of a device I own. It has **nothing to do with the official
BLOOMIN8 product or its makers**: it is **not affiliated with, endorsed by,
sponsored by, or supported by** ARPOBOT, BLOOMIN8, Home Assistant or Nabu Casa,
and it is not an official integration.

"Bloomin8", "BLOOMIN8", "Home Assistant" and any related names, logos, or
trademarks belong to their respective owners and are used here **only to
identify what this add-on is compatible with**. Please don't contact BLOOMIN8
support about this add-on — they don't make it and can't help with it.

The device protocol was studied from a device on my own local network; it is
not guaranteed to be stable or publicly supported, and a firmware update may
change or break it at any time. The software is provided **"AS IS", without
warranty of any kind** — **use it at your own risk**, and be aware that pushing
content, rebooting, or changing settings talks directly to your device.

## License / intended use

Personal research and educational use only. No license is granted for
commercial use; third-party data shown by the widgets (Binance, Open-Meteo,
The Met collection) is subject to the respective providers' terms.
