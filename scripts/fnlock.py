#!/usr/bin/env python3
"""Apple keyboard NumLock guard.

Keeps NumLock off on Apple keyboards only. hid_apple maps J/K/L/U/I/O to
1/2/3/4/5/6 while LED_NUML is set on the real input device, so a lit NumLock
LED turns the keyboard into a numeric keypad. It also enforces fnmode=1
(media keys first) by default.

Only privileged operations are delegated to the root helper through pkexec:
  * writing /sys/module/hid_apple/parameters/fnmode
  * clearing the Apple keyboards' NumLock LED

macOS-style preview keys, read read-only from evdev on Apple keyboards only:
  * KEY_SCALE (F3 / Mission Control key) -> Altscape window preview
  * KEY_ALL_APPLICATIONS (F4 / Launchpad key) -> dock app grid
Other keyboards are never inspected or affected.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import select
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import keymap  # noqa: E402  (regenerate no-NumLock keymap automatically)

KEY_FN = 464

# macOS-style preview keys on Apple keyboards (hid_apple, fnmode=1: F3/F4 send
# these Apple keycodes; the keys are unlabelled media keys next to F3/F4).
#   KEY_SCALE           120  "AL Compiz Scale (Expose)"   F3 -> Mission Control
#   KEY_ALL_APPLICATIONS 204 "AC Desktop Show All Applications" F4 -> Launchpad
KEY_SCALE = 120
KEY_ALL_APPLICATIONS = 204

EV_KEY = 1
EVENT_SIZE = 24
KEY_PRESS = 1

# keycode -> (omarchy-shell target, method). Only ever fed by Apple keyboards.
WINDOW_PREVIEW_ACTION = ("io.github.qempexe.altscape", "open")  # macOS Mission Control
APP_PREVIEW_ACTION = ("omarchy.dock", "apps")                   # macOS Launchpad
PREVIEW_KEYS = {
    KEY_SCALE: WINDOW_PREVIEW_ACTION,            # podgląd okien
    KEY_ALL_APPLICATIONS: APP_PREVIEW_ACTION,    # podgląd aplikacji
}

EVIOCGNAME = (2 << 30) | (ord("E") << 8) | 0x06 | (256 << 16)
EVIOCGBIT_KEY = (2 << 30) | (ord("E") << 8) | (0x20 + EV_KEY) | (64 << 16)

STATE_DIR = Path(
    os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state"))
) / "omarchy/apple-keyboard"
SETTINGS_PATH = STATE_DIR / "settings.json"
FNMODE_PATH = Path("/sys/module/hid_apple/parameters/fnmode")
HELPER = "/usr/lib/t7-apple-keyboard/helper"
HELPER_LEGACY = "/usr/lib/t7-apple-fnlock/helper"  # migracja z t7.apple-fnlock
CHECK_INTERVAL = 5.0
KEYMAP_INTERVAL = 15.0

DEFAULTS = {
    "fnmode": 1,             # 1 = media keys first (Fn "on")
    "numlock": False,        # keep NumLock off
}


def emit(kind: str, **fields: object) -> None:
    print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


# --- macOS-style preview keys (only on Apple keyboards) ---------------------

def _evdev_name(fd: int) -> str:
    raw = fcntl.ioctl(fd, EVIOCGNAME, bytes(256))
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


def _supported_keys(fd: int) -> set[int]:
    bits = fcntl.ioctl(fd, EVIOCGBIT_KEY, bytes(64))
    return {i for i in range(len(bits) * 8) if bits[i // 8] & (1 << (i % 8))}


def apple_preview_keyboard_paths() -> set[str]:
    """evdev nodes of Apple keyboards that can emit a preview key. Others untouched."""
    result: set[str] = set()
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            name = _evdev_name(fd)
            supported = _supported_keys(fd)
        except OSError:
            os.close(fd)
            continue
        os.close(fd)
        if "apple" not in name.lower():
            continue
        if supported & PREVIEW_KEYS.keys():
            result.add(path)
    return result


def rescan_preview_keys(poller: select.poll, preview_fds: dict[int, str]) -> None:
    """Sync listened evdev fds with currently present Apple preview keyboards."""
    wanted = apple_preview_keyboard_paths()
    for fd, path in list(preview_fds.items()):
        if path not in wanted:
            try:
                poller.unregister(fd)
            except (KeyError, ValueError, OSError):
                pass
            try:
                os.close(fd)
            except OSError:
                pass
            del preview_fds[fd]
    have = set(preview_fds.values())
    for path in sorted(wanted - have):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        poller.register(fd, select.POLLIN)
        preview_fds[fd] = path


def dispatch_preview(action: tuple[str, str], code: int, device: str) -> None:
    """Fire-and-forget Omarchy shell call; never blocks key handling."""
    target, method = action
    shell = shutil.which("omarchy-shell")
    key_name = {KEY_SCALE: "KEY_SCALE", KEY_ALL_APPLICATIONS: "KEY_ALL_APPLICATIONS"}.get(code, str(code))
    emit("key", key=key_name, keycode=code, device=device, target=target, method=method)
    if shell is None:
        error("omarchy-shell nie znaleziony — nie można wywołać podglądu")
        return
    try:
        subprocess.Popen(
            [shell, "-q", target, method],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        error(f"Nie można wywołać omarchy-shell: {exc}")


def handle_preview_event(data: bytes, device: str) -> None:
    for offset in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
        _sec, _usec, kind, code, value = struct.unpack("@llHHI", data[offset : offset + EVENT_SIZE])
        # Only a real press; ignore release (0) and autorepeat (2).
        if kind == EV_KEY and value == KEY_PRESS and code in PREVIEW_KEYS:
            dispatch_preview(PREVIEW_KEYS[code], code, device)


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(data, dict):
        return settings
    if data.get("fnmode") in (1, 2):
        settings["fnmode"] = int(data["fnmode"])
    if isinstance(data.get("numlock"), bool):
        settings["numlock"] = data["numlock"]
    return settings


def notify(message: str) -> None:
    try:
        subprocess.run(
            ["notify-send", "-a", "Apple Keyboard", message],
            check=False,
            capture_output=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        pass


_last_error = 0.0


def error(message: str) -> None:
    global _last_error
    now = time.monotonic()
    if now - _last_error < 30:
        return
    _last_error = now
    emit("error", message=message)
    notify(message)


def log(message: str) -> None:
    """Non-intrusive diagnostic: goes to the shell log, no desktop popup."""
    emit("error", message=message)


def helper_path() -> str:
    """New name if installed; fall back to legacy t7.apple-fnlock helper until sudo install.sh."""
    return HELPER if os.path.exists(HELPER) else HELPER_LEGACY


def helper(*args: str) -> bool:
    try:
        result = subprocess.run(
            ["pkexec", helper_path(), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        error(f"Nie można uruchomić helpera: {exc}")
        return False
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        error("Helper odmówił: " + (detail[-1] if detail else f"kod {result.returncode}"))
        return False
    return True


def hyprctl(*args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["hyprctl", *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def read_fnmode() -> int | None:
    try:
        return int(FNMODE_PATH.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def apple_numlock_leds():
    """LED sysfs nodes for Apple keyboards only: inputN -> /sys/class/input/inputN/name."""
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


def numlock_led_state() -> tuple[int, int] | None:
    """(Apple keyboards lit, total Apple keyboards) from kernel LED sysfs.

    hid_apple checks LED_NUML on the real input device before remapping
    J/K/L/U/I/O to 1/2/3/4/5/6, so this — not hyprctl's XKB state — is what
    actually controls the mangled letters. Other keyboards are ignored.
    """
    leds = apple_numlock_leds()
    if not leds:
        return None
    values = []
    for led, _name in leds:
        try:
            values.append(int((led / "brightness").read_text(encoding="ascii").strip()))
        except (OSError, ValueError):
            values.append(0)
    return sum(values), len(values)


def set_fnmode(value: int) -> bool:
    if helper("fnmode", str(value)):
        emit("fnmode", value=value)
        return True
    return False


def enforce_numlock(want_on: bool) -> None:
    state = numlock_led_state()
    if state is None:
        error("Nie znaleziono diod NumLock w /sys/class/leds")
        return
    lit, total = state
    is_on = lit > 0
    emit("numlock", on=is_on, lit=lit, keyboards=total)
    if is_on == want_on:
        return
    if helper("numlock", "on" if want_on else "off"):
        emit("numlock", on=want_on, lit=total if want_on else 0, keyboards=total)
    else:
        error("Nie udało się ustawić diody NumLock — sprawdź helper")


def enforce(settings: dict, mode: int, first_run: bool = False) -> None:
    # Runtime default for keyboards connected later. No user config file is edited.
    if first_run:
        hyprctl("eval", "hl.config({ input = { numlock_by_default = false } })")

    current = read_fnmode()
    if current is None:
        error("Brak parametru hid_apple fnmode — moduł hid_apple nie jest załadowany?")
    else:
        emit("fnmode", value=current)
        if current != mode:
            set_fnmode(mode)

    enforce_numlock(settings["numlock"])


def handle_command(line: str, settings: dict, state: dict) -> None:
    try:
        command = json.loads(line)
    except ValueError:
        return
    if not isinstance(command, dict):
        return
    action = command.get("cmd")
    if action == "toggle":
        state["mode"] = 2 if state["mode"] == 1 else 1
        set_fnmode(state["mode"])
        notify("Tryb klawiszy: " + ("media (Fn on)" if state["mode"] == 1 else "F-klawisze"))
    elif action == "enforce":
        enforce(settings, state["mode"])
    elif action == "status":
        emit("status", fnmode=read_fnmode(), numlockLEDs=numlock_led_state())


def regen_keymap() -> None:
    """Rebuild the no-NumLock keymap if the real layout changed; never fatal."""
    try:
        result = keymap.regenerate(apply=True)
    except Exception as exc:  # noqa: BLE001 - keymap automation must not break NumLock
        emit("error", message=f"keymap regenerate failed: {exc}")
        return
    if result.get("changed") or not result.get("ok"):
        emit("keymap", **result)


def main() -> int:
    settings = load_settings()
    state = {"mode": int(settings["fnmode"])}

    enforce(settings, state["mode"], first_run=True)
    next_check = time.monotonic() + CHECK_INTERVAL

    poller = select.poll()
    stdin_fd = sys.stdin.fileno()
    poller.register(stdin_fd, select.POLLIN)

    # macOS-style preview keys: only Apple keyboards, listened read-only.
    preview_fds: dict[int, str] = {}
    rescan_preview_keys(poller, preview_fds)
    next_key_rescan = time.monotonic() + CHECK_INTERVAL

    # Keep the no-NumLock keymap in sync with the real layout automatically.
    regen_keymap()
    keymap_check = time.monotonic() + KEYMAP_INTERVAL

    stdin_buffer = ""

    while True:
        wait_ms = max(50, min(500, int((next_check - time.monotonic()) * 1000)))
        for fd, event in poller.poll(wait_ms):
            if fd == stdin_fd:
                chunk = os.read(fd, 4096)
                if not chunk:
                    return 0
                stdin_buffer += chunk.decode("utf-8", "replace")
                while "\n" in stdin_buffer:
                    line, stdin_buffer = stdin_buffer.split("\n", 1)
                    handle_command(line, settings, state)
            elif fd in preview_fds:
                device = preview_fds[fd]
                if event & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                    try:
                        poller.unregister(fd)
                    except (KeyError, ValueError, OSError):
                        pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    del preview_fds[fd]
                    continue
                try:
                    data = os.read(fd, EVENT_SIZE * 64)
                except (BlockingIOError, InterruptedError):
                    # nothing to read right now; keep listening
                    continue
                except OSError:
                    # device gone (ENODEV) or unreadable; drop it, rescan will re-add
                    try:
                        poller.unregister(fd)
                    except (KeyError, ValueError, OSError):
                        pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    del preview_fds[fd]
                    continue
                handle_preview_event(data, device)
        now = time.monotonic()
        if now >= next_check:
            enforce(settings, state["mode"])
            next_check = now + CHECK_INTERVAL
        if now >= next_key_rescan:
            rescan_preview_keys(poller, preview_fds)
            next_key_rescan = now + CHECK_INTERVAL
        if now >= keymap_check:
            regen_keymap()
            keymap_check = now + KEYMAP_INTERVAL


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
