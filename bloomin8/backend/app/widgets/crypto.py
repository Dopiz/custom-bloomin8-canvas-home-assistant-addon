"""Crypto price dashboard widget — Binance data -> HTML (inline SVG sparkline).

Ports the desktop `widgets/crypto.rs` / reference `render.py`: per-symbol price
card with a dashed-baseline sparkline, 1/2-column grid by symbol count. Coin
icons come from the spothq CDN (cached, lenient — a missing icon degrades to a
lettered fallback rather than failing the render).
"""
from __future__ import annotations

import base64
import math
import re
from datetime import datetime
from pathlib import Path

import httpx

from .. import templates

BINANCE_HOSTS = ["api.binance.com", "api1.binance.com", "api2.binance.com"]
RANGES = {  # range -> (kline interval, number of klines)
    "24h": ("1h", 24),
    "7d": ("4h", 42),
    "30d": ("1d", 30),
}
QUOTE_SUFFIXES = ("USDT", "USDC", "FDUSD", "TUSD")
UP_COLOR, DOWN_COLOR = "#009e3c", "#e11900"
ICON_CDN = "https://raw.githubusercontent.com/spothq/cryptocurrency-icons/master/128/color/{}.png"


async def _binance_get(client: httpx.AsyncClient, path: str, params: dict):
    last_err: Exception | None = None
    for host in BINANCE_HOSTS:
        try:
            r = await client.get(f"https://{host}{path}", params=params, timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # try next mirror
            last_err = e
    raise RuntimeError(f"Binance API failed on all hosts ({path}): {last_err}")


def normalize_symbol(sym: str) -> str:
    sym = sym.strip().upper()
    return sym if sym.endswith(QUOTE_SUFFIXES) else sym + "USDT"


def fmt_price(p: float) -> str:
    if p >= 1000:
        return f"{p:,.0f}"
    if p >= 1:
        return f"{p:,.2f}"
    return f"{p:.4f}"


def sparkline_chart(closes, baseline, accent, w=560, h=160) -> str:
    lo = min(min(closes), baseline)
    hi = max(max(closes), baseline)
    span = (hi - lo) or 1.0
    pad = 8
    n = len(closes)
    pts = [
        (pad + i * (w - 2 * pad) / (n - 1), pad + (hi - c) * (h - 2 * pad) / span)
        for i, c in enumerate(closes)
    ]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pad:.1f},{h - pad:.1f} {line} {w - pad:.1f},{h - pad:.1f}"
    by = pad + (hi - baseline) * (h - 2 * pad) / span
    lx, ly = pts[-1]
    return (
        f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" '
        f'xmlns="http://www.w3.org/2000/svg">'
        f'<polygon points="{area}" fill="#e0e0e0"/>'
        f'<line x1="{pad}" y1="{by:.1f}" x2="{w - pad}" y2="{by:.1f}" stroke="#000" '
        f'stroke-width="2" stroke-dasharray="8 8" vector-effect="non-scaling-stroke"/>'
        f'<polyline points="{line}" fill="none" stroke="#000" stroke-width="3.5" '
        f'stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
        f"</svg>"
        f'<span class="dot" style="left:{lx / w * 100:.2f}%;top:{ly / h * 100:.2f}%;'
        f'background:{accent}"></span>'
    )


async def _icon_html(client: httpx.AsyncClient, base: str, cache_dir: Path) -> str:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{base.lower()}.png"
    if not cached.exists():
        try:
            r = await client.get(ICON_CDN.format(base.lower()), timeout=10)
            r.raise_for_status()
            cached.write_bytes(r.content)
        except Exception:
            return f'<div class="icon fallback">{base[0]}</div>'
    uri = "data:image/png;base64," + base64.b64encode(cached.read_bytes()).decode()
    return f'<img class="icon" src="{uri}">'


async def _build_card(client: httpx.AsyncClient, symbol: str, rng: str, cache_dir: Path) -> str:
    interval, limit = RANGES[rng]
    ticker = await _binance_get(client, "/api/v3/ticker/24hr", {"symbol": symbol})
    klines = await _binance_get(
        client, "/api/v3/klines", {"symbol": symbol, "interval": interval, "limit": limit}
    )
    closes = [float(k[4]) for k in klines]
    range_open = float(klines[0][1])
    price = float(ticker["lastPrice"])
    change = float(ticker["priceChangePercent"])
    up = change >= 0
    accent = UP_COLOR if up else DOWN_COLOR
    base = re.sub(f"({'|'.join(QUOTE_SUFFIXES)})$", "", symbol)
    quote = symbol[len(base):]
    icon = await _icon_html(client, base, cache_dir)
    arrow = "▲" if up else "▼"
    updown = "up" if up else "down"
    return f"""    <div class="card"><div class="card-inner">
      <div class="card-head">
        <div class="symbol-wrap">{icon}<div class="symbol">{base} <small>/ {quote}</small></div></div>
        <div class="badge {updown}">{arrow} {abs(change):.2f}%<span class="tf">24H</span></div>
      </div>
      <div class="price"><span class="cur">$</span>{fmt_price(price)}</div>
      <div class="chart">{sparkline_chart(closes, range_open, accent)}</div>
      <div class="range-row"><span>L ${fmt_price(min(closes))}</span><span>H ${fmt_price(max(closes))}</span></div>
    </div></div>"""


async def render_html(
    client: httpx.AsyncClient,
    symbols: list[str],
    rng: str,
    cache_dir: Path,
    now: datetime,
) -> str:
    if rng not in RANGES:
        raise ValueError(f"invalid crypto range {rng!r} (expected 24h/7d/30d)")
    normalized = [normalize_symbol(s) for s in symbols if s.strip()]
    if not normalized:
        raise ValueError("at least one crypto symbol is required")

    cards = "\n".join([await _build_card(client, s, rng, cache_dir) for s in normalized])
    n = len(normalized)
    cols_portrait = 1 if n <= 3 else 2
    cols_landscape = n if n <= 3 else math.ceil(n / 2)

    template = templates.load_template("crypto-template.html")
    return templates.render(
        template,
        {
            "CARDS": cards,
            "COLS_PORTRAIT": str(cols_portrait),
            "COLS_LANDSCAPE": str(cols_landscape),
            "RANGE_LABEL": rng.upper(),
            "UPDATED_AT": now.strftime("%Y-%m-%d %H:%M"),
        },
    )
