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


if __name__ == "__main__":
    unittest.main()
