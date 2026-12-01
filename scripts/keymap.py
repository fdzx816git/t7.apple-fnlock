#!/usr/bin/env python3
"""Automatically regenerate the no-NumLock keymap used by `input:kb_file`.

Reads the effective Hyprland layout (kb_rules / kb_model / kb_layout /
kb_variant / kb_options), recompiles it with xkbcli, removes the
`modifiers= NumLock;` line from the `indicator "Num Lock"` block and writes
it atomically. Writing is followed by `hyprctl reload` only when the file
actually changed, so nothing happens when the layout is stable.

Why: Hyprland's CInputManager::updateKeyboardsLeds sends the NumLock LED
state to *every* keyboard, which over Bluetooth wakes the Apple keyboard
and delays the next key. A keymap without a live Num Lock indicator means
Hyprland always broadcasts numlock=0. The NumLock modifier itself still works.

Usage:
    python3 keymap.py                # regenerate + reload if changed
    python3 keymap.py --no-apply     # write file only
    python3 keymap.py --stdout       # print to stdout, do not write
    python3 keymap.py --check        # report settings, do not write

Can also be imported: keymap.regenerate(apply=True).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HYPRCTL = shutil.which("hyprctl") or "hyprctl"
XKBCLI = shutil.which("xkbcli") or "xkbcli"

CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
DEFAULT_TARGET = CONFIG_HOME / "hypr" / "keymap-no-numlock.xkb"

# indicator "Num Lock" { ... modifiers= NumLock; ... };
NUMLOCK_INDICATOR_RE = re.compile(
    r'(indicator\s+"Num Lock"\s*\{)(.*?)(\};)', re.DOTALL
)
MODIFIERS_NUMLOCK_RE = re.compile(r"\s*modifiers\s*=\s*NumLock\s*;", re.IGNORECASE)

LAYOUT_OPTIONS = (
    "kb_rules",
    "kb_model",
    "kb_layout",
    "kb_variant",
    "kb_options",
)


def hyprctl_option(name: str) -> str:
    """Read an effective Hyprland string option; empty string if unavailable."""
    try:
        proc = subprocess.run(
            [HYPRCTL, "-j", "getoption", name],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    if isinstance(data, dict):
        value = data.get("str")
        return value if isinstance(value, str) else ""
    return ""


def current_layout() -> dict | None:
    """Effective RMLVO; None when Hyprland cannot be queried.

    `kb_layout` must be readable, otherwise we refuse to guess a layout and
    overwrite a working keymap with a wrong one.
    """
    values = {name: hyprctl_option(f"input:{name}") for name in LAYOUT_OPTIONS}
    if not values["kb_layout"].strip():
        return None
    return values


def kb_file_path() -> Path | None:
    """Where Hyprland reads the keymap; None if `input:kb_file` is unset."""
    raw = hyprctl_option("input:kb_file").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        # Hyprland resolves kb_file relative to the current config path.
        path = CONFIG_HOME / "hypr" / raw
    return path


def is_managed_target(path: Path) -> bool:
    """Only ever overwrite the keymap file this script generates."""
    try:
        return path.resolve() == DEFAULT_TARGET.resolve()
    except OSError:
        return False


def compile_keymap(layout: dict) -> str:
    args = [XKBCLI, "compile-keymap"]
    if layout.get("kb_rules"):
        args += ["--rules", layout["kb_rules"]]
    if layout.get("kb_model"):
        args += ["--model", layout["kb_model"]]
    if layout.get("kb_layout"):
        args += ["--layout", layout["kb_layout"]]
    if layout.get("kb_variant"):
        args += ["--variant", layout["kb_variant"]]
    if layout.get("kb_options"):
        args += ["--options", layout["kb_options"]]
    proc = subprocess.run(
        args, check=True, capture_output=True, text=True, timeout=30
    )
    return proc.stdout


def strip_numlock_led(keymap: str) -> str:
    """Remove `modifiers= NumLock;` from the `indicator "Num Lock"` block."""

    def repl(match: re.Match) -> str:
        body = MODIFIERS_NUMLOCK_RE.sub("", match.group(2))
        return match.group(1) + body + match.group(3)

    return NUMLOCK_INDICATOR_RE.sub(repl, keymap)


def numlock_led_disabled(keymap: str) -> bool:
    """True if no `Num Lock` indicator can ever activate."""
    match = NUMLOCK_INDICATOR_RE.search(keymap)
    if not match:
        return True  # no indicator at all
    return not MODIFIERS_NUMLOCK_RE.search(match.group(2))


def validate(keymap: str) -> bool:
    """Make sure xkbcommon can compile the modified keymap."""
    try:
        proc = subprocess.run(
            [XKBCLI, "compile-keymap", "--from-xkb", "-", "--test"],
            check=False,
            capture_output=True,
            text=True,
            input=keymap,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def write_atomic(path: Path, text: str) -> bool:
    """Returns True if the file content changed."""
    try:
        old = path.read_text(encoding="utf-8")
    except OSError:
        old = None
    if old == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def regenerate(apply: bool = True) -> dict:
    """Rebuild the keymap from current Hyprland layout settings.

    No-op (ok=True) when `input:kb_file` does not point at our generated file:
    a user-managed keymap must never be overwritten, and nothing needs
    regenerating when `kb_file` is unused.
    """
    layout = current_layout()
    kb_file = kb_file_path()
    target = kb_file if kb_file is not None else DEFAULT_TARGET
    if layout is None:
        return {"ok": False, "changed": False, "applied": False, "target": str(target),
                "error": "cannot read effective layout from hyprctl"}
    if kb_file is None or not is_managed_target(kb_file):
        return {"ok": True, "changed": False, "applied": False, "target": str(target),
                "settings": layout, "skipped": "kb_file is not the generated keymap"}
    try:
        keymap = strip_numlock_led(compile_keymap(layout))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"ok": False, "changed": False, "applied": False, "target": str(target),
                "settings": layout, "error": str(exc)}
    if not validate(keymap) or not numlock_led_disabled(keymap):
        return {"ok": False, "changed": False, "applied": False, "target": str(target),
                "settings": layout, "error": "keymap validation failed"}
    changed = write_atomic(target, keymap)
    applied = False
    if changed and apply and shutil.which(HYPRCTL):
        try:
            subprocess.run([HYPRCTL, "reload"], check=False, capture_output=True, timeout=10)
            applied = True
        except (OSError, subprocess.SubprocessError):
            applied = False
    return {"ok": True, "changed": changed, "applied": applied, "target": str(target),
            "settings": layout}


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "--check":
        kb_file = kb_file_path()
        print(json.dumps({"settings": current_layout(), "target": str(kb_file) if kb_file else "",
                          "kb_file": hyprctl_option("input:kb_file"),
                          "managed": bool(kb_file and is_managed_target(kb_file))},
                         ensure_ascii=False, indent=1))
        return 0
    if mode == "--stdout":
        layout = current_layout()
        if layout is None:
            print("cannot read effective layout from hyprctl", file=sys.stderr)
            return 1
        print(strip_numlock_led(compile_keymap(layout)))
        return 0
    result = regenerate(apply=mode != "--no-apply")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except KeyboardInterrupt:
        sys.exit(0)
