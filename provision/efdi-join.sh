#!/bin/sh
# First boot: join through the join service at @JOIN@. efdi-join.service runs this and starts it again until the join succeeds.
# /etc/efdi/join (root, 0600) holds NAME= and CODE=. Without a code nothing is tried and the console shows the line to type:
#   sudo efdi-join             asks for the code (not shown), stores it and starts the service. (efdi-join CODE also works.)
# The join script is downloaded completely first and only then run. Nothing here stops or powers off the machine.
set -eu
JOIN="@JOIN@"
FILE="${EFDI_JOIN_FILE:-/etc/efdi/join}"
ISSUE="${EFDI_ISSUE:-/etc/issue.d/efdi-join.issue}"
JOINED="${EFDI_JOINED:-/etc/efdi/joined}"
LOGS="${EFDI_DEBCONF_LOGS:-/var/log/installer/cdebconf}"      # the installer kept every answer, the code among them

# typed by a person: the code as a word, or asked for without showing it (the service has no terminal)
if [ $# -gt 0 ] || [ -t 0 ]; then
    if [ $# -eq 0 ]; then
        printf 'Batch code (not shown): ' >&2
        stty -echo; trap 'stty echo' EXIT
        read -r typed || typed=""
        stty echo; trap - EXIT; echo >&2
        set -- "$typed"
    fi
    case "$1" in *[!A-Za-z0-9_-]*|'') echo "efdi-join: a code has letters, digits, - and _ only" >&2; exit 2 ;; esac
    [ -f "$FILE" ] || (umask 077; printf 'NAME=%s\n' "$(hostname)" > "$FILE")
    sed -i '/^CODE=/d' "$FILE"
    printf 'CODE=%s\n' "$1" >> "$FILE"
    systemctl restart --no-block efdi-join.service
    echo "code stored; the machine now joins by itself. Watch: journalctl -fu efdi-join"
    exit 0
fi

rm -f "$LOGS/questions.dat" "$LOGS/templates.dat"
# join.sh deletes the file once the machine is in (it holds the code): from then on the host name is the name
entry() { sed -n "s/^$1=//p" "$FILE" 2>/dev/null || true; }
name="$(entry NAME)"; name="${name:-$(hostname)}"
banner() {      # \4 is agetty's "the machine's address"
    mkdir -p "${ISSUE%/*}"
    text="$(printf '\nThis machine: %s   address: %s\n%s\n\n' "$name" '\4' "$1")"
    [ "$text" != "$(cat "$ISSUE" 2>/dev/null)" ] || return 0      # a reload prints it again and scrolls the screen
    printf '%s\n\n' "$text" > "$ISSUE"
    agetty --reload 2>/dev/null || true
}
finish() {
    [ ! -f "$FILE" ] || sed -i '/^CODE=/d' "$FILE"
    rm -f "$ISSUE"
    : > "$JOINED"
    agetty --reload 2>/dev/null || true
    echo "joined: $name"
    exit 0
}
if netbird status 2>/dev/null | grep -q '^Management: Connected'; then finish; fi
if [ -z "$(entry CODE)" ]; then
    banner "NOT joined: no code. Log in as debian (your SSH key) and type:   sudo efdi-join"
    exit 0
fi

# Fallback DNS (make-installer.sh --resolvers): some networks hand out a DNS server that resolves nothing. When the join name does not
# resolve, try these; keep them only if it then resolves, and make them stick for dhcpcd and dhclient.
RESOLV="${EFDI_RESOLV:-/etc/resolv.conf}"; FALLBACK="${EFDI_FALLBACK_RESOLVERS:-/etc/efdi/fallback-resolvers}"
DHCPCD_CONF="${EFDI_DHCPCD_CONF:-/etc/dhcpcd.conf}"; DHCLIENT_CONF="${EFDI_DHCLIENT_CONF:-/etc/dhcp/dhclient.conf}"
dns_fallback() {
    h="${JOIN%%:*}"
    getent hosts "$h" >/dev/null 2>&1 && return 0
    via="$(tr ',\n' '  ' < "$FALLBACK" 2>/dev/null | tr -s ' ' | sed 's/^ //; s/ $//')"
    [ -n "$via" ] || return 0
    cp "$RESOLV" "$RESOLV.efdi-dhcp" 2>/dev/null || : > "$RESOLV.efdi-dhcp"
    # shellcheck disable=SC2086  # split on purpose: addresses checked at build time, one line each
    printf 'nameserver %s\n' $via > "$RESOLV"   # one write, never empty-then-append (a reader saw a half file)
    if ! getent hosts "$h" >/dev/null 2>&1; then cat "$RESOLV.efdi-dhcp" > "$RESOLV"; return 0; fi
    if [ -f "$DHCPCD_CONF" ] && ! grep -q '^static domain_name_servers=' "$DHCPCD_CONF"; then
        printf '\n# first boot: the DHCP DNS could not resolve %s, these did (efdi-join)\nstatic domain_name_servers=%s\n' "$h" "$via" >> "$DHCPCD_CONF"
    fi
    if [ -f "$DHCLIENT_CONF" ] && ! grep -q '^supersede domain-name-servers' "$DHCLIENT_CONF"; then
        printf '\n# first boot: the DHCP DNS could not resolve %s, these did (efdi-join)\nsupersede domain-name-servers %s;\n' "$h" "$(echo "$via" | sed 's/ /, /g')" >> "$DHCLIENT_CONF"
    fi
    echo "the DHCP DNS could not resolve $h; using $via"
}
# The network as the machine sees it: without this, "cannot join" does not tell a cable from a DNS server or a clock.
netfacts() {
    if getent hosts "${JOIN%%:*}" >/dev/null 2>&1; then res=resolves; else res="does NOT resolve"; fi
    printf 'name %s; DNS: %s; gateway: %s; date: %s' "$res" "$(sed -n 's/^nameserver //p' "$RESOLV" 2>/dev/null | tr '\n' ' ' | sed 's/ $//')" \
        "$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')" "$(date -u '+%Y-%m-%d')"
}

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
dns_fallback
every="30 s"; wait=0
if ! curl -fsS -m 60 -o "$tmp/join.sh" "https://$JOIN/join/linux" 2>"$tmp/out"; then
    why="cannot fetch the join script: $(tail -n 1 "$tmp/out")"
elif ! bash "$tmp/join.sh" </dev/null >"$tmp/out" 2>&1; then
    cat "$tmp/out"
    why="the join failed: $(tail -n 1 "$tmp/out")"
    # the server counts wrong codes per address: do not send one every 30 s. A newly typed code restarts the service at once.
    every="5 minutes"; wait=300
else
    cat "$tmp/out"
    finish
fi
echo "$why"
banner "NOT joined yet, tried again every $every (journalctl -u efdi-join). $why
$(netfacts)"
[ "$wait" = 0 ] || sleep "$wait"
exit 1
