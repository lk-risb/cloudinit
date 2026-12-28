#!/bin/sh
# Wired first (runs in preseed/early_command, busybox sh, before the installer configures the network). The installer's automatic interface choice
# takes the first card that reports a link in about 3 seconds; on a laptop with Wi-Fi it can take the wireless card, find no network name or
# passphrase in the preseed and stop with "WPA/WPA2 PSK passphrase was either too long or too short". This waits up to EFDI_WIRED_WAIT_S seconds (20)
# for a PHYSICAL wired card with a carrier (cable in and the other end alive), skips wireless and virtual cards, and hands that card to the
# installer. With no cable it still hands over the first physical wired card (2026-11-19: leaving the choice to the installer took the Wi-Fi
# card on a real machine again and stopped on "Invalid passphrase"); only a machine with no wired card at all is left to the installer.
NET="${EFDI_NETROOT:-/sys/class/net}"; SET="${EFDI_DEBCONF_SET:-debconf-set}"; WAIT="${EFDI_WIRED_WAIT_S:-20}"
n=0
while :; do
    for d in "$NET"/*; do
        i="${d##*/}"
        [ "$i" = lo ] && continue
        [ -e "$d/wireless" ] || [ -e "$d/phy80211" ] && continue
        [ -e "$d/device" ] || continue
        ip link set dev "$i" up 2>/dev/null || ifconfig "$i" up 2>/dev/null
        if [ "$(cat "$d/carrier" 2>/dev/null)" = 1 ]; then
            echo "install: using the wired card $i" >&2
            $SET netcfg/choose_interface "$i"
            echo "$i" > "${EFDI_IFACE_FILE:-/tmp/efdi-iface}"      # net-wait.sh waits on this card
            exit 0
        fi
    done
    n=$((n + 1)); [ "$n" -ge "$WAIT" ] && break
    sleep 1
done
for d in "$NET"/*; do
    i="${d##*/}"
    [ "$i" = lo ] && continue
    [ -e "$d/wireless" ] || [ -e "$d/phy80211" ] && continue
    [ -e "$d/device" ] || continue
    echo "install: no wired card with a cable after ${WAIT}s; using the wired card $i anyway (never the Wi-Fi)" >&2
    $SET netcfg/choose_interface "$i"
    echo "$i" > "${EFDI_IFACE_FILE:-/tmp/efdi-iface}"
    exit 0
done
echo "install: no wired card at all after ${WAIT}s; the installer chooses by itself" >&2
exit 0
