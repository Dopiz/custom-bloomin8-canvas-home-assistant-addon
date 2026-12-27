"""Battery-friendly connection policy for the Canvas (port of the desktop
`src-tauri/src/device/link.rs`).

The Canvas is a sleepy, battery-powered device: it drops off Wi-Fi after
`max_idle` seconds without traffic, and **any HTTP request resets that timer**.
So the cheapest request is the one never sent. Everything that talks to the
device follows three rules owned by this module:

1. **Last-known state, not live state.** Every `/deviceInfo` the add-on happens
   to receive is persisted as a snapshot (`device_state.json`). Passive UI (page
   load, navigation, previews needing the panel size) reads the snapshot and
   sends nothing.
2. **Side-effect-free liveness.** "Is it awake?" is a bare TCP connect
   (`DeviceClient.is_reachable`), never an HTTP request. A live `/deviceInfo`
   is fetched only on an explicit user refresh, and only if the TCP probe says
   the device is already awake — a sleeping device is never woken for status.
3. **Shortest possible wake window.** A push does all slow work (data fetch,
   render, capture) *before* waking the device, using the cached panel size,
   then does wake -> upload -> verify in one burst (`push_rendered`). Pushes to
   one device are serialized (`lock_device`) so overlapping runs never
   double-wake it.

`now_unix` is injected so the logic stays deterministic under test.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable, Optional

from . import storage
from .device import DeviceClient

SNAPSHOT_FILE = "device_state.json"

# Budget for the TCP liveness probe. An awake device on the LAN completes the
# handshake in milliseconds; a sleeping one never answers.
PROBE_TIMEOUT = 1.5


# --- snapshot store (best-effort: a lost cache costs one request, never an error)


def _load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads((storage.data_dir() / SNAPSHOT_FILE).read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: dict[str, dict[str, Any]]) -> None:
    p = storage.data_dir() / SNAPSHOT_FILE
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2))
    except OSError:
        pass


def get_snapshot(device_id: str) -> Optional[dict[str, Any]]:
    """`{"info": <deviceInfo>, "seen_at": <unix seconds>}` or None."""
    return _load().get(device_id)


def record(device_id: str, info: dict[str, Any], now_unix: int) -> None:
    data = _load()
    data[device_id] = {"info": info, "seen_at": now_unix}
    _save(data)


def forget(device_id: str) -> None:
    data = _load()
    if data.pop(device_id, None) is not None:
        _save(data)


def cached_panel_size(device_id: str) -> Optional[tuple[int, int]]:
    """Panel size from the last time this device answered — no request sent."""
    snap = get_snapshot(device_id)
    try:
        return int(snap["info"]["width"]), int(snap["info"]["height"])  # type: ignore[index]
    except (TypeError, KeyError, ValueError):
        return None


# --- status ----------------------------------------------------------------


async def status(
    client: DeviceClient,
    device_id: str,
    refresh: bool,
    now_unix: int,
    probe_timeout: float = PROBE_TIMEOUT,
) -> dict[str, Any]:
    """Resolve a device's status without ever waking it.

    Returns `{"info", "seen_at", "reachable"}`:
    - asleep/unreachable: the cached snapshot, no HTTP sent;
    - awake and `refresh` (explicit user action), or awake with nothing cached:
      one `GET /deviceInfo`, stored as the new snapshot;
    - awake, cached, not `refresh`: the cached snapshot, no HTTP sent — the
      idle timer is left alone so the device can sleep on schedule.
    """
    cached = get_snapshot(device_id)
    reachable = await client.is_reachable(probe_timeout)

    if reachable and (refresh or cached is None):
        try:
            info = await client.info()
        except Exception:
            # Port open but HTTP not answering (mid-boot / going to sleep).
            reachable = False
        else:
            record(device_id, info, now_unix)
            return {"info": info, "seen_at": now_unix, "reachable": True}

    return {
        "info": cached["info"] if cached else None,
        "seen_at": cached["seen_at"] if cached else None,
        "reachable": reachable,
    }


# --- push ------------------------------------------------------------------

_locks: dict[str, asyncio.Lock] = {}


def lock_device(device_id: str) -> asyncio.Lock:
    """Per-device operation lock. Hold it for the whole of a push so a scheduled
    run and a manual push queue up instead of racing two BLE wakes and two
    uploads at the single-tasking firmware."""
    return _locks.setdefault(device_id, asyncio.Lock())


async def push_rendered(
    client: DeviceClient,
    cached_size: Optional[tuple[int, int]],
    render: Callable[[int, int], Awaitable[bytes]],
    prefix: str,
    gallery: str,
    timestamp: str,
) -> dict[str, Any]:
    """Push an image with the shortest possible device-awake window.

    `render(width, height)` produces the panel-ready JPEG and may be slow. When
    the panel size is already known (`cached_size`) it runs **before** the
    device is woken, so the device is only awake for wake -> upload -> verify.
    With no cached size (first ever contact) the device is woken first to learn
    its dimensions. If the device reports a different size than the cache, the
    image is re-rendered once at the real size.

    Returns `upload_and_show`'s `{"filename", "gallery", "info"}`.
    """
    if cached_size is not None:
        jpeg = await render(*cached_size)
        info = await client.wake_if_needed()
        actual = (int(info["width"]), int(info["height"]))
        if actual != cached_size:
            jpeg = await render(*actual)
    else:
        info = await client.wake_if_needed()
        jpeg = await render(int(info["width"]), int(info["height"]))
    return await client.upload_and_show(jpeg, prefix, gallery, timestamp)
