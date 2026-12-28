#!/bin/sh
# Wait for a WORKING network before the installer configures its own (runs in preseed/early_command, busybox sh, after pick-iface.sh).
# 2026-11-17 behind a Teltonika router: the installer's first try of the mirror failed ("Bad archive mirror", a question nobody answers in an
# unattended install) and the same mirror worked when the operator pressed Continue: the network came up later than the installer looked.
# This takes a DHCP lease on the wired card with busybox udhcpc, checks that the mirror answers (name, route and HTTP in one request), and
# repeats until it does or EFDI_NET_WAIT_S (120) seconds have passed. Then it removes its own address again, so the installer starts from a
# clean card on a network that is known to work. After a network boot (PXE) the installer has configured the card before it reads this: then the
# address stays as it is, only the mirror is checked (seen in QEMU 2026-12-28: without its address the installer stopped on "Bad archive mirror").
# It never stops the install: on timeout the installer runs as before (and asks).
# The result goes to /tmp/efdi-net-wait (late_command copies it to /var/log/efdi-install-net.log on the installed system).
# EFDI_RESOLVERS (make-installer.sh --resolvers): DNS servers to use when the ones DHCP hands out do not answer. Some networks block public
# resolvers (1.1.1.1, 8.8.8.8) and allow only their ISP's; a router that hands out a blocked one made the mirror check fail. When the mirror
# answers only through these, they are written to /tmp/efdi-dns-fallback (late_command puts them in the installed system's dhcpcd.conf) and a
# background job keeps them in the installer's resolv.conf (netcfg rewrites it from DHCP) until the install ends.
GET="${EFDI_DEBCONF_GET:-debconf-get}"; WAIT="${EFDI_NET_WAIT_S:-120}"; OUT="${EFDI_NET_WAIT_LOG:-/tmp/efdi-net-wait}"
RESOLVERS="${EFDI_RESOLVERS:-}"; RESOLV="${EFDI_RESOLV:-/etc/resolv.conf}"; FALLBACK="${EFDI_DNS_FALLBACK_FILE:-/tmp/efdi-dns-fallback}"
TRESOLV="${EFDI_TARGET_RESOLV:-/target/etc/resolv.conf}"; DONE="${EFDI_DONE_FILE:-/tmp/efdi-done}"
# One printf per file, never "empty it, then append line by line": a reader in between (the installer, or the keeper below) saw an empty or
# half-written resolv.conf (a test caught it, 2026-11-19).
# shellcheck disable=SC2086  # split on purpose: addresses checked at build time, one line each
use_fallback() { printf 'nameserver %s\n' $RESOLVERS > "$RESOLV"; }
say() { echo "install: $*" >&2; echo "$*" > "$OUT"; }
[ "$($GET netcfg/disable_autoconfig 2>/dev/null)" = true ] && { say "static address: no network wait"; exit 0; }
iface="$(cat /tmp/efdi-iface 2>/dev/null)"
[ -n "$iface" ] || iface="$($GET netcfg/choose_interface 2>/dev/null)"
case "$iface" in ""|auto) say "no wired card with a cable found: no network wait"; exit 0 ;; esac
command -v udhcpc >/dev/null 2>&1 || { say "udhcpc missing: no network wait"; exit 0; }
host="$($GET mirror/http/hostname 2>/dev/null)"; dir="$($GET mirror/http/directory 2>/dev/null)"
proxy="$($GET mirror/http/proxy 2>/dev/null)"
url="http://${host:-deb.debian.org}${dir:-/debian}/dists/trixie/Release"
[ -n "$proxy" ] && export http_proxy="$proxy"
# udhcpc calls this with the lease in the environment: put the address, route and DNS server in place for the check.
cat > /tmp/efdi-udhcpc.sh <<'EOF'
#!/bin/sh
[ "$1" = bound ] || [ "$1" = renew ] || exit 0
ip addr flush dev "$interface"; ip addr add "$ip/${mask:-24}" dev "$interface"
for r in $router; do ip route add default via "$r" dev "$interface"; break; done
{ [ -z "$dns" ] || printf 'nameserver %s\n' $dns; } > /etc/resolv.conf
EOF
chmod 755 /tmp/efdi-udhcpc.sh
start=$(date +%s); last=""; via=""; have=""; lease_dns=""
if ip -4 addr show dev "$iface" 2>/dev/null | grep -q 'inet '; then have=1; lease_dns="$(cat "$RESOLV" 2>/dev/null)"; fi
# After a network boot no new lease writes resolv.conf again: put its DNS back after a fallback that did not help.
lease_dns_back() { [ -z "$lease_dns" ] || printf '%s\n' "$lease_dns" > "$RESOLV"; }
while :; do
    if [ -n "$have" ] || udhcpc -i "$iface" -n -q -t 3 -T 3 -s /tmp/efdi-udhcpc.sh >/dev/null 2>&1; then
        dhcpdns="$(sed -n 's/^nameserver //p' "$RESOLV" 2>/dev/null | tr '\n' ' ' | sed 's/ $//')"
        if wget -q -T 10 -O /dev/null "$url" 2>/dev/null; then
            say "network ready on $iface after $(( $(date +%s) - start )) s ($url)"; break
        fi
        if [ -n "$RESOLVERS" ]; then
            use_fallback
            if wget -q -T 10 -O /dev/null "$url" 2>/dev/null; then via="$RESOLVERS"
                say "network ready on $iface after $(( $(date +%s) - start )) s ($url) through the fallback DNS $RESOLVERS: the DHCP DNS (${dhcpdns:-none}) did not work"; break
            fi
        fi
        lease_dns_back
        last="lease on $iface but $url does not answer (DHCP DNS: ${dhcpdns:-none}${RESOLVERS:+; fallback DNS $RESOLVERS did not help either})"
    else
        last="no DHCP lease on $iface"
    fi
    if [ $(( $(date +%s) - start )) -ge "$WAIT" ]; then say "network NOT ready after ${WAIT} s: $last; the installer tries anyway"; break; fi
    sleep 3
done
[ -n "$have" ] || { ip addr flush dev "$iface" 2>/dev/null; ip route flush dev "$iface" 2>/dev/null; }
if [ -n "$via" ]; then
    echo "$via" > "$FALLBACK"
    # netcfg writes the DHCP DNS into resolv.conf again (and debootstrap copies it into /target): put the fallback back until the install ends
    # (late_command creates $DONE) or 90 minutes have passed.
    first="${via%% *}"
    ( end=$(( $(date +%s) + 5400 ))
      while [ ! -e "$DONE" ] && [ "$(date +%s)" -lt "$end" ]; do
          for f in "$RESOLV" "$TRESOLV"; do
              [ -e "$f" ] || continue
              # shellcheck disable=SC2086  # split on purpose: addresses checked at build time, one line each
              grep -q "^nameserver $first\$" "$f" 2>/dev/null || printf 'nameserver %s\n' $via > "$f"
          done
          sleep 2
      done ) >/dev/null 2>&1 &
fi
exit 0
