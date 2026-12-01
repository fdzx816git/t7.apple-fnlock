#!/usr/bin/env python3
"""Apple keyboard NumLock guard.

Keeps NumLock off on Apple keyboards only. hid_apple maps J/K/L/U/I/O to
1/2/3/4/5/6 while LED_NUML is set on the real input device, so a lit NumLock
LED turns the keyboard into a numeric keypad. It also enforces fnmode=1
(media keys first) by default.

Only privileged operations are delegated to the root helper through pkexec:
  * writing /sys/module/hid_apple/parameters/fnmode
  * clearing the Apple keyboards' NumLock LED
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import keymap  # noqa: E402  (regenerate no-NumLock keymap automatically)

KEY_FN = 464

STATE_DIR = Path(
    os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state"))
) / "omarchy/apple-fnlock"
SETTINGS_PATH = STATE_DIR / "settings.json"
FNMODE_PATH = Path("/sys/module/hid_apple/parameters/fnmode")
HELPER = "/usr/lib/t7-apple-fnlock/helper"
CHECK_INTERVAL = 5.0
KEYMAP_INTERVAL = 15.0

DEFAULTS = {
    "fnmode": 1,             # 1 = media keys first (Fn "on")
    "numlock": False,        # keep NumLock off
}


def emit(kind: str, **fields: object) -> None:
    print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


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
            ["notify-send", "-a", "Apple FnLock", message],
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


def helper(*args: str) -> bool:
    try:
        result = subprocess.run(
            ["pkexec", HELPER, *args],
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

    # Keep the no-NumLock keymap in sync with the real layout automatically.
    regen_keymap()
    keymap_check = time.monotonic() + KEYMAP_INTERVAL

    stdin_buffer = ""

    while True:
        wait_ms = max(50, min(500, int((next_check - time.monotonic()) * 1000)))
        for fd, _event in poller.poll(wait_ms):
            if fd == stdin_fd:
                chunk = os.read(fd, 4096)
                if not chunk:
                    return 0
                stdin_buffer += chunk.decode("utf-8", "replace")
                while "\n" in stdin_buffer:
                    line, stdin_buffer = stdin_buffer.split("\n", 1)
                    handle_command(line, settings, state)
        now = time.monotonic()
        if now >= next_check:
            enforce(settings, state["mode"])
            next_check = now + CHECK_INTERVAL
        if now >= keymap_check:
            regen_keymap()
            keymap_check = now + KEYMAP_INTERVAL


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
