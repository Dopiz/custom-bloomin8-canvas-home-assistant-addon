"""IP geolocation + reverse geocoding for the Weather widget's location helpers
(ports `commands.rs::{ip_geolocation, reverse_geocode}`). Both use free, key-less
services and are best-effort."""
from __future__ import annotations

import httpx


async def ip_geolocation() -> dict:
    async with httpx.AsyncClient(timeout=8) as c:
        r = await c.get("http://ip-api.com/json/?fields=status,message,lat,lon,city")
        r.raise_for_status()
        body = r.json()
    if body.get("status") != "success":
        raise RuntimeError(body.get("message") or "location lookup failed")
    if body.get("lat") is None or body.get("lon") is None:
        raise RuntimeError("location response was missing coordinates")
    return {"lat": body["lat"], "lon": body["lon"], "city": body.get("city") or ""}


async def reverse_geocode(lat: float, lon: float) -> str:
    async with httpx.AsyncClient(timeout=8) as c:
        r = await c.get(
            "https://api.bigdatacloud.net/data/reverse-geocode-client",
            params={"latitude": lat, "longitude": lon, "localityLanguage": "en"},
        )
        r.raise_for_status()
        body = r.json()
    # Prefer the most specific name (city -> locality -> subdivision).
    for key in ("city", "locality", "principalSubdivision"):
        val = (body.get(key) or "").strip()
        if val:
            return val
    return ""
