"""In-process FastAPI mock of a Bloomin8 Canvas device, for pytest + local e2e.

Reproduces the endpoints `DeviceClient` talks to, including the firmware quirks
the real client must cope with (ported from the desktop `device/mock.rs`):

- **Filename-cache bug**: the content served for a filename is pinned to the
  FIRST upload of that name; deleting + re-uploading the same name does not
  refresh it. `image_delete` deliberately never clears `content_cache`.
- **Sleep**: while asleep, every request hangs forever (approximating a device
  that dropped off the LAN), so a client with a timeout observes a timeout.

Run standalone::

    uv run uvicorn app.mock_device:app --host 0.0.0.0 --port 18080
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import FastAPI, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse


class MockState:
    def __init__(self) -> None:
        self.width = 1200
        self.height = 1600
        self.battery = 80
        self.max_idle = 120
        self.sleep_duration = 86_400
        self.idx_wake_sens = 0
        self.name = "Bloomin8"
        self.gallery = "default"
        self.current_image: Optional[str] = None
        self.status = 100
        self.msg = "Ready"
        self.asleep = False
        # (gallery, filename) present now, in upload order (listing/delete only).
        self.gallery_files: list[tuple[str, str]] = []
        # (gallery, filename) -> bytes from the FIRST upload; never cleared.
        self.content_cache: dict[tuple[str, str], bytes] = {}
        self.suppress_next_image_update = False
        self.galleries: list[str] = ["default"]
        self.playlists: dict[str, Any] = {}
        self.now_playing: Optional[str] = None
        self.hits: dict[str, int] = {}

    def bump(self, key: str) -> None:
        self.hits[key] = self.hits.get(key, 0) + 1

    def hit_count(self, key: str) -> int:
        return self.hits.get(key, 0)

    def gallery_file_names(self, gallery: str) -> list[str]:
        return [name for (g, name) in self.gallery_files if g == gallery]


def create_app(state: Optional[MockState] = None) -> FastAPI:
    state = state or MockState()
    app = FastAPI()
    app.state.mock = state

    @app.middleware("http")
    async def sleep_gate(request: Request, call_next):
        if state.asleep:
            # Hang forever, like a device that dropped off the network.
            await asyncio.Event().wait()
        return await call_next(request)

    @app.get("/deviceInfo")
    async def device_info():
        state.bump("deviceInfo")
        return {
            "width": state.width,
            "height": state.height,
            "battery": state.battery,
            "image": state.current_image,
            "gallery": state.gallery,
            "max_idle": state.max_idle,
            "sleep_duration": state.sleep_duration,
            "idx_wake_sens": state.idx_wake_sens,
            "name": state.name,
            "now_playing": state.now_playing,
        }

    @app.get("/state")
    async def get_state():
        state.bump("state")
        return {"status": state.status, "msg": state.msg}

    @app.get("/whistle")
    async def whistle():
        state.bump("whistle")
        return {"ok": True}

    @app.post("/sleep")
    async def sleep():
        state.bump("sleep")
        state.asleep = True
        return {"ok": True}

    @app.post("/reboot")
    async def reboot():
        state.bump("reboot")
        return {"ok": True}

    @app.post("/clearScreen")
    async def clear_screen():
        state.bump("clearScreen")
        state.current_image = None
        state.status = 100
        state.msg = "Ready"
        return {"ok": True}

    @app.post("/settings")
    async def settings(body: dict = None):
        state.bump("settings")
        body = body or {}
        name = body.get("name")
        if name is not None and len(name) > 16:
            return JSONResponse({"status": "fail", "msg": "NAME_TOO_LONG"}, status_code=400)
        for field in ("name", "sleep_duration", "max_idle", "idx_wake_sens"):
            if body.get(field) is not None:
                setattr(state, field, body[field])
        return {"ok": True}

    @app.post("/upload")
    async def upload(
        image: UploadFile = File(...),
        filename: str = Query(...),
        gallery: str = Query("default"),
        show_now: int = Query(1),
    ):
        state.bump("upload")
        data = await image.read()
        key = (gallery, filename)
        # First upload of a name wins content-wise (firmware caching bug).
        state.content_cache.setdefault(key, data)
        if key not in state.gallery_files:
            state.gallery_files.append(key)
        if show_now != 0:
            if state.suppress_next_image_update:
                state.suppress_next_image_update = False
            else:
                state.current_image = f"/gallerys/{gallery}/{filename}"
                state.gallery = gallery
            state.status = 100
            state.msg = "Ready"
        return {"ok": True}

    @app.post("/image/delete")
    async def image_delete(image: str = Query(...), gallery: str = Query("default")):
        state.bump("imageDelete")
        key = (gallery, image)
        state.gallery_files = [k for k in state.gallery_files if k != key]
        # content_cache intentionally left untouched.
        return {"ok": True}

    @app.get("/gallery")
    async def gallery(gallery_name: str = Query(...), offset: int = 0, limit: int = 50):
        state.bump("gallery")
        names = [name for (g, name) in state.gallery_files if g == gallery_name]
        total = len(names)
        page = [{"name": n} for n in names[offset : offset + limit]]
        return {"data": page, "total": total}

    @app.put("/gallery")
    async def gallery_create(name: str = Query(...)):
        state.bump("galleryCreate")
        if name not in state.galleries:
            state.galleries.append(name)
        return {"ok": True}

    @app.delete("/gallery")
    async def gallery_delete(name: str = Query(...)):
        state.bump("galleryDelete")
        state.galleries = [g for g in state.galleries if g != name]
        state.gallery_files = [k for k in state.gallery_files if k[0] != name]
        return {"ok": True}

    @app.get("/gallery/list")
    async def gallery_list():
        state.bump("galleryList")
        # Bare top-level array (verified against firmware 1.8.35).
        return [{"name": n} for n in state.galleries]

    @app.get("/gallerys/{gallery}/{name}")
    async def gallery_image_bytes(gallery: str, name: str):
        state.bump("imageBytes")
        data = state.content_cache.get((gallery, name))
        if data is None:
            return Response(status_code=404)
        return Response(content=data, media_type="image/jpeg")

    @app.post("/show")
    async def show(body: dict):
        state.bump("show")
        state.status = 100
        state.msg = "Ready"
        pt = body.get("play_type")
        if pt == 0:
            image = body.get("image", "")
            state.current_image = image
            state.now_playing = f"image:{image}"
        elif pt == 1:
            g = body.get("gallery", "")
            state.gallery = g
            state.current_image = None
            state.now_playing = f"gallery:{g}"
        elif pt == 2:
            pl = body.get("playlist", "")
            state.current_image = None
            state.now_playing = f"playlist:{pl}"
        return {"ok": True}

    @app.post("/showNext")
    async def show_next():
        state.bump("showNext")
        return {"ok": True}

    @app.get("/playlist/list")
    async def playlist_list():
        state.bump("playlistList")
        return [{"name": n} for n in state.playlists]

    @app.get("/playlist")
    async def playlist_get(name: str = Query(...)):
        state.bump("playlistGet")
        return state.playlists.get(name, {})

    @app.put("/playlist")
    async def playlist_put(body: dict):
        state.bump("playlistPut")
        name = body.get("name", "")
        state.playlists[name] = body
        return {"ok": True}

    @app.delete("/playlist")
    async def playlist_delete(name: str = Query(...)):
        state.bump("playlistDelete")
        state.playlists.pop(name, None)
        return {"ok": True}

    return app


# Module-level app for `uvicorn app.mock_device:app`.
state = MockState()
app = create_app(state)
