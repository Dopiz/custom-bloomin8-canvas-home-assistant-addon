"""Today's-weather widget — Open-Meteo data -> HTML.

Ports the desktop `widgets/weather.rs`: current conditions up top plus a 5-slot
outlook every 2 hours anchored at the current hour (first slot = "Now"). The
background gradient theme is keyed off the weather condition group, not the
clock. Icons are template-defined SVG `<use>` refs (no image fetch).
"""
from __future__ import annotations

from datetime import datetime

import httpx

from .. import templates

API_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_STEP_HOURS = 2

# WMO weather code -> (display label, SVG icon group in the template).
WMO = {
    0: ("Clear Sky", "clear"),
    1: ("Mainly Clear", "clear"),
    2: ("Partly Cloudy", "partly"),
    3: ("Overcast", "overcast"),
    45: ("Fog", "fog"),
    48: ("Rime Fog", "fog"),
    51: ("Light Drizzle", "drizzle"),
    53: ("Drizzle", "drizzle"),
    55: ("Heavy Drizzle", "drizzle"),
    56: ("Freezing Drizzle", "drizzle"),
    57: ("Freezing Drizzle", "drizzle"),
    61: ("Light Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    66: ("Freezing Rain", "rain"),
    67: ("Freezing Rain", "rain"),
    71: ("Light Snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy Snow", "snow"),
    77: ("Snow Grains", "snow"),
    80: ("Light Showers", "rain"),
    81: ("Rain Showers", "rain"),
    82: ("Heavy Showers", "rain"),
    85: ("Snow Showers", "snow"),
    86: ("Snow Showers", "snow"),
    95: ("Thunderstorm", "thunder"),
    96: ("Thunderstorm", "thunder"),
    99: ("Thunderstorm", "thunder"),
}

# Icon group -> background gradient theme (driven by condition, not time of day).
ICON_THEME = {
    "clear": "clear",
    "partly": "cloudy",
    "overcast": "cloudy",
    "fog": "fog",
    "drizzle": "rain",
    "rain": "rain",
    "snow": "snow",
    "thunder": "thunder",
}


def wmo_lookup(code) -> tuple[str, str]:
    return WMO.get(int(code), ("Unknown", "overcast"))


def pick_theme(icon: str) -> str:
    return ICON_THEME.get(icon, "cloudy")


def _hour_label(iso_time: str) -> str:
    h = datetime.fromisoformat(iso_time).hour
    suffix = "AM" if h < 12 else "PM"
    return f"{h % 12 or 12} {suffix}"


def _fmt_date(now_local: datetime) -> str:
    # "%A, %B %-d" without platform-specific leading-zero strip.
    return f"{now_local:%A, %B} {now_local.day}"


def _fmt_time(now_local: datetime) -> str:
    # "%-I:%M%p" lowercased, no leading zero.
    h12 = now_local.hour % 12 or 12
    ampm = "am" if now_local.hour < 12 else "pm"
    return f"{h12}:{now_local.minute:02d}{ampm}"


async def fetch(client: httpx.AsyncClient, lat: float, lon: float) -> dict:
    try:
        r = await client.get(
            API_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code",
                "hourly": "temperature_2m,precipitation_probability,weather_code",
                "timezone": "auto",
                "forecast_days": 2,
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        if "current" not in data or "hourly" not in data:
            raise RuntimeError(f"unexpected API response: {list(data)}")
        return data
    except Exception as e:
        raise RuntimeError(f"Open-Meteo API failed: {e}")


def _build_cells(hourly: dict, now_idx: int) -> str:
    cells = []
    times = hourly["time"]
    for step in range(5):
        i = now_idx + step * FORECAST_STEP_HOURS
        if i >= len(times):
            raise RuntimeError(f"hourly forecast too short for slot +{step * FORECAST_STEP_HOURS}h")
        _label, icon = wmo_lookup(hourly["weather_code"][i])
        pop = hourly["precipitation_probability"][i]
        pop_txt = f"{round(pop)}%" if pop is not None else "–"
        label = "Now" if step == 0 else _hour_label(times[i])
        cells.append(
            f'<div class="cell">'
            f'<div class="cell-time">{label}</div>'
            f'<svg class="cell-icon" viewBox="0 0 100 100"><use href="#i-{icon}"/></svg>'
            f'<div class="cell-temp">{round(hourly["temperature_2m"][i])}&deg;</div>'
            f'<div class="cell-pop">{pop_txt}</div>'
            f"</div>"
        )
    return "\n".join(cells)


async def render_html(
    client: httpx.AsyncClient,
    lat: float,
    lon: float,
    city: str,
    force_icon: str | None = None,
) -> str:
    data = await fetch(client, lat, lon)
    cur, hourly = data["current"], data["hourly"]

    hour_key = cur["time"][:13]  # "YYYY-MM-DDTHH"
    now_idx = next(
        (i for i, t in enumerate(hourly["time"]) if t[:13] == hour_key), None
    )
    if now_idx is None:
        raise RuntimeError(f"current time {cur['time']} not found in hourly forecast")
    pop_now = hourly["precipitation_probability"][now_idx]
    pop_now = round(pop_now) if pop_now is not None else 0

    condition, icon = wmo_lookup(cur["weather_code"])
    if force_icon:
        icon = force_icon
        condition = force_icon.capitalize() + " (forced)"
    now_local = datetime.fromisoformat(cur["time"])

    template = templates.load_template("weather-template.html")
    return templates.render(
        template,
        {
            "CITY": city,
            "DATE": _fmt_date(now_local),
            "TIME": _fmt_time(now_local),
            "THEME": pick_theme(icon),
            "TEMP": str(round(cur["temperature_2m"])),
            "CONDITION": condition,
            "ICON": icon,
            "PRECIP": str(pop_now),
            "FEELS": str(round(cur["apparent_temperature"])),
            "HUMIDITY": str(round(cur["relative_humidity_2m"])),
            "CELLS": _build_cells(hourly, now_idx),
        },
    )
