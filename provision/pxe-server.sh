#!/usr/bin/env bash
# Serve network boot for a batch of new machines on this wired network (Debian 13). make-pxe.sh --batch puts this script into the folder it serves.
#   sudo pxe/pxe-server.sh start [CARD]     CARD: the wired card, by default the one with the default route
#   sudo pxe/pxe-server.sh stop
#   sudo pxe/pxe-server.sh status           on or off, and the machines: name, started, finished
# WHILE IT RUNS, EVERY COMPUTER THAT BOOTS FROM THE NETWORK ON THAT CARD IS ERASED AND INSTALLED, without a question. Only a machine that is
# finished starts its own disk (machines/ in this folder keeps that; "touch machines/aa-bb-cc-dd-ee-ff.finished" protects any other machine).
# Needs dnsmasq-base (the package dnsmasq would also start a DNS server at every boot), python3 and curl.
# The network's own DHCP server keeps giving out the addresses. This one is a proxy: it only adds "boot from here" for a machine that asks for it.
# Two units run until "stop", a restart of this machine or 12 hours, whichever comes first; nothing is installed and nothing starts at boot:
#   efdi-pxe-dhcp   dnsmasq: proxy-DHCP (UDP 67, 4011) and TFTP (UDP 69)
#   efdi-pxe-http   pxe-http.py: the preseed, and the report of a finished machine (TCP 8069). ANYBODY ON THIS NETWORK CAN READ THE PRESEED while it
#                   runs, with the join code, the SSH public key and the password hash that are in it. The rest is public Debian software.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
RUN="${EFDI_PXE_RUN:-/run/efdi-pxe}"; NET="${EFDI_SYSNET:-/sys/class/net}"; PORT=8069; HOURS=12
units=(efdi-pxe-dhcp.service efdi-pxe-http.service)
die() { echo "$*" >&2; exit 2; }

# An EFDI edge drops what comes in (EFDI-Edge scripts/firewall.py, this table). The rules are not in its file: a restart removes them too.
fw=(inet efdi_fw input)
close_firewall() {
    local h
    for h in $(nft -a list chain "${fw[@]}" 2>/dev/null | sed -n 's/.*comment "efdi-pxe" # handle \([0-9]*\)$/\1/p'); do nft delete rule "${fw[@]}" handle "$h"; done
}
stop() {
    systemctl stop "${units[@]}" efdi-pxe-end.timer 2>/dev/null || true
    systemctl reset-failed "${units[@]}" 2>/dev/null || true
    close_firewall
    rm -rf "$RUN"
}

cmd="${1:-}"
case "$cmd" in start|stop|status) ;; *) die "usage: sudo $0 start [CARD] | stop | status" ;; esac
[ "$(id -u)" = 0 ] || die "run it with sudo"
if [ "$cmd" = stop ]; then stop; echo "network boot is off"; exit 0; fi
if [ "$cmd" = status ]; then
    state="ON"; for u in "${units[@]}"; do systemctl is-active --quiet "$u" || state="off ($u does not run)"; done
    echo "network boot is $state"
    suffix="$(sed -n 's/.*sh \/tmp\/efdi-hostname.sh \([^ ;]*\).*/\1/p' "$here/preseed.cfg" 2>/dev/null || true)"
    printf '%-24s %-18s %s\n' NAME STARTED FINISHED
    for mac in $(find "$here/machines" -name '*-*.*ed' -printf '%f\n' | cut -d. -f1 | sort -u); do
        s="$here/machines/$mac.started"; f="$here/machines/$mac.finished"; started="-"; finished="no"
        [ ! -e "$s" ] || started="$(date -r "$s" '+%F %R')"
        if [ -e "$f" ] && [ ! "$f" -ot "$s" ]; then finished="$(date -r "$f" '+%F %R')"; fi      # older = installed again by hand, not finished
        name="${mac//-/}"; printf '%-24s %-18s %s\n' "${name:6}$suffix" "$started" "$finished"
    done
    [ "$state" = ON ]; exit
fi

{ [ -f "$here/preseed.cfg" ] && [ -d "$here/tftp" ] && [ -d "$here/machines" ]; } || die "$here is not a folder of make-pxe.sh --batch"
bad="$(find "$here/machines" -mindepth 1 ! -name '.*' -printf '%f\n' | grep -vxE '([0-9a-f]{2}-){5}[0-9a-f]{2}\.(started|finished)' || true)"
[ -z "$bad" ] || die "machines/: $bad protects no machine. Write it like aa-bb-cc-dd-ee-ff.finished"
for c in dnsmasq python3 curl; do command -v "$c" >/dev/null || die "$c is missing: sudo apt-get install dnsmasq-base python3 curl"; done
card="${2:-$(ip -4 route show default | sed -n '1s/.* dev \([^ ]*\).*/\1/p')}"
{ [ -n "$card" ] && [ -e "$NET/$card/device" ] && [ ! -e "$NET/$card/wireless" ]; } || die "'$card' is not a wired card. Give the wired card: sudo $0 start CARD"
addr="$(ip -4 -o addr show dev "$card" scope global | sed -n '1s/.* inet \([0-9.]*\)\/.*/\1/p')"
[ -n "$addr" ] || die "$card has no address"

stop
trap 'stop; echo "network boot did NOT start (journalctl -u efdi-pxe-dhcp -u efdi-pxe-http)" >&2' EXIT
# A copy for the TFTP user, who cannot read a private folder. The preseed is not in it.
mkdir -p "$RUN"; cp -a "$here/tftp" "$RUN/"; chmod -R a+rX "$RUN"
# pxe-http.py runs as a user of its own: it writes the menus of the finished machines and the memory.
mkdir "$RUN/machines"; chmod 1777 "$RUN/tftp/debian-installer/amd64/grub/finished" "$RUN/tftp/pxelinux.cfg"
chmod 777 "$here/machines"      # nobody else gets into the folder around it
install -m 644 "$here/pxe-server.sh" "$here/pxe-http.py" "$RUN"
grep -rlZ '@SERVER@' "$RUN/tftp" | xargs -0 sed -i "s/@SERVER@/$addr:$PORT/"
if nft list chain "${fw[@]}" >/dev/null 2>&1; then
    nft add rule "${fw[@]}" iifname "$card" udp dport '{ 67, 69, 4011 }' accept comment '"efdi-pxe"'
    nft add rule "${fw[@]}" iifname "$card" tcp dport "$PORT" accept comment '"efdi-pxe"'
fi
only=(-p "RestrictNetworkInterfaces=lo $card")      # a request that comes over NetBird or Wi-Fi gets no answer
# First the memory, then the menus. The preseed comes as a systemd credential and only machines/ is open: it sees no other file of the folder.
systemd-run --quiet --collect --unit=efdi-pxe-http --service-type=exec "${only[@]}" -p DynamicUser=yes -p "LoadCredential=preseed.cfg:$here/preseed.cfg" \
    -p "BindPaths=$here/machines:$RUN/machines" -p "ReadWritePaths=$RUN/tftp" --expand-environment=no \
    python3 "$RUN/pxe-http.py" "$addr" "$PORT" /run/credentials/efdi-pxe-http.service/preseed.cfg "$RUN/machines" "$RUN/tftp"
curl -fsI --noproxy '*' --retry 10 --retry-connrefused --retry-delay 1 -o /dev/null "http://$addr:$PORT/preseed.cfg"
systemd-run --quiet --collect --unit=efdi-pxe-dhcp --service-type=forking "${only[@]}" \
    "$(command -v dnsmasq)" --conf-file=/dev/null --pid-file="$RUN/dnsmasq.pid" --port=0 --interface="$card" --except-interface=lo --bind-interfaces --leasefile-ro --log-dhcp \
    --dhcp-range="$addr,proxy" --enable-tftp --tftp-root="$RUN/tftp" --pxe-service=x86PC,Debian,pxelinux.0 \
    --pxe-service=x86-64_EFI,Debian,debian-installer/amd64/bootnetx64.efi --pxe-service=BC_EFI,Debian,debian-installer/amd64/bootnetx64.efi
systemd-run --quiet --collect --unit=efdi-pxe-end --on-active="${HOURS}h" bash "$RUN/pxe-server.sh" stop
trap - EXIT
cat <<E
network boot is ON on $card ($addr)
WARNING: every computer that boots from the network there is now ERASED and installed after 10 seconds, without a question.
Only the finished machines start their own disk (sudo $0 status). Until it ends, anybody on this network can read the join code.
It ends by itself after $HOURS hours. End it after the last machine: sudo $0 stop
E
