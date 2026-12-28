#!/usr/bin/env bash
# Build an unattended Debian 13 installer ISO for bare-metal (or VM) machines from the official netinst ISO.
#   provision/make-installer.sh --iso debian-13.5.0-amd64-netinst.iso --disk /dev/sda --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub \
#       [--join NAME [--join-code-file FILE]] [--console-password-hash-file FILE] [--label TEXT] [--suffix -host] [--timezone Area/City (default UTC)] [--interface enp3s0] [--mirror mirror.example.org [--mirror-dir /debian]] [--proxy http://proxy.example.org:3128] [--ip 192.0.2.50/24 --gateway 192.0.2.1 [--dns IP]] [--resolvers IP[,IP]] [--out installer.iso]
# --resolvers: DNS servers used only when the DNS that DHCP hands out cannot resolve the mirror (networks that block public resolvers and allow
# only the ISP's). The install then uses them, and the installed machine keeps them in /etc/dhcpcd.conf. Give them here, never in this repository.
# --console-password-hash-file: a crypted hash (make one with `mkpasswd -m yescrypt`) that lets `debian` log in at the keyboard and screen only; SSH password
# login stays off. Without it no account has a password. Keep the plain password in your password manager (a break-glass per site), never in a file here.
# THE BOOTED INSTALLER ERASES --disk WITHOUT ASKING. The disk is a required argument on purpose: check it matches the machine.
# --label names the site in the boot menu, the login user's full name, the motd and the failure screen (default Debian; EFDI_LABEL).
# --suffix is the end of the host name with --generic (default -host; EFDI_HOST_SUFFIX).
# Boot it from USB/CD and leave. It POWERS OFF when done (so it cannot erase itself again): remove the stick, power on. (--reboot-when-done: reboot instead.) Verify the netinst ISO against Debian's SHA256SUMS first.
# --generic: ONE installer for many machines instead of --disk and --hostname. The machine is named <last 6 hex digits of its wired card's MAC><suffix>, and the disk
# is the one internal disk (not USB, not removable). With two internal disks it stops and erases nothing: make a per-device installer (--disk) for that one.
# --pick smallest|largest|first (with --generic): on a machine with several internal disks erase the smallest / largest / first-listed one instead of refusing. Zero internal disks still refuses.
# --join NAME (host[:port]): the installed machine joins by itself at its first boot: it fetches https://NAME/join/linux, runs it, and tries again
# until that succeeds (efdi-join.sh). --join-code-file FILE: the batch code for it. The code ends up in the ISO (treat the ISO as a secret).
# Without a code the machine installs completely and shows the line to type on its console. The ISO holds no NetBird setup key.
# NetBird package: by default the build machine downloads it (fetch-netbird-deb.sh: repository key pinned, signature and checksums verified)
# and puts it on the ISO; the installer installs it, so neither the install nor the first boot needs pkgs.netbird.io (only the join needs the
# management server). --netbird-version V pins a version, --netbird-package-dir DIR uses one already fetched, --no-netbird-package leaves
# the download to the join script.
# --offline: build from the DVD-1 ISO (debian-13.x-amd64-DVD-1.iso) instead of the netinst: everything comes from the stick, no mirror, no
# upgrade during the install, no wait for a network (the machine may have none). Afterwards apt points at deb.debian.org, so updates work once
# it is online; the join still needs a network. For networks whose DNS or internet is broken (2026-11-19).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
iso=""; disk=""; host=""; pub=""; join=""; codefile=""; tz="${EFDI_TIMEZONE:-UTC}"; out="installer.iso"; ip=""; gw=""; dns=""; pwhash=""; reboot_when_done=0; generic=0; preseed_only=""; pickmode=""; iface=""; mirror=""; mirror_dir="/debian"; proxy=""; resolvers=""; nbver=""; nbdir=""; nbpkg=1; offline=0; label="${EFDI_LABEL:-Debian}"; suffix="${EFDI_HOST_SUFFIX:--host}"
# shellcheck source=provision/_checks.sh
. "$here/_checks.sh"
while [ $# -gt 0 ]; do
    case "$1" in
        --iso) iso="${2:?"$1 needs a value"}"; shift 2 ;;
        --disk) disk="${2:?"$1 needs a value"}"; shift 2 ;;
        --hostname) host="${2:?"$1 needs a value"}"; shift 2 ;;
        --label) label="${2:?"$1 needs a value"}"; shift 2 ;;
        --suffix) suffix="${2:?"$1 needs a value"}"; shift 2 ;;
        --ssh-key) pub="${2:?"$1 needs a value"}"; shift 2 ;;
        --join) join="${2:?"$1 needs a value"}"; shift 2 ;;
        --join-code-file) codefile="${2:?"$1 needs a value"}"; shift 2 ;;
        --timezone) tz="${2:?"$1 needs a value"}"; shift 2 ;;
        --ip) ip="${2:?"$1 needs a value"}"; shift 2 ;;
        --gateway) gw="${2:?"$1 needs a value"}"; shift 2 ;;
        --dns) dns="${2:?"$1 needs a value"}"; shift 2 ;;
        --console-password-hash-file) pwhash="${2:?"$1 needs a value"}"; shift 2 ;;
        --interface) iface="${2:?"$1 needs a value"}"; shift 2 ;;
        --mirror) mirror="${2:?"$1 needs a value"}"; shift 2 ;;
        --mirror-dir) mirror_dir="${2:?"$1 needs a value"}"; shift 2 ;;
        --proxy) proxy="${2:?"$1 needs a value"}"; shift 2 ;;
        --resolvers) resolvers="${2:?"$1 needs a value"}"; shift 2 ;;
        --netbird-version) nbver="${2:?"$1 needs a value"}"; shift 2 ;;
        --netbird-package-dir) nbdir="${2:?"$1 needs a value"}"; shift 2 ;;
        --no-netbird-package) nbpkg=0; shift ;;
        --offline) offline=1; shift ;;
        --reboot-when-done) reboot_when_done=1; shift ;;
        --generic) generic=1; shift ;;
        --pick) pickmode="${2:?"$1 needs a value"}"; shift 2 ;;
        --preseed-only) preseed_only="${2:?"$1 needs a value"}"; shift 2 ;;
        --out) out="${2:?"$1 needs a value"}"; shift 2 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done
[ -n "$preseed_only" ] || [ -f "$iso" ] || { echo "--iso: netinst ISO not found" >&2; exit 2; }
if [ "$generic" = 1 ]; then
    [ -z "$disk$host" ] || die "--generic picks the disk and the host name itself: do not give --disk or --hostname"
else
    [[ "$disk" =~ ^/dev/[a-z0-9/_-]+$ ]] || die "--disk is required (for example /dev/sda or /dev/nvme0n1): it will be erased"
fi
# No site defaults: the join name and the time zone come from the operator.
check_inputs
[ -z "$join" ] || [[ "$join" =~ ^[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] || die "--join: a host name (and optional :port), no https:// and no path"
[ -z "$codefile" ] || [ -n "$join" ] || die "--join-code-file needs --join"
[ -z "$mirror" ] || [[ "$mirror" =~ ^[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] || { echo "--mirror: a host name (and optional :port), no scheme or path (the path is --mirror-dir)" >&2; exit 2; }
[[ "$mirror_dir" =~ ^/[A-Za-z0-9._/-]*$ ]] || { echo "--mirror-dir: a path starting with /, for example /debian" >&2; exit 2; }
[ -z "$resolvers" ] || [[ "$resolvers" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}(,[0-9]{1,3}(\.[0-9]{1,3}){3}){0,2}$ ]] || { echo "--resolvers: one to three IPv4 addresses separated by commas" >&2; exit 2; }
if [ "$offline" = 1 ]; then
    [ -z "$mirror$proxy" ] || { echo "--offline installs from the stick: no --mirror or --proxy" >&2; exit 2; }
    [ -n "$preseed_only" ] || [[ "$(basename "$iso")" =~ DVD-1\.iso$ ]] || { echo "--offline needs the DVD-1 ISO (debian-13.x-amd64-DVD-1.iso); the netinst has no packages" >&2; exit 2; }
fi
[ -z "$proxy" ] || [[ "$proxy" =~ ^http://[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$ ]] || { echo "--proxy: http://host[:port], without a user name or password (they would be stored on the stick and the machine)" >&2; exit 2; }
for c in $( [ -n "$preseed_only" ] && echo "python3 base64" || echo "xorriso cpio gzip python3 base64" ); do command -v "$c" >/dev/null 2>&1 || { echo "$c is required" >&2; exit 2; }; done
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
umask 077
python3 - "$here" "$tmp/preseed.cfg" "$disk" "$host" "$key" "$tz" "$join" "$codefile" "$ip" "$gw" "$dns" "$pwhash" "$proxy" "$generic" "$pickmode" "${resolvers//,/ }" "$offline" "$([ -n "$preseed_only" ] && echo 0 || echo 1)" "$label" "$suffix" <<'PY'
import base64, ipaddress, pathlib, re, sys
here, dest, disk, host, key, tz, join, codefile, ip, gw, dns, pwhash = sys.argv[1:13]
proxy = sys.argv[13] if len(sys.argv) > 13 else ""
generic = len(sys.argv) > 14 and sys.argv[14] == "1"
pickmode = sys.argv[15] if len(sys.argv) > 15 else ""
resolvers = sys.argv[16] if len(sys.argv) > 16 else ""
offline = len(sys.argv) > 17 and sys.argv[17] == "1"
media = len(sys.argv) > 18 and sys.argv[18] == "1"     # an ISO build (not --preseed-only for PXE): the installer looks for its stick
if pickmode and (not generic or pickmode not in ("smallest", "largest", "first")):
    sys.exit("--pick smallest|largest|first needs --generic")
label = sys.argv[19] if len(sys.argv) > 19 else "Debian"
suffix = sys.argv[20] if len(sys.argv) > 20 else "-host"
sys.dont_write_bytecode = True
sys.path.insert(0, here)
from _inputs import join_code, password_hash
here = pathlib.Path(here)
b64 = lambda s: base64.b64encode(s.encode()).decode()
if ip:
    net = ipaddress.ip_interface(ip)
    network = ("d-i netcfg/disable_autoconfig boolean true\nd-i netcfg/get_ipaddress string %s\nd-i netcfg/get_netmask string %s\n"
               "d-i netcfg/get_gateway string %s\nd-i netcfg/get_nameservers string %s\nd-i netcfg/confirm_static boolean true"
               % (net.ip, net.netmask, gw, dns))
else:
    network = "d-i netcfg/choose_interface select auto"
# --offline with DHCP: the install needs no network at all, so the installer does not configure one. Its network step took the Wi-Fi card of
# a real machine (no wired card with a cable at that moment) and stopped on "Invalid passphrase" (2026-11-19). The installed system still gets
# DHCP on every wired card (wired-dhcp.sh in late_command) for the first-boot join.
if offline and not ip:
    network = "d-i netcfg/enable boolean false"
# --proxy: the installer used it to download; the installed machine keeps it for apt (the Ansible run, later updates). apt reads these two lines.
proxy_step = ""
if proxy:
    if not re.fullmatch(r"http://[A-Za-z0-9.-]+(:[0-9]{1,5})?/?", proxy):
        sys.exit("--proxy: http://host[:port], no user name or password")
    proxy_step = ("printf 'Acquire::http::Proxy \"%s\";\\nAcquire::https::Proxy \"%s\";\\n' '" + proxy + "' '" + proxy
                  + "' > /target/etc/apt/apt.conf.d/80proxy; \\\n    ")
# --resolvers also go on the installed machine: the first boot (join-mesh.sh) uses them when the DHCP DNS cannot resolve the NetBird server.
# --offline skips the install-time network check (net-wait.sh), so without this file the join had no fallback at all (2026-11-19).
if resolvers:
    proxy_step = ("install -d -m 0755 /target/etc/efdi; echo '%s' > /target/etc/efdi/fallback-resolvers; \\\n    " % resolvers) + proxy_step
# --generic: the installed machine is named after its first network card (late_command), and partman/early_command picks the one internal disk.
generic_step = ""
if generic:
    generic_step = "echo '%s' | base64 -d > /tmp/efdi-hostname.sh; sh /tmp/efdi-hostname.sh %s; \\\n    " % (b64((here / "generic-hostname.sh").read_text()), suffix)
    proxy_step = generic_step + proxy_step
if offline:   # unattended-upgrades is not on the DVD-1 image: the machine installs it at its first boot with a mirror
    proxy_step = ("echo '%s' | base64 -d > /target/etc/systemd/system/efdi-security-updates.service; in-target systemctl enable efdi-security-updates.service; \\\n    "
                  % b64((here / "efdi-security-updates.service").read_text())) + proxy_step
# The first boot's join. NAME is the name the machine got (the generic step runs before this one).
join_step = ""
if join:
    code = "'CODE=%s' " % join_code(codefile) if codefile else ""
    fmt = "%s\\n%s\\n" if code else "%s\\n"
    join_step = ("install -d -m 0755 /target/etc/efdi; (umask 077; printf '" + fmt + "' \"NAME=$(cat /target/etc/hostname)\" " + code + "> /target/etc/efdi/join); \\\n    "
                 "echo '%s' | base64 -d > /target/usr/local/sbin/efdi-join; chmod 755 /target/usr/local/sbin/efdi-join; \\\n    "
                 "echo '%s' | base64 -d > /target/etc/systemd/system/efdi-join.service; in-target systemctl enable efdi-join.service; \\\n    "
                 % (b64((here / "efdi-join.sh").read_text().replace("@JOIN@", join)), b64((here / "efdi-join.service").read_text())))
crypted = "!"
if pwhash:
    crypted = password_hash(pwhash)
s = (here / "preseed.cfg.tmpl").read_text()
for a, b in (("@PROXY_STEP@", proxy_step), ("@JOIN_STEP@", join_step), ("@PASSWORD_CRYPTED@", crypted), ("@NETWORK@", network), ("@WIRED_B64@", b64((here / "wired-dhcp.sh").read_text())), ("@DISK@", disk),
             ("@HOSTNAME@", host), ("@LABEL@", label), ("@SSH_PUBKEY@", key), ("@TIMEZONE@", tz)):
    s = s.replace(a, b)
if generic:
    s = re.sub(r"^d-i (partman-auto/disk|grub-installer/bootdev) string .*\n", "", s, flags=re.M)
    s += "\nd-i partman/early_command string echo '%s' | base64 -d > /tmp/pick-disk.sh; EFDI_PICK=%s sh /tmp/pick-disk.sh || { echo '%s' | base64 -d > /tmp/disk-refused.sh; sh /tmp/disk-refused.sh; poweroff -f; }\n" % (b64((here / "pick-disk.sh").read_text()), pickmode, b64((here / "disk-refused.sh").read_text()))
# Wired first: pick the wired card that has a cable before the installer's own automatic choice (it can take the Wi-Fi card and stop on a passphrase question).
# Watchdog: an install that stalls (no DHCP on the wired LAN, a dead mirror, a dialog nobody sees) must not sit there for ever. Unless late_command reached its
# end (it creates /tmp/efdi-done) within EFDI_WATCHDOG_MIN minutes (default 40), the screen says so and the machine powers off.
watchdog = ("( sleep $((${EFDI_WATCHDOG_MIN:-40} * 60)); [ -e /tmp/efdi-done ] || { { echo; echo '=== %s INSTALL FAILED: not finished in time (no DHCP or internet on the wired LAN, or the mirror is down). "
            "The install did not finish. Powering off in 60 s. ==='; } > /dev/console; sleep 60; poweroff -f; } ) >/dev/null 2>&1 &") % label
pathlib.Path(dest + ".wd").write_text(watchdog)
# Network wait: the installer's first mirror check failed behind a slow router (2026-11-17) and stopped on a question; net-wait.sh holds the
# install until a DHCP lease works and the mirror answers (at most 2 minutes), so a slow network costs time instead of stopping the install.
# --resolvers go in as EFDI_RESOLVERS (addresses only, checked by the shell part).
netwait = "echo '%s' | base64 -d > /tmp/net-wait.sh; %ssh /tmp/net-wait.sh; " % (b64((here / "net-wait.sh").read_text()), "EFDI_RESOLVERS='%s' " % resolvers if resolvers else "")
if offline:   # no mirror to wait for; the marker tells late_command to point apt at deb.debian.org for later
    netwait = "touch /tmp/efdi-offline; "
# Media wait (ISO builds only; PXE has no installer media). From a stick or CD the installer runs early_command TWICE: at startup, before it
# looks for its media (initrd preseed), and again after it mounted /cdrom (file=/preseed.cfg on the boot line). The startup run only waits for
# the stick: the installer looks for it once, about 12 s after boot, and stops on "No device for installation media was detected" when a slow
# stick appears later (2026-11-19, a real HP laptop; see wait-media.sh). Everything else runs in the second run or later (below).
media_step = ("[ -e /cdrom/.disk/info ] || { echo '%s' | base64 -d > /tmp/wait-media.sh; sh /tmp/wait-media.sh; exit 0; }; "
              % b64((here / "wait-media.sh").read_text())) if media else ""
pick = "echo '%s' | base64 -d > /tmp/pick-iface.sh; sh /tmp/pick-iface.sh; " % b64((here / "pick-iface.sh").read_text())
marker = ""
if offline:
    netwait, marker = "", netwait
# Wired first, after the drivers: from a stick or CD most network drivers (virtio_net, e1000e, every Wi-Fi driver) are on the stick and are
# loaded only after early_command, so pick-iface.sh saw no wired card and, with no cable in, the installer took the Wi-Fi card (QEMU 2026-11-19).
# The choice and the network wait therefore run as an installer step of their own, after the drivers and before netcfg (net-step.sh). PXE
# needs none of this: it configures the network before it fetches the preseed, on the card it booted from (BOOTIF, make-pxe.sh).
def net(cmds):
    if not media or not cmds:
        return cmds
    return ("echo '%s' | base64 -d > /tmp/net-step.sh; echo '%s' | base64 -d > /tmp/efdi-net-steps; sh /tmp/net-step.sh /tmp/efdi-net-steps; "
            % (b64((here / "net-step.sh").read_text()), b64(cmds + "\n")))
pathlib.Path(dest + ".nw").write_text(media_step + net(netwait) + marker)
s += "d-i preseed/early_command string " + media_step + net(pick + netwait) + marker + watchdog + "\nd-i netcfg/link_wait_timeout string 15\nd-i netcfg/dhcp_timeout string 60\n"
if offline:
    s = s.replace("d-i pkgsel/update-policy select unattended-upgrades", "d-i pkgsel/update-policy select none").replace(" unattended-upgrades\n", "\n")
    s = s.replace("d-i pkgsel/upgrade select full-upgrade", "d-i pkgsel/upgrade select none").replace("d-i clock-setup/ntp boolean true", "d-i clock-setup/ntp boolean false")
    s += ("\n# --offline: everything from the stick (DVD-1); a missing or failing DHCP must not stop the install with a question.\n"
          "d-i apt-setup/use_mirror boolean false\nd-i apt-setup/cdrom/set-first boolean false\nd-i apt-setup/cdrom/set-next boolean false\n"
          "d-i apt-setup/cdrom/set-failed boolean false\nd-i apt-setup/services-select multiselect\nd-i apt-setup/non-free-firmware boolean true\n"
          "d-i netcfg/dhcp_failed note\nd-i netcfg/dhcp_options select Do not configure the network at this time\n")
# The startup run of early_command reads the value with a "\\n" turned into a line break and gets only the part before it: sh stopped on
# "unterminated quoted string" (the watchdog's printf) and that run did nothing (2026-11-19, QEMU). early_command therefore has no backslash.
for m in re.finditer(r"^d-i preseed/early_command string (.*)", s, flags=re.M):
    if "\\" in m.group(1):
        sys.exit("internal error: a backslash in preseed/early_command (the installer's first run cuts the command there)")
pathlib.Path(dest).write_text(s)
PY
# The installer POWERS OFF when it is done (default). The stick is still in and its boot menu starts the erase, so a reboot with the stick in would
# wipe the machine again. Remove the stick, then power on. --reboot-when-done restores the reboot: only for a machine that will not boot the stick again.
[ "$reboot_when_done" = 1 ] || printf '\n# power off (ACPI) instead of rebooting; exit/halt only stops the CPUs and leaves the machine powered (see make-installer.sh)\nd-i debian-installer/exit/poweroff boolean true\n' >> "$tmp/preseed.cfg"
# Optional overrides for sites where the defaults do not fit (several network cards, no direct internet): the rendered file is changed line by line.
if [ -n "$iface" ]; then sed -i '/netcfg\/choose_interface/d; /^d-i preseed\/early_command /d' "$tmp/preseed.cfg"; printf 'd-i netcfg/choose_interface select %s\nd-i preseed/early_command string %s%s\n' "$iface" "$(cat "$tmp/preseed.cfg.nw")" "$(cat "$tmp/preseed.cfg.wd")" >> "$tmp/preseed.cfg"; fi
if [ -n "$mirror" ]; then sed -i "s|^d-i mirror/http/hostname string .*|d-i mirror/http/hostname string $mirror|; s|^d-i mirror/http/directory string .*|d-i mirror/http/directory string $mirror_dir|" "$tmp/preseed.cfg"; fi
if [ -n "$proxy" ]; then sed -i "s|^d-i mirror/http/proxy string.*|d-i mirror/http/proxy string $proxy|" "$tmp/preseed.cfg"; fi
# --preseed-only FILE: write the rendered preseed there and stop (make-pxe.sh serves it over the network instead of putting it in an ISO).
if [ -n "$preseed_only" ]; then cp "$tmp/preseed.cfg" "$preseed_only"; chmod 600 "$preseed_only"; exit 0; fi
# Is it a Debian ISO? Checked before the NetBird download below.
xorriso -osirrox on -indev "$iso" -extract /install.amd/initrd.gz "$tmp/initrd.gz" -extract /install.amd/vmlinuz "$tmp/vmlinuz" >/dev/null 2>&1 || { echo "this does not look like a Debian amd64 netinst ISO (no /install.amd)" >&2; exit 2; }
# The NetBird package for the ISO (not for --preseed-only above: PXE has no /cdrom, the first boot downloads it there).
nbmap=()
if [ "$nbpkg" = 1 ]; then
    if [ -z "$nbdir" ]; then nbdir="$tmp/netbird"; "$here/fetch-netbird-deb.sh" "$nbdir" "$nbver" >&2 || { echo "could not fetch a verified NetBird package (--no-netbird-package to build without it)" >&2; exit 1; }; fi
    for f in netbird.deb netbird-archive-keyring.asc; do [ -s "$nbdir/$f" ] || { echo "--netbird-package-dir: $f missing" >&2; exit 2; }; done
    nbmap=(-map "$nbdir/netbird.deb" /efdi/netbird.deb -map "$nbdir/netbird-archive-keyring.asc" /efdi/netbird-archive-keyring.asc)
fi
# Put the preseed into the installer's initrd and make both boot menus (BIOS and UEFI) start the unattended install at once.
chmod u+w "$tmp/initrd.gz"
mkdir "$tmp/rd"; cp "$tmp/preseed.cfg" "$tmp/rd/preseed.cfg"
(cd "$tmp/rd" && echo preseed.cfg | cpio -H newc -o --quiet | gzip -9 > "$tmp/preseed.cpio.gz")
cat "$tmp/initrd.gz" "$tmp/preseed.cpio.gz" > "$tmp/initrd.new"
cat > "$tmp/grub.cfg" <<G
set default=0
set timeout=10
menuentry "$label installer (unattended, ERASES THE DISK)" {
    linux /install.amd/vmlinuz auto=true priority=critical file=/preseed.cfg --- quiet
    initrd /install.amd/initrd.gz
}
G
cat > "$tmp/isolinux.cfg" <<G
say $label installer: unattended, ERASES THE DISK, starts in 10 seconds
default install
prompt 0
timeout 100
label install
    kernel /install.amd/vmlinuz
    append auto=true priority=critical file=/preseed.cfg initrd=/install.amd/initrd.gz --- quiet
G
rm -f "$out"
xorriso -indev "$iso" -outdev "$out" -boot_image any replay -joliet on \
    -map "$tmp/initrd.new" /install.amd/initrd.gz -map "$tmp/grub.cfg" /boot/grub/grub.cfg -map "$tmp/isolinux.cfg" /isolinux/isolinux.cfg "${nbmap[@]}" \
    -commit >/dev/null 2>&1 || { echo "writing the ISO failed" >&2; exit 1; }
chmod 600 "$out"
if [ "$generic" = 1 ]; then what="generic: named after its MAC, ERASES the one internal disk"; else what="hostname $host, ERASES $disk"; fi
nbnote="NetBird downloaded at first boot"; [ "${#nbmap[@]}" = 0 ] || nbnote="NetBird $(cat "$nbdir/netbird.version" 2>/dev/null || echo '?') on the stick"
echo "installer written: $out ($what, $nbnote${join:+, joins through $join}${codefile:+, join code inside: treat as a secret})"
