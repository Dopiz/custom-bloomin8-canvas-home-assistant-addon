"""DeviceClient against the MockDevice: the upload+show+verify flow, the
firmware quirks it must cope with, and the wake state machine."""
from __future__ import annotations

import pytest

from app.device import DeviceClient, DeviceError

JPEG = bytes([0xFF, 0xD8, 0xFF, 0xD9])  # minimal JPEG-ish payload


async def test_upload_and_show_verifies_displayed_filename(mock_device):
    client = DeviceClient(mock_device.base_url)
    result = await client.upload_and_show(JPEG, "widget-crypto", "default", "20260710_120000")
    assert result["filename"] == "widget-crypto_20260710_120000.jpg"
    assert result["gallery"] == "default"
    # Independently verify via /deviceInfo, not just the client's own check.
    info = await client.info()
    assert info["image"].endswith(result["filename"])
    assert mock_device.state.hit_count("upload") == 1


async def test_upload_and_show_fails_when_device_does_not_refresh(mock_device):
    # Simulate the firmware silently not updating the displayed image.
    mock_device.state.suppress_next_image_update = True
    client = DeviceClient(mock_device.base_url)
    with pytest.raises(DeviceError):
        await client.upload_and_show(JPEG, "photo", "default", "20260710_120001")


async def test_gallery_list_is_top_level_array(mock_device):
    client = DeviceClient(mock_device.base_url)
    await client.gallery_create("vacation")
    galleries = await client.gallery_list()
    names = {g["name"] for g in galleries}
    assert {"default", "vacation"} <= names


async def test_gallery_images_pagination_and_bytes(mock_device):
    client = DeviceClient(mock_device.base_url)
    await client.upload(JPEG, "a.jpg", "default", show_now=False)
    await client.upload(JPEG, "b.jpg", "default", show_now=False)
    images = await client.gallery_images("default", 0, 50)
    assert {i["name"] for i in images} == {"a.jpg", "b.jpg"}
    data = await client.image_bytes("default", "a.jpg")
    assert data == JPEG


async def test_show_image_gallery_playlist(mock_device):
    client = DeviceClient(mock_device.base_url)
    await client.show_image("default", "x.jpg")
    assert mock_device.state.now_playing == "image:/gallerys/default/x.jpg"
    await client.show_gallery("vacation")
    assert mock_device.state.now_playing == "gallery:vacation"
    await client.playlist_put("morning", {"list": []})
    await client.show_playlist("morning")
    assert mock_device.state.now_playing == "playlist:morning"
    playlists = await client.playlist_list()
    assert any(p["name"] == "morning" for p in playlists)


async def test_cleanup_refuses_empty_keep(mock_device):
    client = DeviceClient(mock_device.base_url)
    with pytest.raises(DeviceError):
        await client.cleanup("widget-crypto", "", "default")


async def test_wake_if_needed_pulses_then_polls(mock_device):
    mock_device.state.asleep = True

    async def waker(hint, name):
        # Simulate the BLE pulse waking the device.
        mock_device.state.asleep = False

    client = DeviceClient(mock_device.base_url, waker=waker)
    # First info() times out (asleep→hang), waker fires, poll then succeeds.
    await client.wake_if_needed(poll_interval=0.1, wake_budget=10.0)
    info = await client.info()
    assert info["width"] == 1200


async def test_set_settings_surfaces_device_error(mock_device):
    client = DeviceClient(mock_device.base_url)
    with pytest.raises(DeviceError):
        await client.set_settings({"name": "a-name-way-too-long-for-device"})
