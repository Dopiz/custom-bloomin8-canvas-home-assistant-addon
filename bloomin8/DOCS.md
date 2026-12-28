# Bloomin8 Canvas

Control a Bloomin8 e-ink Canvas directly over your LAN - no cloud, no account.
Push images, manage the device's on-panel galleries/playlists, render widgets
(crypto prices, weather, countdown), and schedule recurring refreshes with
cron expressions. Everything runs locally inside this add-on; scheduling is
done by the add-on itself (not a device-side API).

> **Unofficial — personal research project.** Not an official BLOOMIN8 /
> ARPOBOT product and not connected to them (or to Home Assistant / Nabu Casa)
> in any way. Provided as is, without warranty; use at your own risk.

## Installation

1. Add this repository to your Home Assistant instance:
   **Settings -> Add-ons -> Add-on Store -> ⋮ -> Repositories**, then paste
   this repo's URL.
2. Find "Bloomin8 Canvas" in the add-on store and click **Install**.
3. Start the add-on, then open it from the sidebar (or **Open Web UI**).

## Configuration

| Option | Description |
| --- | --- |
| `log_level` | Backend log verbosity: `debug`, `info` (default), `warning`, or `error`. |

Device connection details (LAN IP, BLE name, etc.) are configured from the
add-on's own web UI after install, not from the HA add-on options panel -
you may add and switch between multiple Canvas devices there.

## Using the Web UI (Ingress)

Once started, open the add-on and use **Open Web UI**, or click "Bloomin8"
in the HA sidebar (enabled by the panel icon set in this add-on). The UI is
served through Home Assistant's Ingress proxy, so no extra port or login is
needed - access is already gated by your HA login.

Pages:
- **Device** - connection status, wake/sleep/reboot, display settings.
- **Gallery** - manage on-device galleries, playlists, and pushed images.
- **Widgets** - preview and push crypto/weather/countdown widgets.
- **Schedules** - create cron-based recurring pushes and view run history.

## Timezone

Schedules run in your Home Assistant timezone, not UTC. At startup the add-on
reads the timezone configured under **Settings -> System -> General** (via the
Supervisor API) and uses it for both cron trigger evaluation and run-history
timestamps - so a schedule set for `08:00` fires at your local 08:00 and the
history shows local wall-clock times. Change the HA timezone and restart the
add-on to pick it up. If the timezone can't be read, the add-on falls back to
UTC.

## Bluetooth (BLE) permissions

The Canvas panel sleeps aggressively to save battery; a sleeping device
needs a Bluetooth LE "wake pulse" before the add-on can reach it over HTTP
again. This add-on requests `host_dbus` access plus the `NET_ADMIN` and
`NET_RAW` Linux capabilities so it can talk to the host's BlueZ stack over
D-Bus to send that wake pulse. If BLE wake is unavailable in your
environment, the add-on degrades gracefully - LAN-only operation still
works as long as the device is already awake and reachable.

## Data & privacy

All data (device config, schedules, run history, cached images) is stored
locally under the add-on's `/data` directory. Nothing is sent outside your
LAN except the widgets' own upstream data sources (e.g. price/weather APIs),
which are only queried when a widget is rendered.

## Support

Please file issues on the GitHub repository for this add-on.
