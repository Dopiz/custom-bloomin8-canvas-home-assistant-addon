"""Async HTTP client for the Bloomin8 Canvas LAN protocol.

A faithful port of the desktop `src-tauri/src/device/client.rs` (itself a port
of `~/.claude/skills/bloomin8-canvas/scripts/client.py`), preserving every
firmware gotcha:

- **No filename reuse**: every push uploads under a fresh
  `<prefix>_<timestamp>.jpg` — the firmware caches a rendered image by filename,
  so reusing a name redisplays stale content.
- **Post-upload verification**: after upload+show reaches Ready, re-fetch
  `/deviceInfo` and require `.image` to end with the new filename; a mismatch is
  a hard error, never a silent success.
- **Wake-then-poll**: a sleeping/unreachable device needs a BLE wake pulse
  before HTTP works; after pulsing, poll `/deviceInfo` for up to ~45s.
- **Top-level arrays**: `/gallery/list` and `/playlist/list` return a bare JSON
  array, not a `{"data": [...]}` envelope.

`timestamp` (and the BLE waker) are injected by callers rather than read here,
so the core stays deterministic under test.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Optional

import httpx

# Per-request timeouts (seconds), mirroring client.rs defaults.
INFO_TIMEOUT = 3.0
STATE_TIMEOUT = 5.0
ACTION_TIMEOUT = 15.0
UPLOAD_TIMEOUT = 30.0
WAIT_READY_TIMEOUT = 60.0
WAIT_READY_INTERVAL = 2.0
WAKE_BUDGET = 45.0
WAKE_POLL_INTERVAL = 2.0
CLEANUP_LIST_LIMIT = 200

STATUS_READY = 100


class DeviceError(Exception):
    """A user-displayable device/protocol error."""


class DeviceClient:
    def __init__(
        self,
        base_url: str,
        *,
        ble_hint: str = "",
        ble_name: Optional[str] = None,
        waker: Optional[Callable[[str, Optional[str]], Awaitable[None]]] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.ble_hint = ble_hint.strip() or None
        self.ble_name = (ble_name or None) if (ble_name or "").strip() else None
        self._waker = waker

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    # --- core read ---------------------------------------------------------

    async def is_reachable(self, timeout: float) -> bool:
        """Side-effect-free liveness check: a bare TCP connect to the device's
        HTTP port, with no request sent. Any HTTP request resets the firmware's
        `max_idle` timer and keeps a battery-powered Canvas awake; a TCP
        handshake does not. A sleeping device is off Wi-Fi, so this is False."""
        url = httpx.URL(self.base_url)
        port = url.port or (443 if url.scheme == "https" else 80)
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(url.host, port), timeout
            )
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        return True

    async def info(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=INFO_TIMEOUT) as c:
            r = await c.get(self._url("/deviceInfo"))
            r.raise_for_status()
            return r.json()

    async def state(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=STATE_TIMEOUT) as c:
            r = await c.get(self._url("/state"))
            r.raise_for_status()
            return r.json()

    async def wait_ready(
        self, timeout: float = WAIT_READY_TIMEOUT, interval: float = WAIT_READY_INTERVAL
    ) -> dict[str, Any]:
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        last: Optional[dict[str, Any]] = None
        while True:
            try:
                st = await self.state()
                if st.get("status") == STATUS_READY:
                    return st
                last = st
            except Exception:
                pass  # transient mid-transition error — retry
            if loop.time() >= deadline:
                raise DeviceError(
                    f"device did not reach Ready within {timeout:.0f}s (last state: {last})"
                )
            await asyncio.sleep(interval)

    # --- power / settings --------------------------------------------------

    async def _post_action(self, path: str) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.post(self._url(path))
            r.raise_for_status()

    async def sleep(self) -> None:
        await self._post_action("/sleep")

    async def reboot(self) -> None:
        await self._post_action("/reboot")

    async def clear_screen(self) -> None:
        await self._post_action("/clearScreen")

    async def set_settings(self, settings: dict[str, Any]) -> None:
        # Drop unset (None) fields so the device only sees what changed.
        body = {k: v for k, v in settings.items() if v is not None}
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.post(self._url("/settings"), json=body)
            if r.is_success:
                return
            # Surface the device's own {status:"fail", msg:"NAME_TOO_LONG"} text.
            msg = f"device returned HTTP {r.status_code}"
            try:
                j = r.json()
                if isinstance(j, dict) and j.get("msg"):
                    msg = str(j["msg"])
            except Exception:
                pass
            raise DeviceError(msg)

    # --- wake --------------------------------------------------------------

    async def wake_if_needed(
        self,
        poll_interval: float = WAKE_POLL_INTERVAL,
        wake_budget: float = WAKE_BUDGET,
    ) -> dict[str, Any]:
        """Ensure the device is awake (BLE pulse if needed). Returns the
        `/deviceInfo` that proved it, so callers get the panel size and a fresh
        status snapshot without a second request."""
        try:
            return await self.info()
        except Exception:
            pass

        hint = self.ble_hint or "Bloomin8"
        waker = self._waker
        if waker is None:
            from . import ble

            waker = ble.ble_wake_pulse
        # Best-effort pulse — its success is judged only by whether info()
        # starts answering again.
        try:
            await waker(hint, self.ble_name)
        except Exception:
            pass

        loop = asyncio.get_event_loop()
        deadline = loop.time() + wake_budget
        while True:
            try:
                return await self.info()
            except Exception:
                pass
            if loop.time() >= deadline:
                raise DeviceError(f"device did not wake within {wake_budget:.0f}s")
            await asyncio.sleep(poll_interval)

    # --- upload ------------------------------------------------------------

    async def upload(
        self, data: bytes, filename: str, gallery: str, show_now: bool
    ) -> None:
        # The `image` part MUST carry a filename + image/jpeg mime; the firmware
        # treats a part without file metadata as a non-file field and never
        # displays it.
        files = {"image": (filename, data, "image/jpeg")}
        params = {
            "filename": filename,
            "gallery": gallery,
            "show_now": "1" if show_now else "0",
        }
        async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT) as c:
            r = await c.post(self._url("/upload"), params=params, files=files)
            r.raise_for_status()

    async def upload_and_show(
        self, data: bytes, prefix: str, gallery: str, timestamp: str
    ) -> dict[str, Any]:
        """Upload under a fresh `<prefix>_<timestamp>.jpg`, display it, and
        verify the panel actually picked it up. Returns {"filename", "gallery",
        "info"} — `info` is the `/deviceInfo` used for the verification.
        """
        filename = f"{prefix}_{timestamp}.jpg"
        await self.upload(data, filename, gallery, True)
        await self.wait_ready()
        info = await self.info()
        shown = info.get("image") or ""
        if not shown.endswith(filename):
            raise DeviceError(
                f"upload reported success but the device is showing {shown!r}, "
                f"not {filename!r} — check for a firmware caching issue"
            )
        return {"filename": filename, "gallery": gallery, "info": info}

    # --- galleries ---------------------------------------------------------

    async def gallery_list(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.get(self._url("/gallery/list"))
            r.raise_for_status()
            return r.json()  # bare top-level array

    async def gallery_create(self, name: str) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.put(self._url("/gallery"), params={"name": name})
            r.raise_for_status()

    async def gallery_delete(self, name: str) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.delete(self._url("/gallery"), params={"name": name})
            r.raise_for_status()

    async def gallery_images(
        self, gallery: str, offset: int, limit: int
    ) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.get(
                self._url("/gallery"),
                params={"gallery_name": gallery, "offset": offset, "limit": limit},
            )
            r.raise_for_status()
            parsed = r.json()
        # Paginated `/gallery` returns a {"data": [...]} envelope.
        if isinstance(parsed, dict):
            return parsed.get("data", [])
        return parsed

    async def image_bytes(self, gallery: str, name: str) -> bytes:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.get(self._url(f"/gallerys/{gallery}/{name}"))
            r.raise_for_status()
            return r.content

    async def image_delete(self, gallery: str, filename: str) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.post(
                self._url("/image/delete"),
                params={"image": filename, "gallery": gallery},
            )
            r.raise_for_status()

    async def cleanup(self, prefix: str, keep: Optional[str], gallery: str) -> list[str]:
        if not (keep or "").strip():
            raise DeviceError(
                "cleanup: keep is empty (did the preceding upload fail?); "
                "refusing to delete everything"
            )
        images = await self.gallery_images(gallery, 0, CLEANUP_LIST_LIMIT)
        deleted: list[str] = []
        for img in images:
            name = img.get("name", "")
            if name.startswith(prefix) and name != keep:
                await self.image_delete(gallery, name)
                deleted.append(name)
        return deleted

    # --- show / playlists --------------------------------------------------

    async def show(self, body: dict[str, Any]) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.post(self._url("/show"), json=body)
            r.raise_for_status()

    async def show_image(self, gallery: str, image: str) -> None:
        await self.show({"play_type": 0, "image": f"/gallerys/{gallery}/{image}"})

    async def show_gallery(self, gallery: str, duration: int = 30) -> None:
        await self.show({"play_type": 1, "gallery": gallery, "duration": duration})

    async def show_playlist(self, playlist: str) -> None:
        await self.show({"play_type": 2, "playlist": playlist})

    async def show_next(self) -> None:
        await self._post_action("/showNext")

    async def playlist_list(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.get(self._url("/playlist/list"))
            r.raise_for_status()
            return r.json()  # bare top-level array

    async def playlist_get(self, name: str) -> Any:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.get(self._url("/playlist"), params={"name": name})
            r.raise_for_status()
            return r.json()

    async def playlist_put(self, name: str, body: dict[str, Any]) -> None:
        body = dict(body)
        body.setdefault("name", name)
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.put(self._url("/playlist"), json=body)
            r.raise_for_status()

    async def playlist_delete(self, name: str) -> None:
        async with httpx.AsyncClient(timeout=ACTION_TIMEOUT) as c:
            r = await c.delete(self._url("/playlist"), params={"name": name})
            r.raise_for_status()


def normalize_base_url(input_addr: str) -> str:
    """`192.168.1.42`, `192.168.1.42:8080`, `http://host`, `127.0.0.1:18080`
    → `http://host[:port]`."""
    trimmed = input_addr.strip().rstrip("/")
    if trimmed.startswith("http://") or trimmed.startswith("https://"):
        return trimmed
    return f"http://{trimmed}"


def client_for_device(device) -> DeviceClient:
    """Build a client for a `DeviceEntry`, wiring its BLE hint/name."""
    return DeviceClient(
        normalize_base_url(device.lan_ip),
        ble_hint=device.ble_name or "",
        ble_name=device.name or None,
    )
