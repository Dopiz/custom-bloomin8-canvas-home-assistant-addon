"""Storage round-trips: config, schedules, history (incl. torn last line)."""
from __future__ import annotations

from app import storage
from app.models import (
    AppConfig,
    DeviceEntry,
    HistoryEntry,
    Schedule,
    WidgetRenderConfig,
)


def test_config_round_trip():
    cfg = AppConfig(
        devices=[DeviceEntry(id="dev-1", name="Living Room", lan_ip="192.168.1.42", ble_name="Bloomin8-ABCD")],
        active_device_id="dev-1",
    )
    storage.save_config(cfg)
    assert storage.load_config() == cfg


def test_missing_config_yields_default():
    assert storage.load_config() == AppConfig()


def test_active_device_and_schedule_resolution():
    cfg = AppConfig(
        devices=[
            DeviceEntry(id="dev-1", lan_ip="192.168.1.42"),
            DeviceEntry(id="dev-2", lan_ip="192.168.1.99"),
        ],
        active_device_id="dev-1",
    )
    assert cfg.active_device().id == "dev-1"
    # Legacy empty device_id falls back to active.
    assert cfg.device_for_schedule("").id == "dev-1"
    # A bound device resolves to its own entry, not the active one.
    assert cfg.device_for_schedule("dev-2").id == "dev-2"
    # Deleted device -> None.
    assert cfg.device_for_schedule("gone") is None


def _schedule() -> Schedule:
    return Schedule(
        id="s1",
        name="Weather every 30m",
        device_id="dev-1",
        widget=WidgetRenderConfig(kind="weather", lat=25.0, lon=121.0, city="Taipei", orientation="portrait"),
        cron="0 */30 * * * *",
        enabled=True,
    )


def test_schedules_round_trip():
    storage.save_schedules([_schedule()])
    loaded = storage.load_schedules()
    assert len(loaded) == 1
    assert loaded[0].id == "s1"
    assert loaded[0].widget.kind == "weather"
    assert loaded[0].widget.lat == 25.0


def test_missing_schedules_yields_empty():
    assert storage.load_schedules() == []


def test_history_append_and_read_newest_first():
    for i in range(3):
        storage.append_history(
            HistoryEntry(
                schedule_id="s1",
                started_at="2026-07-07T09:00:00",
                finished_at="2026-07-07T09:00:01",
                status="success",
                filename=f"run-{i}.jpg",
            )
        )
    history = storage.read_history(10)
    assert [h.filename for h in history] == ["run-2.jpg", "run-1.jpg", "run-0.jpg"]


def test_history_respects_limit():
    for i in range(5):
        storage.append_history(
            HistoryEntry(
                schedule_id="s1",
                started_at="2026-07-07T09:00:00",
                finished_at="2026-07-07T09:00:01",
                status="success",
                filename=f"run-{i}.jpg",
            )
        )
    history = storage.read_history(2)
    assert len(history) == 2
    assert history[0].filename == "run-4.jpg"


def test_torn_history_line_is_skipped():
    path = storage.data_dir() / storage.HISTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    # A good line, then a torn/partial one from a killed process.
    good = HistoryEntry(
        schedule_id="s1",
        started_at="2026-07-07T09:00:00",
        finished_at="2026-07-07T09:00:01",
        status="success",
        filename="ok.jpg",
    )
    with path.open("w") as f:
        f.write(good.model_dump_json() + "\n")
        f.write('{"schedule_id": "s1", "started_at": "2026-')  # torn line
    history = storage.read_history(10)
    assert len(history) == 1
    assert history[0].filename == "ok.jpg"


def test_library_round_trip():
    from app.models import LibraryItem

    items = [LibraryItem(id="a1", name="pic.jpg", added=123, ext="jpg")]
    storage.save_library(items)
    assert storage.load_library() == items
