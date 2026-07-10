"""Shared pytest fixtures: a per-test DATA_DIR and an in-process MockDevice
served by uvicorn on an ephemeral localhost port (so DeviceClient hits it over
real HTTP, exercising timeouts/multipart faithfully)."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass

import pytest
import pytest_asyncio
import uvicorn

from app.mock_device import MockState, create_app


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


@dataclass
class RunningMock:
    base_url: str
    state: MockState


@pytest_asyncio.fixture
async def mock_device():
    state = MockState()
    app = create_app(state)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield RunningMock(base_url=f"http://127.0.0.1:{port}", state=state)
    finally:
        # force_exit so a request still hung in the sleep-gate middleware
        # (the wake test simulates an asleep device) can't block shutdown.
        server.should_exit = True
        server.force_exit = True
        await task
