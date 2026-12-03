import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))

import fnlock  # noqa: E402
import helper  # noqa: E402
import keymap  # noqa: E402


class SettingsTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(fnlock.DEFAULTS["fnmode"], 1)
        self.assertIs(fnlock.DEFAULTS["numlock"], False)

    def test_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps({
                "fnmode": 99,
                "numlock": "yes",
            }), encoding="utf-8")
            original = fnlock.SETTINGS_PATH
            fnlock.SETTINGS_PATH = path
            try:
                settings = fnlock.load_settings()
            finally:
                fnlock.SETTINGS_PATH = original
        self.assertEqual(settings["fnmode"], 1)
        self.assertIs(settings["numlock"], False)


class EvdevTest(unittest.TestCase):
    def test_event_layout(self):
        blob = helper.event(1, 69, 1)  # EV_KEY, KEY_NUMLOCK, press
        self.assertEqual(len(blob), 24)
        self.assertEqual(struct.unpack("@llHHI", blob), (0, 0, 1, 69, 1))

    def test_fn_bit_position(self):
        bits = bytearray(64)
        bits[fnlock.KEY_FN // 8] |= 1 << (fnlock.KEY_FN % 8)
        self.assertTrue(bits[fnlock.KEY_FN // 8] & (1 << (fnlock.KEY_FN % 8)))


class NumlockLedTest(unittest.TestCase):
    def test_read_current_state(self):
        state = fnlock.numlock_led_state()
        self.assertIsNotNone(state)
        lit, total = state
        self.assertGreaterEqual(total, 1)
        self.assertGreaterEqual(lit, 0)
        self.assertLessEqual(lit, total)


class KeymapTest(unittest.TestCase):
    SAMPLE = (
        'xkb_compatibility "x" {\n'
        '\tindicator "Caps Lock" {\n\t\twhichModState= locked;\n\t\tmodifiers= Lock;\n\t};\n'
        '\tindicator "Num Lock" {\n\t\twhichModState= locked;\n\t\tmodifiers= NumLock;\n\t};\n'
        '};\n'
    )

    def test_strip_numlock_led(self):
        out = keymap.strip_numlock_led(self.SAMPLE)
        self.assertNotIn("modifiers= NumLock;", out)
        self.assertIn("modifiers= Lock;", out)          # Caps Lock untouched
        self.assertIn('indicator "Num Lock" {', out)     # name kept
        self.assertTrue(keymap.numlock_led_disabled(out))

    def test_already_disabled(self):
        sample = self.SAMPLE.replace("\t\tmodifiers= NumLock;\n", "")
        self.assertTrue(keymap.numlock_led_disabled(keymap.strip_numlock_led(sample)))


class PreviewKeysTest(unittest.TestCase):
    def _event(self, kind, code, value):
        return struct.pack("@llHHI", 0, 0, kind, code, value)

    def test_keycodes_and_actions(self):
        self.assertEqual(fnlock.KEY_SCALE, 120)
        self.assertEqual(fnlock.KEY_ALL_APPLICATIONS, 204)
        self.assertEqual(fnlock.PREVIEW_KEYS[fnlock.KEY_SCALE], fnlock.WINDOW_PREVIEW_ACTION)
        self.assertEqual(fnlock.PREVIEW_KEYS[fnlock.KEY_ALL_APPLICATIONS], fnlock.APP_PREVIEW_ACTION)
        self.assertEqual(fnlock.WINDOW_PREVIEW_ACTION, ("io.github.qempexe.altscape", "open"))
        self.assertEqual(fnlock.APP_PREVIEW_ACTION, ("omarchy.dock", "apps"))

    def test_only_press_not_release_or_repeat(self):
        calls = []
        original = fnlock.dispatch_preview
        fnlock.dispatch_preview = lambda action, code, device: calls.append((action, code, device))
        try:
            blob = b"".join([
                self._event(1, fnlock.KEY_SCALE, 1),   # press -> fire
                self._event(1, fnlock.KEY_SCALE, 2),   # autorepeat -> ignore
                self._event(1, fnlock.KEY_SCALE, 0),   # release -> ignore
                self._event(1, fnlock.KEY_ALL_APPLICATIONS, 1),  # press -> fire
                self._event(1, 57, 1),                 # space -> ignore
                self._event(0, fnlock.KEY_SCALE, 1),   # EV_SYN -> ignore
            ])
            fnlock.handle_preview_event(blob, "/dev/input/event8")
        finally:
            fnlock.dispatch_preview = original
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], fnlock.KEY_SCALE)
        self.assertEqual(calls[1][1], fnlock.KEY_ALL_APPLICATIONS)
        self.assertEqual(calls[0][2], "/dev/input/event8")

    def test_apple_only_filter(self):
        # only devices whose name contains "apple" AND can emit a preview key
        fakes = {
            "/dev/input/event0": ("yichip-wireless-device", {57, fnlock.KEY_SCALE}),
            "/dev/input/event8": ("Apple Inc. Apple Keyboard", {57, fnlock.KEY_SCALE, fnlock.KEY_ALL_APPLICATIONS}),
            "/dev/input/event9": ("Apple Inc. Apple Keyboard", {113, 114, 115}),  # consumer control, no preview keys
            "/dev/input/event3": ("AT Translated Set 2 keyboard", {57, fnlock.KEY_SCALE}),
        }
        original_glob = fnlock.glob.glob
        original_open = fnlock.os.open
        original_close = fnlock.os.close
        original_name = fnlock._evdev_name
        original_supported = fnlock._supported_keys
        opened = {}
        fnlock.glob.glob = lambda pattern: sorted(fakes)
        def fake_open(path, flags):
            opened[id(opened)] = path
            return 1000 + list(sorted(fakes)).index(path)
        fnlock.os.open = fake_open
        fnlock.os.close = lambda fd: None
        fd_paths = {1000 + i: p for i, p in enumerate(sorted(fakes))}
        fnlock._evdev_name = lambda fd: fakes[fd_paths[fd]][0]
        fnlock._supported_keys = lambda fd: fakes[fd_paths[fd]][1]
        try:
            result = fnlock.apple_preview_keyboard_paths()
        finally:
            fnlock.glob.glob = original_glob
            fnlock.os.open = original_open
            fnlock.os.close = original_close
            fnlock._evdev_name = original_name
            fnlock._supported_keys = original_supported
        self.assertEqual(result, {"/dev/input/event8"})


if __name__ == "__main__":
    unittest.main()
