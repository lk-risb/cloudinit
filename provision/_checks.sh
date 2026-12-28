# shellcheck shell=bash
# shellcheck disable=SC2154  # the variables are assigned by the sourcing builder
# Input checks shared by make-installer.sh and make-seed.sh (sourced, so both refuse the same things). check_inputs reads the builder's
# variables and sets: key (the public key line), dns (default: the gateway) and host ("generic" with --generic).
die() { echo "$*" >&2; exit 2; }

check_inputs() {
    local ipv4='^[0-9]{1,3}(\.[0-9]{1,3}){3}$'
    if [ "$generic" = 1 ]; then
        [ -z "$host" ] || die "--generic names the machine itself: do not give --hostname"
        host="generic"
    else
        [[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,62}$ ]] || die "--hostname (or --generic) is required: letters, digits and hyphens only"
    fi
    [[ "$suffix" =~ ^-[A-Za-z0-9]([A-Za-z0-9-]{0,30}[A-Za-z0-9])?$ ]] || die "--suffix: a hyphen, then letters, digits and hyphens (for example -host)"
    # The label goes into boot menus, quoted shell lines and YAML: no quotes, backslashes or other punctuation.
    [[ "$label" =~ ^[A-Za-z0-9]([A-Za-z0-9\ ._-]{0,30}[A-Za-z0-9])?$ ]] || die "--label: up to 32 letters, digits, spaces, dots, underscores and hyphens"
    [ -f "$pub" ] || die "--ssh-key: public key file not found"
    key="$(head -n 1 "$pub")"
    [[ "$key" =~ ^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9]+)\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]] || die "--ssh-key: not a public key (give the .pub file; no quotes or odd characters in the comment)"
    [ -n "${nburl:-}" ] || [ -z "${nbkey:-}" ] || die "--netbird-key-file needs --netbird-url (or EFDI_NETBIRD_URL): the NetBird management server to join"
    [ -z "${nburl:-}" ] || [[ "$nburl" =~ ^https://[A-Za-z0-9.:/-]+$ ]] || die "--netbird-url must be https://..."
    [[ "$tz" =~ ^[A-Za-z0-9_/+-]+$ ]] || die "--timezone: invalid"
    if [ -n "$ip" ]; then
        [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ && "$gw" =~ $ipv4 ]] || die "--ip needs a.b.c.d/nn and --gateway a.b.c.d"
        dns="${dns:-$gw}"
        [[ "$dns" =~ $ipv4 ]] || die "--dns must be an address"
    fi
    [ -z "$iface" ] || [[ "$iface" =~ ^[A-Za-z0-9._-]{1,15}$ ]] || die "--interface: a network interface name such as eth0 or enp3s0"
}
