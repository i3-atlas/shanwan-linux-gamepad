#!/bin/bash
# Install twin-gamepad-linux system-wide. Every file written is listed in
# /opt/twin-gamepad/INSTALLED_FILES so scripts/uninstall.sh can remove it.
#
# Usage: sudo scripts/install.sh [-y] [--no-hide-kernel-nodes] [--no-enable]
set -euo pipefail

PREFIX=/opt/twin-gamepad
ASSUME_YES=0 HIDE=1 ENABLE=1
for arg in "$@"; do
    case "$arg" in
        -y|--yes) ASSUME_YES=1 ;;
        --no-hide-kernel-nodes) HIDE=0 ;;
        --no-enable) ENABLE=0 ;;
        -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

SRC=$(cd "$(dirname "$0")/.." && pwd)
[ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0 $*" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
    || { echo "Python >= 3.11 required" >&2; exit 1; }

cat <<EOF
This will:
  - copy the driver to $PREFIX and create /usr/local/bin/twin-gamepad
  - create the system user/group 'twin-gamepad' (systemd-sysusers)
  - install udev rules giving that group access to the 20bc:5500 hidraw nodes and /dev/uinput
$( [ $HIDE = 1 ] && echo "  - install a udev rule hiding the kernel's (silent) 20bc:5500 input nodes from games" )
  - load the 'uinput' module at boot (/etc/modules-load.d/twin-gamepad.conf)
  - install twin-gamepad.service$( [ $ENABLE = 1 ] && echo " and enable/start it" )
No kernel module is blacklisted or unbound.
EOF
if [ $ASSUME_YES = 0 ]; then
    read -r -p "Continue? [y/N] " ans
    [[ "$ans" =~ ^[yYsS] ]] || { echo "aborted"; exit 1; }
fi

MANIFEST=$PREFIX/INSTALLED_FILES
install -d -m 755 "$PREFIX"
: > "$MANIFEST.tmp"
put() { # mode src dst
    install -D -m "$1" "$2" "$3"
    echo "$3" >> "$MANIFEST.tmp"
    echo "  installed $3"
}

rm -rf "$PREFIX/twin_gamepad"
for f in "$SRC"/src/twin_gamepad/*.py; do
    put 644 "$f" "$PREFIX/twin_gamepad/$(basename "$f")"
done
put 644 "$SRC/README.md" "$PREFIX/README.md"
tmp=$(mktemp)
printf '#!/bin/sh\nPYTHONPATH=%s PYTHONDONTWRITEBYTECODE=1 exec /usr/bin/python3 -m twin_gamepad "$@"\n' "$PREFIX" > "$tmp"
put 755 "$tmp" /usr/local/bin/twin-gamepad
rm -f "$tmp"

put 644 "$SRC/systemd/twin-gamepad.sysusers" /etc/sysusers.d/twin-gamepad.conf
systemd-sysusers /etc/sysusers.d/twin-gamepad.conf

put 644 "$SRC/udev/70-twin-gamepad.rules" /etc/udev/rules.d/70-twin-gamepad.rules
if [ $HIDE = 1 ]; then
    put 644 "$SRC/udev/71-twin-gamepad-hide-kernel-nodes.rules" /etc/udev/rules.d/71-twin-gamepad-hide-kernel-nodes.rules
fi

printf 'uinput\n' > /etc/modules-load.d/twin-gamepad.conf
echo /etc/modules-load.d/twin-gamepad.conf >> "$MANIFEST.tmp"
modprobe uinput

if [ ! -e /etc/twin-gamepad/twin-gamepad.conf ]; then
    put 644 "$SRC/systemd/twin-gamepad.conf" /etc/twin-gamepad/twin-gamepad.conf
else
    echo "  kept existing /etc/twin-gamepad/twin-gamepad.conf"
fi
put 644 "$SRC/systemd/twin-gamepad.service" /etc/systemd/system/twin-gamepad.service
mv "$MANIFEST.tmp" "$MANIFEST"

udevadm control --reload
udevadm trigger --action=change --subsystem-match=hidraw --subsystem-match=misc --subsystem-match=input
systemctl daemon-reload
if [ $ENABLE = 1 ]; then
    systemctl enable --now twin-gamepad.service
    echo "service started: journalctl -u twin-gamepad -f"
fi
echo "done. Uninstall with: sudo $SRC/scripts/uninstall.sh"
