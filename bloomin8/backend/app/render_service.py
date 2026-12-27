"""Orchestrates one widget render/push end-to-end, reused by both the manual
Widgets-page commands and the scheduler (ported from the desktop
`render_service.rs`):

    fetch data -> render HTML -> headless capture -> (push) wake -> upload_and_show

`now` drives the crypto "updated at" stamp and the countdown day count, so a
scheduler run or a test can inject a fixed clock. Image widgets never reach the
HTML pipeline — the scheduler pushes library originals directly through
`render.process_push_image`.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from . import link, render, storage
from .device import DeviceClient
from .models import WidgetRenderConfig
from .widgets import countdown, crypto, weather


async def render_widget_html(
    req: WidgetRenderConfig, cache_dir: Path, now: datetime
) -> str:
    async with httpx.AsyncClient() as http:
        if req.kind == "crypto":
            return await crypto.render_html(
                http,
                req.symbols or [],
                req.range or "24h",
                cache_dir / "crypto-icons",
                now,
            )
        if req.kind == "weather":
            return await weather.render_html(
                http, req.lat, req.lon, req.city or "", req.force_icon
            )
        if req.kind == "countdown":
            return await countdown.render_html(
                http,
                req.target_date or "",
                req.title or "",
                req.bg_query or "",
                req.bg_photo,
                cache_dir / "countdown-art",
                now.date(),
            )
        raise ValueError("image widgets are pushed directly, not rendered as HTML")


async def render_widget_config(
    req: WidgetRenderConfig,
    panel_width: int,
    panel_height: int,
    cache_dir: Path,
    now: datetime,
    rotate_to_panel: bool,
) -> bytes:
    html = await render_widget_html(req, cache_dir, now)
    return await render.render_html_to_jpeg(
        html, panel_width, panel_height, req.orientation, req.rotate, rotate_to_panel
    )


async def push_widget_config(
    client: DeviceClient,
    req: WidgetRenderConfig,
    cached_panel_size: Optional[tuple[int, int]],
    cache_dir: Path,
    gallery: str,
    now: datetime,
) -> dict[str, Any]:
    """Render then push. The render runs before the device is woken whenever
    the panel size is already cached (see `link.push_rendered`)."""

    async def render_jpeg(w: int, h: int) -> bytes:
        return await render_widget_config(req, w, h, cache_dir, now, rotate_to_panel=True)

    return await link.push_rendered(
        client,
        cached_panel_size,
        render_jpeg,
        req.upload_prefix(),
        gallery,
        now.strftime("%Y%m%d_%H%M%S"),
    )


async def push_image_widget(
    client: DeviceClient,
    req: WidgetRenderConfig,
    cached_panel_size: Optional[tuple[int, int]],
    now: datetime,
    gallery: str,
) -> dict[str, Any]:
    """Image-schedule push: read the library original and size it to the panel
    with the manual push dialog's exact settings, then upload."""
    items = storage.load_library()
    item = next((i for i in items if i.id == req.library_id), None)
    if item is None:
        raise ValueError(f"image {req.library_id!r} is no longer in the library")
    data = storage.library_item_file(item).read_bytes()

    async def render_jpeg(w: int, h: int) -> bytes:
        return render.process_push_image(
            data,
            w,
            h,
            landscape=(req.orientation == "landscape"),
            rotate_cw=True,  # image schedules don't expose direction
            mode=req.mode or "auto",
            border_white=(req.border == "white"),
        )

    return await link.push_rendered(
        client,
        cached_panel_size,
        render_jpeg,
        req.upload_prefix(),
        gallery,
        now.strftime("%Y%m%d_%H%M%S"),
    )
