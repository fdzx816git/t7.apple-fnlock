#!/bin/bash
# One-time privileged setup for t7.apple-keyboard.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Uruchom: sudo ./install.sh" >&2; exit 1; }

plugin_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
helper_dir=/usr/lib/t7-apple-keyboard
policy=/usr/share/polkit-1/actions/com.t7.apple-keyboard.policy
udev_rule=/etc/udev/rules.d/99-t7-apple-keyboard.rules

install -Dm755 "$plugin_dir/scripts/helper.py" "$helper_dir/helper"

cat > "$policy" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
  "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <action id="com.t7.apple-keyboard.use">
    <description>Set Apple keyboard Fn mode and NumLock</description>
    <message>Authenticate to change Apple keyboard settings</message>
    <defaults>
      <allow_any>no</allow_any>
      <allow_inactive>no</allow_inactive>
      <allow_active>yes</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/lib/t7-apple-keyboard/helper</annotate>
    <annotate key="org.freedesktop.policykit.exec.allow_gui">true</annotate>
  </action>
</policyconfig>
XML
chmod 644 "$policy"

# Let the active desktop session read KEY_FN from Apple keyboards without
# adding the user to the unrestricted `input` group.
cat > "$udev_rule" <<'RULES'
SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_VENDOR_ID}=="05ac", TAG+="uaccess"
SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_VENDOR_ID}=="004c", TAG+="uaccess"
RULES
chmod 644 "$udev_rule"

udevadm control --reload-rules
udevadm trigger --subsystem-match=input

echo "Gotowe. Helper, polityka polkit i reguła udev zainstalowane."
echo "Włącz plugin: omarchy plugin enable t7.apple-keyboard"
echo "Przytrzymaj Fn przez 10 s, aby przełączyć media / F-klawisze."
