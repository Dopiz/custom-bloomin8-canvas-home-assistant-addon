"""Cron-driven recurring widget pushes (ported from the desktop `scheduler.rs`).

Split in two, on purpose:

- **Decision logic** (`execute_run`, `RunningSet`, `parse_cron`) is plain async
  Python with an injected push callable and clock — unit-testable with no real
  scheduler, device, or render pipeline.
- **`SchedulerManager`** is the thin APScheduler wiring on top: it turns each
  enabled schedule's 6-field cron into an `AsyncIOScheduler` job that calls
  `execute_run` with a real push closure built from
  `render_service.push_widget_config`.

Behavior mirrors the inventory §4 state machine: overlap -> Skipped, first push
failure -> wait `retry_delay` (60s) -> retry once, second failure -> Failed with
both errors; exactly one `HistoryEntry` appended per run.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from . import link, render, render_service, storage
from .device import client_for_device
from .models import HistoryEntry, Schedule

log = logging.getLogger("bloomin8.scheduler")

DEFAULT_RETRY_DELAY = 60.0  # seconds
WIDGET_GALLERY = "default"


# --- timezone (single source for cron triggers AND history timestamps) ------
#
# The add-on container's system clock is UTC. Users author cron expressions in
# their own local wall-clock time and expect history timestamps in that same
# local time (mirroring the desktop app, which uses chrono::Local for both the
# tokio-cron-scheduler job timezone and the NaiveDateTime history stamps). The
# s6 `run` script exports `TZ` from Home Assistant's configured timezone; we
# read the *same* `TZ` here so the cron trigger timezone and the naive-local
# ISO timestamps always agree, rather than relying on `TZ` implicitly biasing
# the C library.


def local_tz() -> tzinfo:
    """The timezone schedules are authored in and history is stamped in.

    Prefers the `TZ` env var (set by the s6 `run` script from HA's configured
    timezone); falls back to the process/system local zone if `TZ` is unset or
    names an unknown zone."""
    name = os.environ.get("TZ", "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            log.warning("TZ=%r is not a known timezone; using system local", name)
    # No TZ (or bad TZ): whatever the process considers local.
    local = datetime.now().astimezone().tzinfo
    return local if local is not None else ZoneInfo("UTC")


def now_local() -> datetime:
    """Current wall-clock time in `local_tz()` as a *naive* datetime, so history
    ISO strings stay naive-local (e.g. "2026-07-07T09:00:00"), matching the
    desktop app and the frontend's display expectations."""
    return datetime.now(local_tz()).replace(tzinfo=None)

# Standard-cron day-of-week number -> APScheduler day_of_week name. Standard
# cron treats both 0 and 7 as Sunday; APScheduler uses mon=0..sun=6 / names.
_DOW_NAMES = {0: "sun", 1: "mon", 2: "tue", 3: "wed", 4: "thu", 5: "fri", 6: "sat", 7: "sun"}


def _convert_dow(field: str) -> str:
    """Translate standalone numeric day-of-week tokens (0-7, standard cron
    convention) to APScheduler names, so `0`/`7` map to Sunday correctly. Names,
    `*`, and step/range expressions built from names pass through unchanged.
    (Rare numeric step forms like `*/2` on day-of-week are left as-is.)"""
    def repl(m):
        return _DOW_NAMES.get(int(m.group(0)), m.group(0))

    import re

    return re.sub(r"\d+", repl, field)


def parse_cron(expr: str) -> CronTrigger:
    """Parse a 6-field (with seconds) or 5-field cron expression into a
    `CronTrigger`. Fields: second minute hour day month day_of_week."""
    parts = expr.split()
    if len(parts) == 6:
        second, minute, hour, day, month, dow = parts
    elif len(parts) == 5:
        second = "0"
        minute, hour, day, month, dow = parts
    else:
        raise ValueError(
            f"invalid cron {expr!r}: expected 5 or 6 whitespace-separated fields, "
            f"got {len(parts)}"
        )
    return CronTrigger(
        second=second,
        minute=minute,
        hour=hour,
        day=day,
        month=month,
        day_of_week=_convert_dow(dow),
        # Interpret the cron fields in the user's local zone, not the
        # container's UTC clock (an 08:00 schedule must fire at local 08:00).
        timezone=local_tz(),
    )


# --- overlap prevention + retry-once state machine -------------------------


class RunningSet:
    """Tracks which schedule ids currently have a run in flight."""

    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._lock = asyncio.Lock()

    async def contains(self, schedule_id: str) -> bool:
        async with self._lock:
            return schedule_id in self._ids

    async def try_insert(self, schedule_id: str) -> bool:
        """Insert and return True, or return False if already present."""
        async with self._lock:
            if schedule_id in self._ids:
                return False
            self._ids.add(schedule_id)
            return True

    async def remove(self, schedule_id: str) -> None:
        async with self._lock:
            self._ids.discard(schedule_id)


def _iso(dt: datetime) -> str:
    # Naive local ISO, e.g. "2026-07-07T09:00:00".
    return dt.replace(microsecond=0).isoformat()


async def execute_run(
    running: RunningSet,
    schedule_id: str,
    retry_delay: float,
    now: Callable[[], datetime],
    push: Callable[[], Awaitable[str]],
) -> HistoryEntry:
    """Execute one run of `schedule_id`, append exactly one HistoryEntry, return
    it. Overlap -> Skipped (push never called); first failure -> wait
    `retry_delay` and retry once; second failure -> Failed."""
    started_at = now()

    if not await running.try_insert(schedule_id):
        entry = HistoryEntry(
            schedule_id=schedule_id,
            started_at=_iso(started_at),
            finished_at=_iso(started_at),
            status="skipped",
            error="a previous run of this schedule is still in flight",
        )
        storage.append_history(entry)
        return entry

    try:
        try:
            filename = await push()
            entry = HistoryEntry(
                schedule_id=schedule_id,
                started_at=_iso(started_at),
                finished_at=_iso(now()),
                status="success",
                filename=filename,
            )
        except Exception as first_err:
            await asyncio.sleep(retry_delay)
            try:
                filename = await push()
                entry = HistoryEntry(
                    schedule_id=schedule_id,
                    started_at=_iso(started_at),
                    finished_at=_iso(now()),
                    status="success",
                    filename=filename,
                )
            except Exception as second_err:
                entry = HistoryEntry(
                    schedule_id=schedule_id,
                    started_at=_iso(started_at),
                    finished_at=_iso(now()),
                    status="failed",
                    error=f"attempt 1 failed: {first_err}; retry failed: {second_err}",
                )
    finally:
        await running.remove(schedule_id)

    storage.append_history(entry)
    return entry


# --- device push closure ---------------------------------------------------


async def _push_for_schedule(schedule: Schedule) -> str:
    """Resolve the schedule's own device, render, and push — returns the pushed
    filename. Raises on any failure so `execute_run` records it."""
    config = storage.load_config()
    device = config.device_for_schedule(schedule.device_id)
    if device is None:
        raise RuntimeError("device no longer configured")
    if not device.lan_ip.strip():
        raise RuntimeError("device LAN IP is empty — save the connection settings first")

    client = client_for_device(device)
    # Serialize with any other push to this device, and take the panel size
    # from the cached snapshot so everything slow happens before the device is
    # woken (see `link`).
    async with link.lock_device(device.id):
        cached_size = link.cached_panel_size(device.id)
        now = now_local()
        if schedule.widget.kind == "image":
            outcome = await render_service.push_image_widget(
                client, schedule.widget, cached_size, now, WIDGET_GALLERY
            )
        else:
            outcome = await render_service.push_widget_config(
                client, schedule.widget, cached_size, storage.widget_cache_dir(), WIDGET_GALLERY, now
            )
    link.record(device.id, outcome["info"], int(time.time()))
    return outcome["filename"]


async def run_scheduled(
    running: RunningSet, schedule: Schedule, retry_delay: float
) -> HistoryEntry:
    """Resolve the schedule's device and drive it through `execute_run`. A
    deleted device records a single Skipped entry rather than a retry loop."""
    config = storage.load_config()
    if config.device_for_schedule(schedule.device_id) is None:
        now = now_local()
        entry = HistoryEntry(
            schedule_id=schedule.id,
            started_at=_iso(now),
            finished_at=_iso(now),
            status="skipped",
            error="run skipped: device no longer configured",
        )
        storage.append_history(entry)
        return entry

    return await execute_run(
        running,
        schedule.id,
        retry_delay,
        now_local,
        lambda: _push_for_schedule(schedule),
    )


# --- APScheduler wiring ----------------------------------------------------


OnRunResult = Callable[[HistoryEntry], None]


class SchedulerManager:
    def __init__(self, retry_delay: float = DEFAULT_RETRY_DELAY) -> None:
        self._sched = AsyncIOScheduler()
        self._running = RunningSet()
        self._retry_delay = retry_delay
        self._on_result: Optional[OnRunResult] = None

    def set_on_result(self, cb: OnRunResult) -> None:
        self._on_result = cb

    def start(self) -> None:
        self._sched.start()
        self.reload()

    def shutdown(self) -> None:
        if self._sched.running:
            self._sched.shutdown(wait=False)

    def reload(self) -> None:
        """Tear down all jobs and re-add one per enabled schedule from disk."""
        self._sched.remove_all_jobs()
        for schedule in storage.load_schedules():
            if not schedule.enabled:
                continue
            try:
                trigger = parse_cron(schedule.cron)
            except ValueError as e:
                log.warning("skipping schedule %s: bad cron: %s", schedule.id, e)
                continue
            self._sched.add_job(
                self._run_job,
                trigger=trigger,
                args=[schedule.id],
                id=schedule.id,
                replace_existing=True,
                misfire_grace_time=None,
            )

    async def _run_job(self, schedule_id: str) -> None:
        schedule = next(
            (s for s in storage.load_schedules() if s.id == schedule_id), None
        )
        if schedule is None:
            return
        try:
            entry = await run_scheduled(self._running, schedule, self._retry_delay)
            if self._on_result:
                self._on_result(entry)
        except Exception:
            log.exception("failed to run schedule %s", schedule_id)

    async def run_now(self, schedule_id: str) -> HistoryEntry:
        schedule = next(
            (s for s in storage.load_schedules() if s.id == schedule_id), None
        )
        if schedule is None:
            raise ValueError(f"no schedule with id {schedule_id!r}")
        entry = await run_scheduled(self._running, schedule, self._retry_delay)
        if self._on_result:
            self._on_result(entry)
        return entry
