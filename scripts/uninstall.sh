#!/bin/bash
# Remove everything scripts/install.sh installed (listed in INSTALLED_FILES).
# The 'twin-gamepad' system user is left in place (harmless); remove it with
# 'userdel twin-gamepad' if wanted.
set -euo pipefail
PREFIX=/opt/twin-gamepad
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0" >&2; exit 1; }

systemctl disable --now twin-gamepad.service 2>/dev/null || true
if [ -f "$PREFIX/INSTALLED_FILES" ]; then
    while read -r f; do
        case "$f" in
            /opt/twin-gamepad/*|/usr/local/bin/twin-gamepad|/etc/sysusers.d/twin-gamepad.conf|\
            /etc/udev/rules.d/7[01]-twin-gamepad*.rules|/etc/modules-load.d/twin-gamepad.conf|\
            /etc/twin-gamepad/*|/etc/systemd/system/twin-gamepad.service)
                rm -f -- "$f" && echo "  removed $f" ;;
            *) echo "  skipped unexpected path $f" ;;
        esac
    done < "$PREFIX/INSTALLED_FILES"
    rm -f "$PREFIX/INSTALLED_FILES"
fi
rm -rf "$PREFIX/twin_gamepad"
rmdir "$PREFIX" /etc/twin-gamepad 2>/dev/null || true
systemctl daemon-reload
udevadm control --reload
udevadm trigger --action=change --subsystem-match=hidraw --subsystem-match=misc --subsystem-match=input
echo "uninstalled (extra files you added to /etc/twin-gamepad, e.g. mapping.toml, were kept)"
