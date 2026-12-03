#!/bin/bash
# Undo the privileged setup done by install.sh.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Uruchom: sudo ./uninstall.sh" >&2; exit 1; }

rm -f /usr/lib/t7-apple-keyboard/helper
rmdir /usr/lib/t7-apple-keyboard 2>/dev/null || true
rm -f /usr/share/polkit-1/actions/com.t7.apple-keyboard.policy
rm -f /etc/udev/rules.d/99-t7-apple-keyboard.rules
# sprzątanie po starej nazwie (migracja t7.apple-fnlock -> t7.apple-keyboard)
rm -f /usr/lib/t7-apple-fnlock/helper
rmdir /usr/lib/t7-apple-fnlock 2>/dev/null || true
rm -f /usr/share/polkit-1/actions/com.t7.apple-fnlock.policy
rm -f /etc/udev/rules.d/99-t7-apple-fnlock.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=input

echo "Usunięto helper, politykę polkit i regułę udev."
