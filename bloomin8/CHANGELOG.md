# Changelog

## 0.2.0

- Battery: the add-on no longer keeps the Canvas awake. Opening or navigating
  the UI and rendering previews send nothing to the device; the Device page
  shows the last-known status ("Asleep · last seen …") and fetches live info
  only when you press Refresh and the device is already awake.
- Battery: pushes and scheduled runs render first and wake the device only
  for the upload itself; overlapping pushes to one device queue up instead of
  waking it twice.
- Fix: the UI no longer wakes the device automatically in the background.
- API: `GET /api/device/info` is replaced by `GET /api/device/status`;
  `POST /api/device/wake` now returns the device status.

## 0.1.1

- Fix: countdown background fetch from The Met returned 403 (WAF blocks the
  default python-httpx User-Agent; requests now send a browser UA).
- Fix: schedules now run in the Home Assistant timezone instead of UTC
  (TZ fetched from the Supervisor at startup; local history timestamps).
- Feat: countdown background settings (art search / local photo upload) in
  the schedule editor; Widgets page photo input is now a file upload.

## 0.1.0

- Initial release: LAN device control, gallery/playlist management, crypto
  / weather / countdown widgets, cron scheduling, BLE wake support.
