#!/bin/sh
# The last step of an install over the network (make-pxe.sh --batch): this machine is finished, so its next network boot must start its own disk.
# It tells the server (pxe-http.py) and leaves a mark on the EFI partition for the menu of a later batch. A machine that cannot reach the server
# powers off: with the network first in its boot order a restart would bring it back to the INSTALL menu.
cmdline="${EFDI_CMDLINE:-/proc/cmdline}"; target="${EFDI_TARGET:-/target}"
server="$(sed -n 's#.*url=\(http://[^/ ]*\)/.*#\1#p' "$cmdline")"
mac="$(sed -n 's/.*BOOTIF=01-\([0-9A-Fa-f:-]*\).*/\1/p' "$cmdline" | tr 'A-F:' 'a-f-')"
[ ! -d "$target/boot/efi/EFI/debian" ] || touch "$target/boot/efi/EFI/debian/efdi-installed"
sync
n=0
until wget -q -t 1 -T 10 -O /dev/null "$server/finished/$mac"; do
    n=$((n + 1))
    [ "$n" -lt 10 ] || { debconf-set debian-installer/exit/poweroff true; break; }
    sleep 3
done
