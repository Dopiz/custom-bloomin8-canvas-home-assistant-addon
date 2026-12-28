"""The battery-first connection policy: passive status sends no HTTP, a
sleeping device is served from the cache, and pushes render before waking."""
from __future__ import annotations

import asyncio
import socket

import pytest

from app import link
from app.device import DeviceClient

PROBE = 0.3


def dead_url() -> str:
    """A base URL nothing listens on: bind an ephemeral port, then free it."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


async def test_first_contact_fetches_once_then_passive_status_sends_nothing(mock_device):
    client = DeviceClient(mock_device.base_url)

    first = await link.status(client, "d1", False, 100, PROBE)
    assert first["reachable"] and first["seen_at"] == 100
    assert mock_device.state.hit_count("deviceInfo") == 1

    # Repeated passive lookups (page load, navigation) are HTTP-free.
    for _ in range(3):
        again = await link.status(client, "d1", False, 500, PROBE)
        assert again["reachable"] and again["seen_at"] == 100
    assert mock_device.state.hit_count("deviceInfo") == 1

    # An explicit refresh is the only thing that fetches again.
    fresh = await link.status(client, "d1", True, 900, PROBE)
    assert fresh["seen_at"] == 900
    assert mock_device.state.hit_count("deviceInfo") == 2


async def test_unreachable_device_serves_the_cache_even_on_refresh(mock_device):
    seeded = await link.status(DeviceClient(mock_device.base_url), "d1", True, 100, PROBE)

    got = await link.status(DeviceClient(dead_url()), "d1", True, 999, PROBE)
    assert got == {"info": seeded["info"], "seen_at": 100, "reachable": False}
    # The failed lookup must not clobber the snapshot.
    assert link.get_snapshot("d1")["seen_at"] == 100


async def test_never_seen_unreachable_device_has_no_info():
    got = await link.status(DeviceClient(dead_url()), "d1", False, 1, PROBE)
    assert got == {"info": None, "seen_at": None, "reachable": False}


def test_snapshots_are_per_device_and_forgettable():
    assert link.cached_panel_size("a") is None
    link.record("a", {"width": 1200, "height": 1600}, 5)
    assert link.cached_panel_size("a") == (1200, 1600)
    assert link.cached_panel_size("b") is None
    link.forget("a")
    assert link.get_snapshot("a") is None


async def test_push_with_cached_size_renders_before_touching_the_device(mock_device):
    client = DeviceClient(mock_device.base_url)
    hits_at_render = []

    async def render(w, h):
        hits_at_render.append(mock_device.state.hit_count("deviceInfo"))
        return f"{w}x{h}".encode()

    out = await link.push_rendered(client, (1200, 1600), render, "t", "default", "20260101_000000")

    assert hits_at_render == [0], "rendered once, before any request"
    assert out["filename"] == "t_20260101_000000.jpg"
    assert await client.image_bytes("default", out["filename"]) == b"1200x1600"
    # Exactly two /deviceInfo per push: the awake check and the verify.
    assert mock_device.state.hit_count("deviceInfo") == 2


async def test_push_without_cache_learns_size_from_the_wake_check(mock_device):
    client = DeviceClient(mock_device.base_url)

    async def render(w, h):
        return f"{w}x{h}".encode()

    out = await link.push_rendered(client, None, render, "t", "default", "20260101_000001")
    expect = f"{out['info']['width']}x{out['info']['height']}".encode()
    assert await client.image_bytes("default", out["filename"]) == expect


async def test_push_rerenders_when_cached_size_is_stale(mock_device):
    client = DeviceClient(mock_device.base_url)
    sizes = []

    async def render(w, h):
        sizes.append((w, h))
        return b"x"

    out = await link.push_rendered(client, (1, 1), render, "t", "default", "20260101_000002")
    assert sizes == [(1, 1), (out["info"]["width"], out["info"]["height"])]


async def test_failed_render_never_contacts_the_device(mock_device):
    async def render(w, h):
        raise ValueError("no data")

    with pytest.raises(ValueError):
        await link.push_rendered(
            DeviceClient(mock_device.base_url), (1200, 1600), render, "t", "default", "ts"
        )
    assert mock_device.state.hit_count("deviceInfo") == 0
    assert mock_device.state.hit_count("upload") == 0


async def test_lock_device_serializes_same_device_only():
    async with link.lock_device("a"):
        async with link.lock_device("b"):  # a different device is independent
            pass
        waiter = asyncio.create_task(link.lock_device("a").acquire())
        await asyncio.sleep(0.05)
        assert not waiter.done()
    await waiter
    link.lock_device("a").release()
