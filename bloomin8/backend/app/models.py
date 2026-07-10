"""Pydantic models mirroring the API contract in PLAN.md and the desktop
`src/types.ts` (snake_case). Widget configs use a `kind`-tagged discriminated
union so the frontend/scheduler can send/store them as
`{"kind": "crypto", ...}` JSON — matching the Rust `WidgetConfig` enum
(`#[serde(tag = "kind", rename_all = "snake_case")]`).
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field

# --- Device config ---------------------------------------------------------


class DeviceEntry(BaseModel):
    id: str
    name: str = ""
    lan_ip: str = ""
    ble_name: str = ""


class AppConfig(BaseModel):
    devices: list[DeviceEntry] = Field(default_factory=list)
    active_device_id: Optional[str] = None

    def active_device(self) -> Optional[DeviceEntry]:
        """The device the UI/commands act on: `active_device_id` if it resolves
        to a real entry, otherwise the first configured device."""
        if self.active_device_id:
            for d in self.devices:
                if d.id == self.active_device_id:
                    return d
        return self.devices[0] if self.devices else None

    def device_for_schedule(self, device_id: str) -> Optional[DeviceEntry]:
        """The device a schedule bound to `device_id` should push to. Empty id
        (legacy) falls back to the active device; an unknown non-empty id
        (deleted device) yields None so the scheduler skips rather than retries.
        """
        if not device_id.strip():
            return self.active_device()
        for d in self.devices:
            if d.id == device_id:
                return d
        return None


class DeviceSettingsUpdate(BaseModel):
    name: Optional[str] = None
    sleep_duration: Optional[int] = None
    max_idle: Optional[int] = None
    idx_wake_sens: Optional[int] = None


class BleMatch(BaseModel):
    name: str
    rssi: int


# --- Widget configs (discriminated union on `kind`) ------------------------


class CryptoWidgetConfig(BaseModel):
    kind: Literal["crypto"] = "crypto"
    symbols: list[str]
    range: str = "24h"


class WeatherWidgetConfig(BaseModel):
    kind: Literal["weather"] = "weather"
    lat: float
    lon: float
    city: str = ""
    force_icon: Optional[str] = None


class CountdownWidgetConfig(BaseModel):
    kind: Literal["countdown"] = "countdown"
    target_date: str
    title: str
    bg_query: str = ""
    # Optional local photo as a data URL; when set, skips the Met Museum fetch.
    bg_photo: Optional[str] = None


class ImageWidgetConfig(BaseModel):
    kind: Literal["image"] = "image"
    library_id: str
    mode: str = "auto"  # "auto" | "fit" | "fill"
    border: str = "white"  # "white" | "black"


WidgetConfig = Annotated[
    Union[
        CryptoWidgetConfig,
        WeatherWidgetConfig,
        CountdownWidgetConfig,
        ImageWidgetConfig,
    ],
    Field(discriminator="kind"),
]


class WidgetRenderConfig(BaseModel):
    """The `kind`-tagged widget fields are flattened alongside orientation/rotate
    in the JSON, matching the Rust `WidgetRenderConfig` (`#[serde(flatten)]`)."""

    kind: Literal["crypto", "weather", "countdown", "image"]
    orientation: Literal["portrait", "landscape"] = "portrait"
    rotate: Literal["cw", "ccw"] = "cw"

    # crypto
    symbols: Optional[list[str]] = None
    range: Optional[str] = None
    # weather
    lat: Optional[float] = None
    lon: Optional[float] = None
    city: Optional[str] = None
    force_icon: Optional[str] = None
    # countdown
    target_date: Optional[str] = None
    title: Optional[str] = None
    bg_query: Optional[str] = None
    bg_photo: Optional[str] = None
    # image
    library_id: Optional[str] = None
    mode: Optional[str] = None
    border: Optional[str] = None

    def upload_prefix(self) -> str:
        return {
            "crypto": "widget-crypto",
            "weather": "widget-weather",
            "countdown": "widget-countdown",
            "image": "photo",
        }[self.kind]


# --- Library ---------------------------------------------------------------


class LibraryItem(BaseModel):
    id: str
    name: str
    added: int  # millis since epoch
    ext: str


class PushImageRequest(BaseModel):
    library_id: str
    orientation: Literal["portrait", "landscape"] = "portrait"
    rotate: Literal["cw", "ccw"] = "cw"
    mode: str = "auto"
    border: str = "white"


# --- show / playlist bodies ------------------------------------------------


class ShowImageBody(BaseModel):
    gallery: str
    image: str


class ShowGalleryBody(BaseModel):
    gallery: str


class ShowPlaylistBody(BaseModel):
    playlist: str


class GalleryCreateBody(BaseModel):
    name: str


# --- Schedules & history ---------------------------------------------------


class Schedule(BaseModel):
    id: str
    name: str
    device_id: str = ""
    widget: WidgetRenderConfig
    cron: str
    enabled: bool = True


class HistoryEntry(BaseModel):
    schedule_id: str
    started_at: str  # ISO naive local, e.g. "2026-07-07T09:00:00"
    finished_at: str
    status: Literal["success", "failed", "skipped"]
    error: Optional[str] = None
    filename: Optional[str] = None
