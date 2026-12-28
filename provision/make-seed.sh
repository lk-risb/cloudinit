#!/usr/bin/env bash
# Build the first-boot seed for a new machine: an ISO labelled CIDATA that cloud-init reads (NoCloud) on the first boot of a Debian cloud/generic image.
#   provision/make-seed.sh --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub [--netbird-key-file FILE] [--console-password-hash-file FILE] [--netbird-url URL] [--timezone Area/City (default UTC)] [--label TEXT] [--suffix -host]
#                          [--ip 192.0.2.50/24 --gateway 192.0.2.1 [--dns 192.0.2.1] --interface enp1s0] [--out seed.iso]
# Without --ip the machine asks DHCP. With --ip, --interface names the one card that gets the address.
# --label and --suffix: as for make-installer.sh (EFDI_LABEL, EFDI_HOST_SUFFIX).
# --generic (instead of --hostname): ONE seed for many machines. The first boot names the machine <last 6 hex digits of its first network card's MAC><suffix>. Use a reusable
# NetBird setup key with an expiry and a use count; the key is baked in when the seed is written, so a new key means a new seed.
# The NetBird setup key is read from a file (never an argument), is written into the seed only so that the first boot can use it, and is removed by the first boot.
# Use a ONE-TIME (or short-lived) NetBird setup key per machine. Treat seed.iso with a key in it as a secret: delete it after use.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
host=""; pub=""; nbkey=""; nburl="${EFDI_NETBIRD_URL:-}"; tz="${EFDI_TIMEZONE:-UTC}"; out="seed.iso"; generic=0; ip=""; gw=""; dns=""; pwhash=""; iface=""; label="${EFDI_LABEL:-Debian}"; suffix="${EFDI_HOST_SUFFIX:--host}"
# shellcheck source=provision/_checks.sh
. "$here/_checks.sh"
while [ $# -gt 0 ]; do
    case "$1" in
        --hostname) host="${2:?"$1 needs a value"}"; shift 2 ;;
        --ssh-key) pub="${2:?"$1 needs a value"}"; shift 2 ;;
        --netbird-key-file) nbkey="${2:?"$1 needs a value"}"; shift 2 ;;
        --netbird-url) nburl="${2:?"$1 needs a value"}"; shift 2 ;;
        --timezone) tz="${2:?"$1 needs a value"}"; shift 2 ;;
        --ip) ip="${2:?"$1 needs a value"}"; shift 2 ;;
        --gateway) gw="${2:?"$1 needs a value"}"; shift 2 ;;
        --dns) dns="${2:?"$1 needs a value"}"; shift 2 ;;
        --console-password-hash-file) pwhash="${2:?"$1 needs a value"}"; shift 2 ;;
        --out) out="${2:?"$1 needs a value"}"; shift 2 ;;
        --generic) generic=1; shift ;;
        --interface) iface="${2:?"$1 needs a value"}"; shift 2 ;;
        --label) label="${2:?"$1 needs a value"}"; shift 2 ;;
        --suffix) suffix="${2:?"$1 needs a value"}"; shift 2 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done
# No site defaults: the NetBird server and the time zone come from the operator.
check_inputs
[ -z "$ip" ] || [ -n "$iface" ] || die "--ip needs --interface: the one card that gets the address (name from \`ip link\`)"
[ -z "$nbkey" ] || "$(dirname "$0")/check-netbird-url.sh" "$nburl" >&2
command -v xorriso >/dev/null 2>&1 || command -v genisoimage >/dev/null 2>&1 || { echo "xorriso or genisoimage is required" >&2; exit 2; }
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
python3 - "$here/user-data.tmpl" "$tmp/user-data" "$host" "$key" "$tz" "$nburl" "$nbkey" "$here/join-mesh.sh" "$pwhash" "$generic" "$here/generic-hostname.sh" "$label" "$suffix" "$here/efdi-join-mesh.service" <<'PY'
import pathlib, re, sys
tmpl, dest, host, key, tz, url, nbkey, join, pwhash, generic, gen_script, label, suffix, unit = sys.argv[1:15]
sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(tmpl).parent))
from _inputs import password_hash, setup_key
s = pathlib.Path(tmpl).read_text()
login = "    lock_passwd: true\n"
if pwhash:
    crypted = password_hash(pwhash)
    login = "    lock_passwd: false\n    passwd: " + crypted + "\n"
extra = ""
if nbkey:
    secret = setup_key(nbkey)
    extra = "  - path: /root/.netbird-setup-key\n    permissions: \"0600\"\n    content: \"" + secret + "\"\n"
indent = lambda text: "".join("      " + line if line.strip() else line for line in text.splitlines(True))
join_text = pathlib.Path(join).read_text()
if generic == "1":
    # the machine is named after its network card at first boot, before the NetBird join; cloud-init must leave the name and /etc/hosts alone
    join_text = join_text.replace("@HOSTNAME@", "$(hostname)")
    s = s.replace("hostname: @HOSTNAME@\nmanage_etc_hosts: true\n", "preserve_hostname: true\nmanage_etc_hosts: false\n")
    s = s.replace("runcmd:\n", "runcmd:\n  - [sh, /usr/local/sbin/efdi-generic-hostname.sh, \"%s\", \"\"]\n" % suffix)
    extra += "  - path: /usr/local/sbin/efdi-generic-hostname.sh\n    permissions: \"0755\"\n    content: |\n" + indent(pathlib.Path(gen_script).read_text())
script = indent(join_text)
for a, b in (("    lock_passwd: true\n", login), ("@JOIN_SCRIPT@\n", script), ("@NETBIRD_KEY_FILE@\n", extra), ("@UNIT@\n", indent(pathlib.Path(unit).read_text())), ("@LABEL@", label), ("@HOSTNAME@", host), ("@SSH_PUBKEY@", key), ("@TIMEZONE@", tz), ("@NETBIRD_URL@", url)):
    s = s.replace(a, b)
pathlib.Path(dest).write_text(s)
PY
chmod 600 "$tmp/user-data"
printf 'instance-id: efdi-%s\nlocal-hostname: %s\n' "$host" "$host" > "$tmp/meta-data"
files=("$tmp/user-data" "$tmp/meta-data")
if [ -n "$ip" ]; then
    printf 'version: 2\nethernets:\n  %s:\n    addresses: [%s]\n    routes: [{to: default, via: %s}]\n    nameservers: {addresses: [%s]}\n' "$iface" "$ip" "$gw" "$dns" > "$tmp/network-config"
    files+=("$tmp/network-config")
fi
rm -f "$out"
if command -v xorriso >/dev/null 2>&1; then
    xorriso -as mkisofs -quiet -output "$out" -volid CIDATA -joliet -rock "${files[@]}"
else
    genisoimage -quiet -output "$out" -volid CIDATA -joliet -rock "${files[@]}"
fi
chmod 600 "$out"
if [ "$generic" = 1 ]; then what="generic: named after its MAC"; else what="hostname $host"; fi
echo "seed written: $out ($what${nbkey:+, with a NetBird setup key: treat as a secret})"
