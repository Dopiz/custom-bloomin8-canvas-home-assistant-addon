"""On-disk persistence rooted at DATA_DIR (HA add-on `/data`; overridable via
the `DATA_DIR` env var for local/testing).

Layout::

    <DATA_DIR>/config.json                     AppConfig
    <DATA_DIR>/schedules.json                  list[Schedule]
    <DATA_DIR>/history.jsonl                   append-only HistoryEntry per line
    <DATA_DIR>/library/index.json + <id>.<ext> local image library
    <DATA_DIR>/widget-cache/                   coin icons, Met artwork
    <DATA_DIR>/image-cache/<device_id>/<gallery>/<name>  device image bytes

All readers tolerate a missing file (first-launch) by returning an empty
default. `history.jsonl` additionally tolerates a torn last line (process
killed mid-write) by skipping unparseable lines.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from .models import AppConfig, HistoryEntry, LibraryItem, Schedule

CONFIG_FILE = "config.json"
SCHEDULES_FILE = "schedules.json"
HISTORY_FILE = "history.jsonl"


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/data"))


def _path(name: str) -> Path:
    return data_dir() / name


# --- config ----------------------------------------------------------------


def load_config() -> AppConfig:
    p = _path(CONFIG_FILE)
    try:
        raw = p.read_text()
    except FileNotFoundError:
        return AppConfig()
    return AppConfig.model_validate_json(raw)


def save_config(config: AppConfig) -> None:
    p = _path(CONFIG_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(config.model_dump_json(indent=2))


# --- schedules -------------------------------------------------------------


def load_schedules() -> list[Schedule]:
    p = _path(SCHEDULES_FILE)
    try:
        raw = p.read_text()
    except FileNotFoundError:
        return []
    data = json.loads(raw)
    return [Schedule.model_validate(item) for item in data]


def save_schedules(schedules: list[Schedule]) -> None:
    p = _path(SCHEDULES_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = [s.model_dump() for s in schedules]
    p.write_text(json.dumps(payload, indent=2))


# --- history (jsonl) -------------------------------------------------------


def append_history(entry: HistoryEntry) -> None:
    p = _path(HISTORY_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(entry.model_dump_json() + "\n")


def read_history(limit: int = 200) -> list[HistoryEntry]:
    p = _path(HISTORY_FILE)
    try:
        raw = p.read_text()
    except FileNotFoundError:
        return []
    entries: list[HistoryEntry] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(HistoryEntry.model_validate_json(line))
        except Exception:
            # Torn/partial last line from a killed process — skip it.
            continue
    entries.reverse()  # newest first
    return entries[:limit]


# --- library ---------------------------------------------------------------


def library_dir() -> Path:
    return data_dir() / "library"


def _library_index_path() -> Path:
    return library_dir() / "index.json"


def load_library() -> list[LibraryItem]:
    p = _library_index_path()
    try:
        raw = p.read_text()
    except FileNotFoundError:
        return []
    try:
        data = json.loads(raw)
        return [LibraryItem.model_validate(item) for item in data]
    except Exception:
        return []


def save_library(items: list[LibraryItem]) -> None:
    d = library_dir()
    d.mkdir(parents=True, exist_ok=True)
    _library_index_path().write_text(
        json.dumps([i.model_dump() for i in items], indent=2)
    )


def library_item_file(item: LibraryItem) -> Path:
    return library_dir() / f"{item.id}.{item.ext}"


# --- caches ----------------------------------------------------------------


def widget_cache_dir() -> Path:
    d = data_dir() / "widget-cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def image_cache_file(device_id: str, gallery: str, name: str) -> Path:
    return data_dir() / "image-cache" / device_id / gallery / name


def is_safe_component(s: str) -> bool:
    """Reject path components that could escape a cache/gallery directory."""
    return bool(s) and s not in (".", "..") and "/" not in s and "\\" not in s and ".." not in s
