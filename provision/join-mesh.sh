#!/bin/sh
# Join NetBird with the setup key written beside this script, and do not finish until it has joined: a failed try (no network yet, the NetBird management
# server or the swarm down) is repeated every 30 seconds. The unit runs before multi-user.target, so the machine does not count as booted until it is on
# the mesh; SSH and the console stay usable meanwhile, and the console login screen says what is being waited for. The key is removed only after the join.
# Does nothing without a key or when already joined. Use a ONE-TIME key with a short expiry (the key stays on the disk, mode 600, until the join works).
set -eu
KEY=/root/.netbird-setup-key
ISSUE=/etc/issue.d/efdi-mesh.issue
[ -s "$KEY" ] || exit 0
# cloud-init keeps its own copy of the whole seed, and the Debian installer keeps every preseed answer in its debconf log (the key is in both):
# remove those copies too, whatever happens below; the key itself only after a join.
scrub() { rm -f /var/lib/cloud/instances/*/user-data.txt* /var/lib/cloud/instances/*/cloud-config.txt /var/lib/cloud/instances/*/vendor-cloud-config.txt /var/lib/cloud/instances/*/scripts/* /var/lib/cloud/instances/*/obj.pkl /var/lib/cloud/instance/obj.pkl /run/cloud-init/combined-cloud-config.json /run/cloud-init/instance-data*.json /var/log/installer/cdebconf/questions.dat /var/log/installer/cdebconf/templates.dat 2>/dev/null || true; }
trap scrub EXIT
joined() { ip -4 -o addr show wt0 >/dev/null 2>&1; }
if joined; then rm -f "$KEY" "$ISSUE"; exit 0; fi
install -d -m 0755 /usr/share/keyrings /etc/issue.d
printf 'Setup: waiting to join NetBird (%s). SSH works; the join is retried every 30 s.\n' "@NETBIRD_URL@" > "$ISSUE"
# Each step names itself in the banner when it fails, so the console says whether the network, the package source or NetBird itself is the problem.
fail() { printf 'Setup: waiting to join NetBird (%s). SSH works; retried every 30 s. Last failure: %s. IP: %s\n' "@NETBIRD_URL@" "$1" "$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | tr '\n' ' ')" > "$ISSUE"; return 1; }
# What the machine sees when the package source cannot be reached: curl's own error (DNS, refused, timeout or a TLS error such as a certificate
# "not yet valid" from a clock that was never set), whether the name resolves, the DNS servers DHCP gave it, the clock and the default gateway.
# "No internet or DNS" alone could not tell these apart on the first DHCP test (2026-11-17).
netfacts() {
    if getent hosts pkgs.netbird.io >/dev/null 2>&1; then res="resolves"; else res="does NOT resolve"; fi
    printf 'name %s; DNS: %s; gateway: %s; clock: %s UTC' "$res" "$(sed -n 's/^nameserver //p' /etc/resolv.conf 2>/dev/null | tr '\n' ' ' | sed 's/ $//')" \
        "$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')" "$(date -u '+%Y-%m-%d %H:%M')"
    [ -n "$(ip -4 -o addr show scope global 2>/dev/null)" ] || printf '; NO ADDRESS: %s' "$(linkfacts)"
    [ -s /var/log/efdi-install-net.log ] && printf '; at install: %s' "$(head -n 1 /var/log/efdi-install-net.log)"
}
# No address at all (seen 2026-11-17: DNS, gateway and IP all empty): each physical card, its link state, whether a cable is in (carrier),
# whether /etc/network/interfaces(.d) configures it, and which DHCP client exists. Tells "cable in another port" from "card not configured".
linkfacts() {
    for d in /sys/class/net/*; do
        n="${d##*/}"; [ -e "$d/device" ] || continue
        if grep -Eqs "^[[:space:]]*iface[[:space:]]+${n}[[:space:]]" /etc/network/interfaces /etc/network/interfaces.d/*; then c=configured; else c=NOT-configured; fi
        printf '%s %s cable=%s %s, ' "$n" "$(cat "$d/operstate" 2>/dev/null)" "$(cat "$d/carrier" 2>/dev/null || echo ?)" "$c"
    done
    printf 'dhcp client: %s; networking: %s' "$(for c in dhcpcd dhclient; do command -v "$c" >/dev/null 2>&1 && printf '%s ' "$c"; done | sed 's/ $//')" \
        "$(systemctl is-active networking 2>/dev/null)"
}
# Fallback DNS (make-installer.sh --resolvers, written to /etc/efdi/fallback-resolvers): some networks hand out a DNS server that resolves
# nothing or block public resolvers. When the management server's name does not resolve, try these; keep them only if the name then resolves,
# and make them stick for dhcpcd and dhclient (a DHCP renewal rewrites resolv.conf). Needed for --offline installs, which have no install-time
# network check that would have found this (2026-11-19); harmless when the DHCP DNS works (nothing changes).
RESOLV="${EFDI_RESOLV:-/etc/resolv.conf}"; FALLBACK="${EFDI_FALLBACK_RESOLVERS:-/etc/efdi/fallback-resolvers}"
DHCPCD_CONF="${EFDI_DHCPCD_CONF:-/etc/dhcpcd.conf}"; DHCLIENT_CONF="${EFDI_DHCLIENT_CONF:-/etc/dhcp/dhclient.conf}"
dns_fallback() {
    h="$(printf '%s' "@NETBIRD_URL@" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')"
    getent hosts "$h" >/dev/null 2>&1 && return 0
    via="$(tr ',\n' '  ' < "$FALLBACK" 2>/dev/null | tr -s ' ' | sed 's/^ //; s/ $//')"
    [ -n "$via" ] || return 0
    cp "$RESOLV" "$RESOLV.efdi-dhcp" 2>/dev/null || : > "$RESOLV.efdi-dhcp"
    # shellcheck disable=SC2086  # split on purpose: addresses checked at build time, one line each
    printf 'nameserver %s\n' $via > "$RESOLV"   # one write, never empty-then-append (a reader saw a half file)
    if ! getent hosts "$h" >/dev/null 2>&1; then cat "$RESOLV.efdi-dhcp" > "$RESOLV"; return 0; fi
    if [ -f "$DHCPCD_CONF" ] && ! grep -q '^static domain_name_servers=' "$DHCPCD_CONF"; then
        printf '\n# first boot: the DHCP DNS could not resolve %s, these did (join-mesh.sh)\nstatic domain_name_servers=%s\n' "$h" "$via" >> "$DHCPCD_CONF"
    fi
    if [ -f "$DHCLIENT_CONF" ] && ! grep -q '^supersede domain-name-servers' "$DHCLIENT_CONF"; then
        printf '\n# first boot: the DHCP DNS could not resolve %s, these did (join-mesh.sh)\nsupersede domain-name-servers %s;\n' "$h" "$(echo "$via" | sed 's/ /, /g')" >> "$DHCLIENT_CONF"
    fi
    echo "Setup: the DHCP DNS could not resolve $h; using $via" > /dev/console 2>/dev/null || true
}
attempt() {
    dns_fallback
    # Installed from the stick by the installer (make-installer.sh): no download, only the join. dpkg's own record, not `command -v`
    # (a netbird binary elsewhere in PATH is not the package).
    if dpkg-query -W -f='${Status}' netbird 2>/dev/null | grep -q 'install ok installed'; then
        timeout 120 netbird up --hostname "@HOSTNAME@" --management-url "@NETBIRD_URL@" --setup-key-file "$KEY" >/dev/null || fail "netbird up failed (key refused or management server unreachable): journalctl -u netbird" || return 1
        return 0
    fi
    if ! err="$(curl -fsSL -m 30 https://pkgs.netbird.io/debian/public.key -o /usr/share/keyrings/netbird-archive-keyring.asc 2>&1)"; then
        fail "cannot reach pkgs.netbird.io: $(printf '%s' "${err:-no error text}" | head -n 1) ($(netfacts))"; return 1
    fi
    # Only the key we know (the same one fetch-netbird-deb.sh pins): another one is removed, so apt cannot use it either.
    if ! echo "6bd434c07e7c3a71211de79ca287e93b45deadedc4b74f1a2e83e11abe6e0bf5  /usr/share/keyrings/netbird-archive-keyring.asc" | sha256sum -c --status; then
        rm -f /usr/share/keyrings/netbird-archive-keyring.asc
        fail "the NetBird package key is not the known one: nothing installed"; return 1
    fi
    echo "deb [signed-by=/usr/share/keyrings/netbird-archive-keyring.asc] https://pkgs.netbird.io/debian stable main" > /etc/apt/sources.list.d/netbird.list
    timeout 300 sh -c "apt-get update -qq && apt-get install -y -qq netbird" || fail "apt could not install netbird" || return 1
    timeout 120 netbird up --hostname "@HOSTNAME@" --management-url "@NETBIRD_URL@" --setup-key-file "$KEY" >/dev/null || fail "netbird up failed (key refused or management server unreachable): journalctl -u netbird" || return 1
}
# Bounded: after EFDI_JOIN_TRIES tries (default 20, about 10 minutes) the machine says plainly on its screen what failed and POWERS OFF, so a device that
# could not join never sits there looking fine. The key stays on the disk (mode 600) for the next boot's try; remove the machine's disk or the key if it is lost.
tries=0; max="${EFDI_JOIN_TRIES:-20}"
until attempt; do
    tries=$((tries + 1))
    if [ "$tries" -ge "$max" ]; then
        last="$(sed -n 's/.*Last failure: \(.*\)\. IP:.*/\1/p' "$ISSUE" 2>/dev/null)"
        msg="$(printf '\n=====================================================\n  NETBIRD JOIN FAILED after %s tries: %s\n  This machine is NOT on the mesh. Powering off in 2 minutes.\n  Fix the network or the setup key, then power it on again.\n=====================================================\n' "$tries" "${last:-unknown}")"
        printf '%s\n' "$msg" > "$ISSUE"
        for t in /dev/console /dev/tty1; do printf '%s\n' "$msg" > "$t" 2>/dev/null || true; done
        sleep 120
        systemctl poweroff || poweroff || true
        exit 1
    fi
    sleep 30
done
rm -f "$KEY" "$ISSUE"
