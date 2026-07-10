"""HTML -> headless Chromium screenshot -> JPEG, sized for the e-ink panel.

Ports the desktop capture pipeline (`capture.rs`) / the Python reference
`eink_render.py`:

- The panel is portrait-native (width < height, default 1200x1600).
- A **portrait** widget renders at native portrait size.
- A **landscape** widget renders at swapped dimensions (max x min), then — for
  a push (`rotate_to_panel=True`) — the bitmap is rotated back to portrait
  native so the uploaded JPEG is exactly `panel_width x panel_height`. For a
  preview (`rotate_to_panel=False`) the upright landscape render is returned
  as-is, so it previews the right way up.

Chromium executable path comes from `CHROMIUM_PATH` (HA add-on uses the system
chromium); unset falls back to Playwright's bundled browser.
"""
from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path

from PIL import Image

DEFAULT_W, DEFAULT_H = 1200, 1600
JPEG_QUALITY = 92


def resolve_render_size(orientation: str, width: int, height: int) -> tuple[int, int]:
    if orientation == "landscape":
        return max(width, height), min(width, height)
    return min(width, height), max(width, height)


async def _screenshot_png(html: str, render_w: int, render_h: int) -> bytes:
    from playwright.async_api import async_playwright

    tmp = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False)
    try:
        tmp.write(html)
        tmp.close()
        launch_kwargs: dict = {}
        chromium_path = os.environ.get("CHROMIUM_PATH")
        if chromium_path:
            launch_kwargs["executable_path"] = chromium_path
        async with async_playwright() as p:
            browser = await p.chromium.launch(**launch_kwargs)
            page = await browser.new_page(
                viewport={"width": render_w, "height": render_h},
                device_scale_factor=1,
            )
            await page.goto(f"file://{tmp.name}")
            png = await page.screenshot()
            await browser.close()
        return png
    finally:
        Path(tmp.name).unlink(missing_ok=True)


async def render_html_to_jpeg(
    html: str,
    panel_width: int,
    panel_height: int,
    orientation: str,
    rotate: str,
    rotate_to_panel: bool,
) -> bytes:
    """Render `html` and return panel-ready JPEG bytes."""
    render_w, render_h = resolve_render_size(orientation, panel_width, panel_height)
    png = await _screenshot_png(html, render_w, render_h)
    img = Image.open(io.BytesIO(png)).convert("RGB")

    if orientation == "landscape" and rotate_to_panel:
        # Rotate the upright landscape bitmap back to portrait-native pixels.
        img = img.transpose(
            Image.Transpose.ROTATE_270 if rotate == "cw" else Image.Transpose.ROTATE_90
        )

    out = io.BytesIO()
    img.save(out, "JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


def process_push_image(
    data: bytes,
    panel_width: int,
    panel_height: int,
    landscape: bool,
    rotate_cw: bool,
    mode: str,
    border_white: bool,
) -> bytes:
    """Fit a source image onto the panel per the display settings, returning a
    panel-sized JPEG. Ports `commands::process_push_image`.

    - `landscape`: compose on a swapped-size canvas, then rotate the bitmap back
      to portrait-native.
    - `mode`: "fill" covers (center-crop), "fit" contains (padded with border),
      "auto" fills a portrait-ish source and fits a landscape-ish one.
    """
    img = Image.open(io.BytesIO(data)).convert("RGB")
    iw, ih = max(img.width, 1), max(img.height, 1)
    cw, ch = (panel_height, panel_width) if landscape else (panel_width, panel_height)

    if mode == "fill":
        fill = True
    elif mode == "fit":
        fill = False
    else:  # auto: portrait source fills, landscape source fits
        fill = ih >= iw

    if fill:
        scale = max(cw / iw, ch / ih)
        rw = max(round(iw * scale), cw)
        rh = max(round(ih * scale), ch)
        resized = img.resize((rw, rh), Image.Resampling.LANCZOS)
        left = (rw - cw) // 2
        top = (rh - ch) // 2
        composed = resized.crop((left, top, left + cw, top + ch))
    else:
        color = (255, 255, 255) if border_white else (0, 0, 0)
        canvas = Image.new("RGB", (cw, ch), color)
        scale = min(cw / iw, ch / ih)
        rw = min(max(round(iw * scale), 1), cw)
        rh = min(max(round(ih * scale), 1), ch)
        resized = img.resize((rw, rh), Image.Resampling.LANCZOS)
        canvas.paste(resized, ((cw - rw) // 2, (ch - rh) // 2))
        composed = canvas

    if landscape:
        # PIL ROTATE_270 == a 90° clockwise turn (matches Rust imageops::rotate90).
        composed = composed.transpose(
            Image.Transpose.ROTATE_270 if rotate_cw else Image.Transpose.ROTATE_90
        )

    out = io.BytesIO()
    composed.save(out, "JPEG", quality=JPEG_QUALITY)
    return out.getvalue()
