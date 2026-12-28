#!/bin/sh
# Installer late_command: every PHYSICAL wired card that the installed system's /etc/network/interfaces does not already configure gets DHCP
# (/etc/network/interfaces.d/efdi-wired). The installer configures only the one card it used; on the first DHCP test (2026-11-17) the installed
# machine came up with no address, no gateway and no DNS on any card, so a machine whose cable sits in another port, or whose installer used
# another card, must still come up. dhcpcd (dhcpcd-base, installed by the preseed) keeps waiting for a cable instead of giving up.
#   sh wired-dhcp.sh [TARGET]      TARGET defaults to /target; EFDI_SYSNET overrides /sys/class/net (tests).
target="${1-/target}"; sys="${EFDI_SYSNET:-/sys/class/net}"
main="$target/etc/network/interfaces"; out="$target/etc/network/interfaces.d/efdi-wired"
mkdir -p "${out%/*}"
grep -qs '^source.*interfaces\.d' "$main" || printf '\nsource /etc/network/interfaces.d/*\n' >> "$main"
: > "$out"
for dir in "$sys"/*; do
    n="${dir##*/}"
    [ "$n" = lo ] && continue
    [ -e "$dir/device" ] || continue                                  # virtual cards (bridges, tunnels) have no device
    { [ -e "$dir/wireless" ] || [ -e "$dir/phy80211" ]; } && continue  # Wi-Fi: no network name or passphrase here
    [ "$(cat "$dir/type" 2>/dev/null)" = 1 ] || continue              # 1 = Ethernet
    grep -Eqs "^[[:space:]]*iface[[:space:]]+${n}[[:space:]]" "$main" && continue   # the installer configured it already (a second stanza would break ifup)
    printf 'allow-hotplug %s\niface %s inet dhcp\n\n' "$n" "$n" >> "$out"
    echo "install: DHCP on the wired card $n as well" >&2
done
exit 0
