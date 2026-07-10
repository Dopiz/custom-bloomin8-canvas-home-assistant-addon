# Changelog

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
