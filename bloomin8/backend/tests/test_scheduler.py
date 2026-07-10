"""Scheduler decision logic: overlap prevention, retry-once, history — with an
injected push closure and clock (no real scheduler/device)."""
from __future__ import annotations

from datetime import datetime

import pytest

from app import storage
from app.scheduler import RunningSet, execute_run

FIXED = datetime(2026, 7, 7, 9, 0, 0)


def _now():
    return FIXED


async def test_success_on_first_try():
    running = RunningSet()

    async def push():
        return "file.jpg"

    entry = await execute_run(running, "s1", 0.001, _now, push)
    assert entry.status == "success"
    assert entry.filename == "file.jpg"
    assert not await running.contains("s1")
    assert len(storage.read_history(10)) == 1


async def test_retries_once_then_succeeds():
    running = RunningSet()
    attempts = {"n": 0}

    async def push():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("first attempt network error")
        return "file.jpg"

    entry = await execute_run(running, "s1", 0.001, _now, push)
    assert attempts["n"] == 2
    assert entry.status == "success"
    assert entry.filename == "file.jpg"


async def test_fails_after_two_attempts():
    running = RunningSet()
    attempts = {"n": 0}

    async def push():
        attempts["n"] += 1
        raise RuntimeError("still down")

    entry = await execute_run(running, "s1", 0.001, _now, push)
    assert attempts["n"] == 2
    assert entry.status == "failed"
    assert "still down" in entry.error
    assert not await running.contains("s1")


async def test_skips_when_already_running_without_calling_push():
    running = RunningSet()
    await running.try_insert("s1")
    called = {"v": False}

    async def push():
        called["v"] = True
        return "should not happen"

    entry = await execute_run(running, "s1", 0.001, _now, push)
    assert entry.status == "skipped"
    assert called["v"] is False
    # The skip leaves the pre-existing in-flight marker in place.
    assert await running.contains("s1")


async def test_one_history_line_per_call():
    running = RunningSet()

    async def push():
        return "f.jpg"

    for _ in range(3):
        await execute_run(running, "s1", 0.001, _now, push)

    history = storage.read_history(10)
    assert len(history) == 3
    assert all(e.schedule_id == "s1" for e in history)
