"""Countdown (or days-since) widget — Met Museum public-domain art background.

Ports the desktop `widgets/countdown.rs` / reference `countdown.py`: the day
count picks a public-domain painting deterministically (stable within a day,
rotates daily), cached to disk so offline runs keep working. A user-supplied
`bg_photo` (data URL) skips the network entirely.
"""
from __future__ import annotations

import base64
from datetime import date
from pathlib import Path

import httpx

from .. import templates

MET_SEARCH = "https://collectionapi.metmuseum.org/public/collection/v1/search"
MET_OBJECT = "https://collectionapi.metmuseum.org/public/collection/v1/objects/{}"

# The Met's WAF returns 403 to requests carrying httpx's default
# ``python-httpx/x.y`` User-Agent (regardless of query), so present a normal
# browser UA on every Met request (search, object detail, image download).
_MET_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


async def _fetch_background(
    client: httpx.AsyncClient, query: str, pick: int, cache_dir: Path
) -> tuple[bytes, str]:
    """Return (image bytes, credit line). Falls back to any cached artwork when
    the API is unreachable."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        ids: list = []
        # Prefer artist-name matches; fall back to full-text search.
        for artist_only in ("true", "false"):
            r = await client.get(
                MET_SEARCH,
                params={
                    "q": query,
                    "hasImages": "true",
                    "medium": "Paintings",
                    "artistOrCulture": artist_only,
                },
                headers=_MET_HEADERS,
                timeout=15,
            )
            r.raise_for_status()
            ids = (r.json().get("objectIDs") or [])[:60]
            if ids:
                break
        if not ids:
            raise RuntimeError(f"no artwork found for {query!r}")

        for offset in range(min(len(ids), 12)):
            oid = ids[(pick + offset) % len(ids)]
            cached = cache_dir / f"met_{oid}.jpg"
            credit_file = cached.with_suffix(".txt")
            if not cached.exists():
                meta = (
                    await client.get(
                        MET_OBJECT.format(oid), headers=_MET_HEADERS, timeout=15
                    )
                ).json()
                if not (meta.get("isPublicDomain") and meta.get("primaryImageSmall")):
                    continue
                img = await client.get(
                    meta["primaryImageSmall"], headers=_MET_HEADERS, timeout=30
                )
                img.raise_for_status()
                cached.write_bytes(img.content)
                credit_file.write_text(
                    " — ".join(
                        x for x in (meta.get("title"), meta.get("artistDisplayName")) if x
                    )
                )
            credit = credit_file.read_text() if credit_file.exists() else ""
            return cached.read_bytes(), credit
        raise RuntimeError(f"no public-domain image among results for {query!r}")
    except Exception as e:
        fallback = sorted(cache_dir.glob("*.jpg"))
        if fallback:
            return fallback[pick % len(fallback)].read_bytes(), ""
        raise RuntimeError(f"artwork API failed and no cached backgrounds available: {e}")


def _decode_data_url(data_url: str) -> tuple[bytes, str]:
    mime = "image/jpeg"
    if data_url.startswith("data:"):
        head = data_url[5:].split(";", 1)[0]
        if head:
            mime = head
    b64 = data_url.rsplit(",", 1)[-1]
    return base64.b64decode(b64), mime


async def render_html(
    client: httpx.AsyncClient,
    target_date: str,
    title: str,
    bg_query: str,
    bg_photo: str | None,
    cache_dir: Path,
    today: date,
) -> str:
    try:
        target = date.fromisoformat(target_date)
    except ValueError as e:
        raise ValueError(f"invalid target_date {target_date!r} (expected YYYY-MM-DD): {e}")
    days = (target - today).days
    label = "days until" if days >= 0 else "days since"

    if bg_photo:
        bg_bytes, mime = _decode_data_url(bg_photo)
        credit = ""
    else:
        bg_bytes, credit = await _fetch_background(client, bg_query, abs(days), cache_dir)
        mime = "image/jpeg"
    bg_uri = f"data:{mime};base64,{base64.b64encode(bg_bytes).decode()}"

    template = templates.load_template("countdown-template.html")
    return templates.render(
        template,
        {
            "BG_URI": bg_uri,
            "DAYS": str(abs(days)),
            "LABEL": label,
            "TITLE": title,
            "DATE": f"{target:%B} {target.day}, {target.year}",
            "CREDIT": credit,
        },
    )
