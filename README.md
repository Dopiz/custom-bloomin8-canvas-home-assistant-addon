# Bloomin8 Home Assistant Add-ons

Home Assistant add-on repository for **Bloomin8 Canvas** - control a
Bloomin8 e-ink Canvas directly over your LAN (no cloud, no account) from
inside Home Assistant: push images, manage on-device galleries/playlists,
render widgets (crypto prices, weather, countdown), and cron-schedule
recurring refreshes.

Prefer a desktop app? The same feature set is available as a macOS/Windows
Tauri app: [custom-bloomin8-canvas-desktop](https://github.com/Dopiz/custom-bloomin8-canvas-desktop).

> **Disclaimer** — this is a personal research / hobby project. It is not
> affiliated with, endorsed by, or supported by Bloomin8 or Home Assistant.
> The device protocol was studied from a device on the local network; it may
> break at any time with a firmware update. Provided **as is**, without
> warranty of any kind — use at your own risk, and be aware that pushing
> content, rebooting, or changing settings talks directly to your device.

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

## License / intended use

Personal research and educational use. No license is granted for commercial
use; third-party data shown by the widgets (Binance, Open-Meteo, The Met
collection) is subject to the respective providers' terms.
