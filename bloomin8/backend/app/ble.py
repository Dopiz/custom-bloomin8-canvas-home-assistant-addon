"""BLE wake pulse for the Bloomin8 Canvas, via `bleak` over the host's D-Bus /
Bluetooth stack.

Ports the desktop `device/wake.rs`: discover the device by advertised name,
write a wake pulse (`0x01`, hold 500ms, `0x00`) to a fixed GATT characteristic,
then disconnect.

Everything here is best-effort and degrades gracefully: a missing adapter,
denied permission, or a `bleak` import failure yields an empty scan / a no-op
pulse and a clear log line — it must never crash the app. The real success
signal is always HTTP (`GET /deviceInfo`), decided by the caller, never this
module's return value.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

log = logging.getLogger("bloomin8.ble")

WAKE_CHAR_UUID = "0000f001-0000-1000-8000-00805f9b34fb"
DEFAULT_BLE_NAME = "Bloomin8"
PULSE_GAP = 0.5  # seconds to hold 0x01 before dropping to 0x00
SCAN_TIMEOUT = 10.0


def effective_hint(hint: str) -> str:
    h = (hint or "").strip()
    return h or DEFAULT_BLE_NAME


def pick_target(candidates: list[tuple[str, int]], name: Optional[str]) -> int:
    """Choose which candidate to wake: a name-equal match (case-insensitive)
    wins; otherwise the strongest RSSI. Pure, so it's unit-testable without
    real BLE hardware."""
    if name:
        name_lc = name.lower()
        for i, (n, _rssi) in enumerate(candidates):
            if n.lower() == name_lc:
                return i
    if not candidates:
        return 0
    return max(range(len(candidates)), key=lambda i: candidates[i][1])


async def _scan_candidates(hint: str, timeout: float):
    """Return list of (address, name, rssi) whose advertised name contains
    `hint` (case-insensitive). Empty list on any BLE failure."""
    try:
        from bleak import BleakScanner
    except Exception as e:  # bleak unavailable / import failure
        log.warning("ble: bleak import failed (%s); BLE disabled", e)
        return []

    try:
        discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
    except Exception as e:
        log.warning("ble scan failed: %s", e)
        return []

    hint_lc = hint.lower()
    out: list[tuple[str, str, int]] = []
    for address, (device, adv) in discovered.items():
        local_name = (adv.local_name if adv else None) or getattr(device, "name", None) or ""
        if local_name and hint_lc in local_name.lower():
            rssi = adv.rssi if (adv and adv.rssi is not None) else -9999
            out.append((address, local_name, rssi))
    return out


async def ble_scan(hint: str) -> list[dict]:
    """Scan for Bloomin8-like peripherals matching `hint` (empty -> "Bloomin8"),
    strongest signal first. Never raises — an empty list means "nothing found"."""
    hint = effective_hint(hint)
    candidates = await _scan_candidates(hint, SCAN_TIMEOUT)
    matches = [{"name": name, "rssi": rssi} for _addr, name, rssi in candidates]
    matches.sort(key=lambda m: m["rssi"], reverse=True)
    return matches


async def ble_wake_pulse(hint: str, name: Optional[str] = None) -> Optional[str]:
    """Send the wake pulse to the single best-matching device. Best-effort:
    every failure is logged and swallowed; returns the matched name or None."""
    try:
        return await _ble_wake_pulse_inner(hint, name)
    except Exception as e:
        log.warning(
            "ble wake pulse: non-fatal error, continuing (poll /deviceInfo "
            "decides success): %s",
            e,
        )
        return None


async def _ble_wake_pulse_inner(hint: str, name: Optional[str]) -> Optional[str]:
    hint = effective_hint(hint)
    candidates = await _scan_candidates(hint, SCAN_TIMEOUT)
    if not candidates:
        log.warning(
            "ble wake pulse: no device advertising a name containing %r found "
            "(out of range, advertising off, or missing Bluetooth permission)",
            hint,
        )
        return None

    view = [(n, r) for _addr, n, r in candidates]
    idx = pick_target(view, name)
    address, matched_name, _rssi = candidates[idx]

    from bleak import BleakClient

    async with BleakClient(address) as client:
        try:
            await client.write_gatt_char(WAKE_CHAR_UUID, bytes([0x01]), response=False)
            await asyncio.sleep(PULSE_GAP)
            await client.write_gatt_char(WAKE_CHAR_UUID, bytes([0x00]), response=False)
        except Exception as e:
            log.warning("ble wake pulse: characteristic write failed: %s", e)
    return matched_name
