#!/bin/bash
# Capture raw USB traffic of the 20bc:5500 receiver with usbmon, below the HID
# layer. Answers "does the device send anything at all?" independently of
# hid_betopff/hidraw. Needs root. Loads the usbmon module (not unloaded).
#
# Usage: sudo scripts/usbmon-capture.sh [seconds] [output-file]
set -euo pipefail
DURATION=${1:-15}
OUT=${2:-usbmon-20bc-5500-$(date +%Y%m%d-%H%M%S).txt}
VID=20bc PID=5500

[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
dev=""
for d in /sys/bus/usb/devices/*; do
    [ -f "$d/idVendor" ] || continue
    if [ "$(cat "$d/idVendor")" = "$VID" ] && [ "$(cat "$d/idProduct")" = "$PID" ]; then dev=$d; break; fi
done
[ -n "$dev" ] || { echo "receiver $VID:$PID not found" >&2; exit 1; }
bus=$(cat "$dev/busnum"); addr=$(printf '%03d' "$(cat "$dev/devnum")")

modprobe usbmon
mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug
src=/sys/kernel/debug/usb/usbmon/${bus}u
[ -r "$src" ] || { echo "$src not available" >&2; exit 1; }

echo "bus $bus device $addr ($dev) - capturing ${DURATION}s into $OUT"
echo "Press buttons / move sticks on BOTH controllers now."
# Text format: URB-tag timestamp event(S/C) type:bus:dev:ep status length = data
timeout "$DURATION" cat "$src" | grep --line-buffered ":$bus:$addr:" | tee "$OUT" || true
echo
echo "saved $(wc -l < "$OUT") lines to $OUT"
echo "Ii = interrupt IN (reports from device), Io = interrupt OUT, Ci/Co = control transfers."
