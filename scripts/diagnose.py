#!/usr/bin/env python3
"""Read current Logitech G29 evdev axis values without grabbing or changing input.

Run ``python3 scripts/diagnose.py --json`` for a snapshot or ``--watch 15``
to poll for 15 seconds while operating each pedal. Only USB ID 046d:c24f is
accepted. Values are raw kernel readings, not calibrated pedal percentages.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import struct
import sys
import time


G29_VENDOR = 0x046D
G29_PRODUCT = 0xC24F
# G29 native descriptor order is X, Z, Rz, Y (steering, throttle, brake,
# clutch). evdev enumerates these by ABS code, giving X, Y, Z, Rz.
AXES = ((0x00, "ABS_X", "steering"), (0x01, "ABS_Y", "clutch"),
        (0x02, "ABS_Z", "throttle"), (0x05, "ABS_RZ", "brake"))


def evdev_read_request(number: int, size: int) -> int:
    """Linux _IOR('E', number, size), used for fixed-width evdev structures."""
    return (2 << 30) | (size << 16) | (ord("E") << 8) | number


def ioctl_bytes(fd: int, number: int, size: int) -> bytes:
    buffer = bytearray(size)
    fcntl.ioctl(fd, evdev_read_request(number, size), buffer, True)
    return bytes(buffer)


def read_identity(fd: int) -> tuple[int, int, int, int]:
    """Return bus, vendor, product, version from EVIOCGID."""
    return struct.unpack("=4H", ioctl_bytes(fd, 0x02, 8))


def read_axis(fd: int, code: int) -> dict[str, int]:
    values = struct.unpack("=6i", ioctl_bytes(fd, 0x40 + code, 24))
    result = dict(zip(("value", "minimum", "maximum", "fuzz", "flat", "resolution"), values))
    if result["minimum"] > result["maximum"]:
        raise ValueError("invalid kernel axis range")
    return result


def candidate_events(sysfs: Path = Path("/sys/class/input")) -> list[str]:
    """Filter sysfs IDs first, so unrelated input devices are never opened."""
    result = []
    for event in sysfs.glob("event*"):
        if not re.fullmatch(r"event\d+", event.name):
            continue
        try:
            identity = event / "device" / "id"
            vendor = int((identity / "vendor").read_text().strip(), 16)
            product = int((identity / "product").read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        if (vendor, product) == (G29_VENDOR, G29_PRODUCT):
            result.append(event.name)
    return sorted(result, key=lambda name: int(name[5:]))


def probe_event(name: str) -> tuple[dict | None, str | None]:
    """Verify the device identity again through evdev before reading axes."""
    node = "/dev/input/" + name
    try:
        fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
    except PermissionError:
        return None, f"{node}: permission denied; current user cannot read this device."
    except OSError:
        return None, f"{node}: could not open device (it may have disconnected)."
    try:
        bus, vendor, product, version = read_identity(fd)
        if (vendor, product) != (G29_VENDOR, G29_PRODUCT):
            return None, f"{node}: identity changed; skipped."
        axes = {}
        for code, label, function in AXES:
            try:
                axes[label] = {"standard_function": function, **read_axis(fd, code)}
            except OSError as error:
                if error.errno in (errno.EINVAL, errno.ENOTTY):
                    continue
                raise
        return {"device": node, "vendor": f"{vendor:04x}", "product": f"{product:04x}",
                "bus": bus, "version": version, "axes": axes}, None
    except (OSError, ValueError):
        return None, f"{node}: could not read valid evdev identity/axis data."
    finally:
        os.close(fd)


def snapshot() -> dict:
    devices, warnings = [], []
    for name in candidate_events():
        device, warning = probe_event(name)
        if device is not None:
            devices.append(device)
        if warning:
            warnings.append(warning)
    if not devices and not warnings:
        warnings.append("No Logitech G29 046d:c24f evdev device detected.")
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "reading": "current raw values; pedal position has not been inferred",
        "mapping": "standard Linux G29 mapping; verify each pedal by operating it",
        "devices": devices,
        "warnings": warnings,
    }


def format_snapshot(data: dict) -> str:
    lines = [f"G29 snapshot ({data['captured_at']})", data["reading"], data["mapping"]]
    for device in data["devices"]:
        lines.append(f"{device['device']} USB {device['vendor']}:{device['product']}")
        for label, axis in device["axes"].items():
            lines.append(f"  {label:6} {axis['standard_function']:8} current={axis['value']} "
                         f"range=[{axis['minimum']}, {axis['maximum']}]")
    lines.extend("Warning: " + warning for warning in data["warnings"])
    return "\n".join(lines)


def watch_duration(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("watch duration must be a number") from error
    if not 0 < number <= 300:
        raise argparse.ArgumentTypeError("watch duration must be greater than 0 and at most 300 seconds")
    return number


def poll_interval(value: str) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("interval must be a number") from error
    if not 0.05 <= number <= 60:
        raise argparse.ArgumentTypeError("interval must be between 0.05 and 60 seconds")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="JSON snapshot; with --watch, one JSON object per line")
    parser.add_argument("--watch", nargs="?", const=15.0, type=watch_duration, metavar="SECONDS",
                        help="poll for a bounded duration (default 15, maximum 300 seconds)")
    parser.add_argument("--interval", default=0.25, type=poll_interval, metavar="SECONDS",
                        help="poll interval (default 0.25 seconds)")
    args = parser.parse_args(argv)
    deadline = time.monotonic() + (args.watch or 0)
    try:
        while True:
            data = snapshot()
            print(json.dumps(data, ensure_ascii=False) if args.json else format_snapshot(data), flush=True)
            if args.watch is None:
                return 0 if data["devices"] else 1
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return 0 if data["devices"] else 1
            time.sleep(min(args.interval, remaining))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
