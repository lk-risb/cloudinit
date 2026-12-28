#!/bin/sh
# Installer media first (runs in preseed/early_command, busybox sh, before cdrom-detect). Unattended, the installer looks for its own stick
# about 3 s after the kernel starts, waits 9 s for a CD drive (a USB stick is not one), scans the USB disks ONCE and then stops on
# "No device for installation media was detected. Load drivers from removable media?" (2026-11-19, seen on a real HP laptop; reproduced in QEMU with
# a USB stick that appears 25 s after boot). Booted by hand, the language and keyboard questions give a slow stick that time; preseeded,
# nothing does. This waits up to EFDI_MEDIA_WAIT_S seconds (90) for a disk or CD that carries an ISO 9660 file system (the stick, or a
# CD), then lets udev finish, so cdrom-detect finds the media on its first look. It returns at once when the media is already there and
# never fails the install: without media after the wait, the installer's own question still comes.
BLOCK="${EFDI_BLOCKROOT:-/sys/block}"; DEV="${EFDI_DEVROOT:-/dev}"; WAIT="${EFDI_MEDIA_WAIT_S:-90}"; CONSOLE="${EFDI_CONSOLE:-/dev/console}"
n=0
while :; do
    for b in "$BLOCK"/*; do
        d="${b##*/}"
        case "$d" in loop*|ram*|zram*|dm-*|md*|'*') continue ;; esac
        # ISO 9660: "CD001" at byte 32769 (the primary volume descriptor in sector 16). A hybrid stick carries it on the whole disk.
        if [ "$(dd if="$DEV/$d" bs=1 skip=32769 count=5 2>/dev/null)" = CD001 ]; then
            echo "install: installer media found on $d after ${n}s" >&2
            [ "$n" = 0 ] || echo "install: installer media found on $d after ${n}s" 2>/dev/null >> "$CONSOLE"
            udevadm settle 2>/dev/null || true
            exit 0
        fi
    done
    [ "$n" = 0 ] && echo "install: waiting up to ${WAIT}s for the installer stick to appear" 2>/dev/null >> "$CONSOLE"
    n=$((n + 1)); [ "$n" -ge "$WAIT" ] && break
    sleep 1
done
echo "install: no installer media after ${WAIT}s (the kernel does not see the stick: try another USB port, or check the stick with write-usb.sh)" 2>/dev/null >> "$CONSOLE"
echo "install: no installer media after ${WAIT}s" >&2
exit 0
