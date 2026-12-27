"""FastAPI router for the whole `/api` surface (contract in PLAN.md).

Every device-control endpoint re-reads config, builds a fresh `DeviceClient` for
the active device, and performs a single operation — no long-lived client
(matching the desktop's per-command model). Errors surface as
`{"detail": "<human message>"}` via the exception handlers in `main.py`.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from . import ble, geo, link, render, render_service, storage
from .device import DeviceClient, DeviceError, client_for_device
from .models import (
    AppConfig,
    DeviceSettingsUpdate,
    GalleryCreateBody,
    HistoryEntry,
    LibraryItem,
    PushImageRequest,
    Schedule,
    ShowGalleryBody,
    ShowImageBody,
    ShowPlaylistBody,
    WidgetRenderConfig,
)

router = APIRouter(prefix="/api")

NO_DEVICE = "no device configured yet — save the connection settings first"


def _active_client() -> DeviceClient:
    config = storage.load_config()
    device = config.active_device()
    if device is None:
        raise ValueError(NO_DEVICE)
    if not device.lan_ip.strip():
        raise ValueError("device LAN IP is empty — save the connection settings first")
    return client_for_device(device)


def _active_target() -> tuple[str, DeviceClient]:
    """The active device's id together with its client — for endpoints that
    also read/write that device's cached status snapshot."""
    config = storage.load_config()
    device = config.active_device()
    if device is None:
        raise ValueError(NO_DEVICE)
    return device.id, _active_client()


def _active_device_id() -> str:
    config = storage.load_config()
    device = config.active_device()
    if device and storage.is_safe_component(device.id):
        return device.id
    return "default"


# --- config & device -------------------------------------------------------


@router.get("/config", response_model=AppConfig)
async def get_config() -> AppConfig:
    return storage.load_config()


@router.put("/config", status_code=204)
async def put_config(config: AppConfig) -> Response:
    storage.save_config(config)
    return Response(status_code=204)


@router.get("/device/status")
async def device_status(refresh: bool = False) -> dict:
    """The active device's status, **never waking it** and sending as little as
    possible (see `link.status`): a sleeping device answers from the cached
    snapshot; `refresh=true` (the user pressed Refresh, or an action just
    changed something) fetches one live `/deviceInfo` only if the device is
    already awake."""
    device_id, client = _active_target()
    return await link.status(client, device_id, refresh, int(time.time()))


@router.post("/device/wake")
async def device_wake() -> dict:
    """Explicit user wake: BLE pulse if needed, then the fresh status (the
    `/deviceInfo` that proved it awake doubles as the new snapshot)."""
    device_id, client = _active_target()
    async with link.lock_device(device_id):
        info = await client.wake_if_needed()
    now = int(time.time())
    link.record(device_id, info, now)
    return {"info": info, "seen_at": now, "reachable": True}


@router.post("/device/sleep", status_code=204)
async def device_sleep() -> Response:
    await _active_client().sleep()
    return Response(status_code=204)


@router.post("/device/reboot", status_code=204)
async def device_reboot() -> Response:
    await _active_client().reboot()
    return Response(status_code=204)


@router.post("/device/clear", status_code=204)
async def device_clear() -> Response:
    await _active_client().clear_screen()
    return Response(status_code=204)


@router.put("/device/settings", status_code=204)
async def device_settings(settings: DeviceSettingsUpdate) -> Response:
    await _active_client().set_settings(settings.model_dump())
    return Response(status_code=204)


@router.get("/ble/scan")
async def ble_scan(hint: str = "") -> list[dict]:
    # Never errors — empty list means "nothing found".
    return await ble.ble_scan(hint)


# --- galleries & playlists -------------------------------------------------


@router.get("/galleries")
async def galleries() -> list[dict]:
    return await _active_client().gallery_list()


@router.post("/galleries", status_code=204)
async def gallery_create(body: GalleryCreateBody) -> Response:
    await _active_client().gallery_create(body.name)
    return Response(status_code=204)


@router.delete("/galleries/{name}", status_code=204)
async def gallery_delete(name: str) -> Response:
    await _active_client().gallery_delete(name)
    return Response(status_code=204)


@router.get("/galleries/{gallery}/images")
async def gallery_images(gallery: str, offset: int = 0, limit: int = 50) -> list[dict]:
    return await _active_client().gallery_images(gallery, offset, limit)


@router.delete("/galleries/{gallery}/images/{name}", status_code=204)
async def image_delete(gallery: str, name: str) -> Response:
    await _active_client().image_delete(gallery, name)
    return Response(status_code=204)


@router.get("/galleries/{gallery}/images/{name}/bytes")
async def image_bytes(gallery: str, name: str) -> Response:
    if not storage.is_safe_component(gallery) or not storage.is_safe_component(name):
        raise ValueError("invalid gallery or image name")
    # Disk cache: filenames are never reused, so bytes are immutable.
    cache_file = storage.image_cache_file(_active_device_id(), gallery, name)
    if cache_file.exists():
        return Response(content=cache_file.read_bytes(), media_type="image/jpeg")
    data = await _active_client().image_bytes(gallery, name)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(data)
    return Response(content=data, media_type="image/jpeg")


@router.post("/show", status_code=204)
async def show_image(body: ShowImageBody) -> Response:
    await _active_client().show_image(body.gallery, body.image)
    return Response(status_code=204)


@router.post("/show/gallery", status_code=204)
async def show_gallery(body: ShowGalleryBody) -> Response:
    await _active_client().show_gallery(body.gallery)
    return Response(status_code=204)


@router.post("/show/playlist", status_code=204)
async def show_playlist(body: ShowPlaylistBody) -> Response:
    await _active_client().show_playlist(body.playlist)
    return Response(status_code=204)


@router.post("/show/next", status_code=204)
async def show_next() -> Response:
    await _active_client().show_next()
    return Response(status_code=204)


@router.get("/playlists")
async def playlists() -> list[dict]:
    return await _active_client().playlist_list()


@router.get("/playlists/{name}")
async def playlist_get(name: str):
    return await _active_client().playlist_get(name)


@router.put("/playlists/{name}", status_code=204)
async def playlist_put(name: str, body: dict) -> Response:
    await _active_client().playlist_put(name, body)
    return Response(status_code=204)


@router.delete("/playlists/{name}", status_code=204)
async def playlist_delete(name: str) -> Response:
    await _active_client().playlist_delete(name)
    return Response(status_code=204)


# --- local library ---------------------------------------------------------

_EXT_BY_MIME = {
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
    "image/tiff": "tiff",
    "image/jpeg": "jpg",
}
_MIME_BY_EXT = {v: k for k, v in _EXT_BY_MIME.items()}


@router.get("/library", response_model=list[LibraryItem])
async def library_list() -> list[LibraryItem]:
    return storage.load_library()


@router.post("/library", response_model=LibraryItem)
async def library_add(file: UploadFile = File(...)) -> LibraryItem:
    data = await file.read()
    ext = _EXT_BY_MIME.get(file.content_type or "", None)
    if ext is None:
        # Fall back to the uploaded filename's extension, else jpg.
        suffix = Path(file.filename or "").suffix.lower().lstrip(".")
        ext = suffix if suffix in _MIME_BY_EXT else "jpg"
    item = LibraryItem(
        id=uuid.uuid4().hex,
        name=(file.filename or "image").strip() or "image",
        added=int(datetime.now().timestamp() * 1000),
        ext=ext,
    )
    storage.library_dir().mkdir(parents=True, exist_ok=True)
    storage.library_item_file(item).write_bytes(data)
    items = storage.load_library()
    items.insert(0, item)
    storage.save_library(items)
    return item


@router.delete("/library/{item_id}", status_code=204)
async def library_delete(item_id: str) -> Response:
    items = storage.load_library()
    remaining = []
    for it in items:
        if it.id == item_id:
            storage.library_item_file(it).unlink(missing_ok=True)
        else:
            remaining.append(it)
    storage.save_library(remaining)
    return Response(status_code=204)


@router.get("/library/{item_id}/bytes")
async def library_bytes(item_id: str) -> Response:
    item = next((i for i in storage.load_library() if i.id == item_id), None)
    if item is None:
        raise ValueError("image not found in library")
    media = _MIME_BY_EXT.get(item.ext, "image/jpeg")
    return Response(content=storage.library_item_file(item).read_bytes(), media_type=media)


@router.post("/push/image")
async def push_image(req: PushImageRequest) -> dict:
    item = next((i for i in storage.load_library() if i.id == req.library_id), None)
    if item is None:
        raise ValueError(f"image {req.library_id!r} is no longer in the library")
    device_id, client = _active_target()
    data = storage.library_item_file(item).read_bytes()

    async def render_jpeg(pw: int, ph: int) -> bytes:
        return render.process_push_image(
            data,
            pw,
            ph,
            landscape=(req.orientation == "landscape"),
            rotate_cw=(req.rotate != "ccw"),
            mode=req.mode,
            border_white=(req.border == "white"),
        )

    async with link.lock_device(device_id):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        outcome = await link.push_rendered(
            client,
            link.cached_panel_size(device_id),
            render_jpeg,
            "photo",
            "default",
            timestamp,
        )
    link.record(device_id, outcome["info"], int(time.time()))
    return {"filename": outcome["filename"]}


# --- widgets & geo ---------------------------------------------------------


def _preview_panel_size() -> tuple[int, int]:
    """Panel size from the active device's cached snapshot (default before it
    has ever answered). Never contacts the device — previews must not keep a
    battery-powered panel awake."""
    device = storage.load_config().active_device()
    size = link.cached_panel_size(device.id) if device else None
    return size or (render.DEFAULT_W, render.DEFAULT_H)


@router.post("/widgets/preview")
async def widgets_preview(req: WidgetRenderConfig) -> Response:
    pw, ph = _preview_panel_size()
    # Preview shows the upright render (rotate_to_panel=False).
    jpeg = await render_service.render_widget_config(
        req, pw, ph, storage.widget_cache_dir(), datetime.now(), rotate_to_panel=False
    )
    return Response(content=jpeg, media_type="image/jpeg")


@router.post("/widgets/push")
async def widgets_push(req: WidgetRenderConfig) -> dict:
    device_id, client = _active_target()
    async with link.lock_device(device_id):
        cached_size = link.cached_panel_size(device_id)
        now = datetime.now()
        if req.kind == "image":
            outcome = await render_service.push_image_widget(
                client, req, cached_size, now, "default"
            )
        else:
            outcome = await render_service.push_widget_config(
                client, req, cached_size, storage.widget_cache_dir(), "default", now
            )
    link.record(device_id, outcome["info"], int(time.time()))
    return {"filename": outcome["filename"]}


@router.get("/geo/ip")
async def geo_ip() -> dict:
    return await geo.ip_geolocation()


@router.get("/geo/reverse")
async def geo_reverse(lat: float, lon: float) -> dict:
    return {"city": await geo.reverse_geocode(lat, lon)}


# --- schedules & history ---------------------------------------------------


@router.get("/schedules", response_model=list[Schedule])
async def schedules_list() -> list[Schedule]:
    return storage.load_schedules()


@router.post("/schedules", response_model=Schedule)
async def schedule_save(request: Request, schedule: Schedule) -> Schedule:
    # Validate cron up front so a bad expression is a 400, not a silent no-op.
    from .scheduler import parse_cron

    parse_cron(schedule.cron)
    items = storage.load_schedules()
    for i, existing in enumerate(items):
        if existing.id == schedule.id:
            items[i] = schedule
            break
    else:
        items.append(schedule)
    storage.save_schedules(items)
    request.app.state.scheduler.reload()
    return schedule


@router.delete("/schedules/{schedule_id}", status_code=204)
async def schedule_delete(request: Request, schedule_id: str) -> Response:
    items = [s for s in storage.load_schedules() if s.id != schedule_id]
    storage.save_schedules(items)
    request.app.state.scheduler.reload()
    return Response(status_code=204)


@router.post("/schedules/{schedule_id}/run", response_model=HistoryEntry)
async def schedule_run(request: Request, schedule_id: str) -> HistoryEntry:
    return await request.app.state.scheduler.run_now(schedule_id)


@router.get("/history", response_model=list[HistoryEntry])
async def history(limit: int = 200) -> list[HistoryEntry]:
    return storage.read_history(limit)
