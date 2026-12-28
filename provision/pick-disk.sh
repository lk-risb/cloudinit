#!/bin/sh
# Generic installer: pick THE internal disk and hand it to the Debian installer (runs in partman/early_command, busybox sh).
# It refuses (exit 1, nothing is erased) unless exactly one disk is neither USB-attached nor removable. The boot stick is therefore never picked,
# and a machine with two internal disks stops instead of guessing: use a per-device installer (--disk) for it, or EFDI_PICK=smallest|largest|first
# (make-installer.sh --pick), which erases the smallest / largest / first-listed internal disk. Zero internal disks always refuses.
LIST="${EFDI_LIST_DEVICES:-list-devices disk}"; SYS="${EFDI_SYSFS:-/sys/block}"; SET="${EFDI_DEBCONF_SET:-debconf-set}"
n=0; pick=""; seen=""; cand=""; PICK="${EFDI_PICK:-}"; CMDLINE="${EFDI_CMDLINE:-/proc/cmdline}"
# The boot menu can set it too: add efdi_pick=smallest|largest|first to the kernel line (GRUB: e, BIOS menu: Tab). A value baked in at build time wins.
[ -n "$PICK" ] || PICK="$(sed -n 's/.*efdi_pick=\([a-z]*\).*/\1/p' "$CMDLINE" 2>/dev/null | head -n 1)"
for d in $($LIST); do
    b="${d#/dev/}"
    [ -e "$SYS/$b" ] || continue
    seen="$seen $d"
    case "$(readlink -f "$SYS/$b")" in */usb[0-9]*) continue ;; esac
    [ "$(cat "$SYS/$b/removable" 2>/dev/null)" = 0 ] || continue
    n=$((n + 1)); pick="$d"
    cand="$cand
$(cat "$SYS/$b/size" 2>/dev/null || echo 0) $d"
done
if [ "$n" -gt 1 ] && [ -n "$PICK" ]; then
    case "$PICK" in
        smallest) pick="$(echo "$cand" | sed '/^$/d' | sort -n | head -n 1 | cut -d' ' -f2)" ;;
        largest) pick="$(echo "$cand" | sed '/^$/d' | sort -n | tail -n 1 | cut -d' ' -f2)" ;;
        first) pick="$(echo "$cand" | sed '/^$/d' | head -n 1 | cut -d' ' -f2)" ;;
        *) echo "generic install: unknown EFDI_PICK=$PICK" >&2; exit 1 ;;
    esac
    n=1
fi
if [ "$n" != 1 ]; then
    echo "generic install: $n internal disks among:$seen. Refusing to erase anything; use an installer made with --disk." >&2
    exit 1
fi
$SET partman-auto/disk "$pick"
$SET grub-installer/bootdev "$pick"
