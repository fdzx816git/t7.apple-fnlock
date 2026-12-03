#!/usr/bin/env python3
"""Root helper for the t7.apple-keyboard Omarchy plugin.

Installed to /usr/lib/t7-apple-keyboard/helper and authorized by polkit action
com.t7.apple-keyboard.use (active local session only). Commands:

  fnmode 1|2     write hid_apple fnmode (1 = media first, 2 = F-keys first)
  numlock on|off set the NumLock LED on Apple keyboards only
  watch-fn       stream {"type":"fn","value":0|1} for KEY_FN on Apple keyboards

watch-fn runs as root because systemd's uaccess ACL is not applied to this
machine's /dev/input nodes, so the unprivileged shell cannot open them. It
exits when its stdin closes (i.e. when the plugin daemon goes away). Nothing
is logged except JSON status lines, and only KEY_FN is read.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import select
import struct
import sys
from pathlib import Path

FNMODE_PATH = Path("/sys/module/hid_apple/parameters/fnmode")

EV_KEY = 1
KEY_FN = 464
KEY_NUMLOCK = 69
EVENT_SIZE = 24


def ioc(direction: int, kind: int, number: int, size: int) -> int:
    return (direction << 30) | (kind << 8) | number | (size << 16)


EVIOCGNAME = ioc(2, ord("E"), 0x06, 256)
EVIOCGBIT_KEY = ioc(2, ord("E"), 0x20 + EV_KEY, 64)


def apple_numlock_leds():
    """NumLock LED sysfs nodes belonging to Apple keyboards only.

    Wiring: /sys/class/leds/inputN::numlock -> /sys/class/input/inputN/name.
    Other keyboards (internal laptop, YICHIP, virtual) are left untouched.
    """
    result = []
    for led in sorted(Path("/sys/class/leds").glob("input*::numlock")):
        prefix = led.name[: -len("::numlock")]
        name_path = Path("/sys/class/input") / prefix / "name"
        try:
            name = name_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if "apple" in name.lower():
            result.append((led, name))
    return result


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def emit(kind: str, **fields: object) -> None:
    print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


def set_fnmode(value: str) -> int:
    if value not in ("1", "2"):
        return fail("fnmode accepts only 1 or 2")
    try:
        FNMODE_PATH.write_text(value + "\n", encoding="ascii")
    except OSError as exc:
        return fail(f"cannot write {FNMODE_PATH}: {exc}")
    return 0


def numlock_leds(want_on: bool) -> int:
    value = "1" if want_on else "0"
    found = 0
    for led, _name in apple_numlock_leds():
        try:
            (led / "brightness").write_text(value, encoding="ascii")
            found += 1
        except OSError as exc:
            return fail(f"cannot write {led}/brightness: {exc}")
    if not found:
        return fail("no Apple keyboard NumLock LED found")
    return 0


def fn_event_fds():
    """Open every Apple keyboard evdev node that can emit KEY_FN."""
    fds = []
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            name = fcntl_name(fd)
            bits = fcntl.ioctl(fd, EVIOCGBIT_KEY, bytes(64))
        except OSError:
            os.close(fd)
            continue
        if "apple" not in name.lower() or not (bits[KEY_FN // 8] & (1 << (KEY_FN % 8))):
            os.close(fd)
            continue
        fds.append(fd)
        emit("device", path=path, name=name)
    return fds


def fcntl_name(fd: int) -> str:
    raw = fcntl.ioctl(fd, EVIOCGNAME, bytes(256))
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


def watch_fn() -> int:
    fds = fn_event_fds()
    if not fds:
        return fail("no Apple keyboard with KEY_FN found")

    poller = select.poll()
    for fd in fds:
        poller.register(fd, select.POLLIN)
    poller.register(sys.stdin.fileno(), select.POLLIN)

    while True:
        for fd, _events in poller.poll(1000):
            if fd == sys.stdin.fileno():
                if not os.read(fd, 1):
                    return 0
                continue
            try:
                data = os.read(fd, EVENT_SIZE * 64)
            except OSError:
                continue
            for offset in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
                _sec, _usec, kind, code, value = struct.unpack(
                    "@llHHI", data[offset : offset + EVENT_SIZE]
                )
                if kind == EV_KEY and code == KEY_FN and value in (0, 1, 2):
                    emit("fn", value=1 if value in (1, 2) else 0)


def event(kind: int, code: int, value: int) -> bytes:
    """Keep standard input_event packing for diagnostics/tests."""
    return struct.pack("@llHHI", 0, 0, kind, code, value)


def main() -> int:
    if os.geteuid() != 0:
        return fail("run through pkexec")
    if len(sys.argv) < 2:
        return fail("usage: helper fnmode 1|2 | numlock on|off | watch-fn")
    command = sys.argv[1]
    if command == "watch-fn":
        return watch_fn()
    if len(sys.argv) != 3:
        return fail("usage: helper fnmode 1|2 | numlock on|off | watch-fn")
    argument = sys.argv[2]
    if command == "fnmode":
        return set_fnmode(argument)
    if command == "numlock" and argument in ("on", "off"):
        return numlock_leds(argument == "on")
    return fail("unknown command")


if __name__ == "__main__":
    sys.exit(main())
