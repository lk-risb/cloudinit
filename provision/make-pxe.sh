#!/usr/bin/env bash
# Set up network boot (PXE): the same unattended Debian 13 install as make-installer.sh, without a USB stick.
# A BATCH: any machine on the wired network, no MAC address needed.
#   provision/make-pxe.sh --batch --netboot netboot.tar.gz --out pxe --ssh-key ~/.ssh/id_ed25519.pub [options of make-installer.sh]
# It writes one folder: tftp/ (Debian's netboot files and our menus), preseed.cfg (mode 600: it can hold the join code), machines/ (which machines
# are finished) and pxe-server.sh, which serves the folder. --batch is always --generic and --reboot-when-done.
# A MACHINE THAT BOOTS FROM THE NETWORK IS ERASED AND INSTALLED AFTER 10 SECONDS, without a question. A machine that finished its install reports
# that (report-done.sh, pxe-http.py) and from then on starts its own disk; a person can still choose the install again.
# ONE machine:
#   provision/make-pxe.sh --netboot netboot.tar.gz --tftp-root /srv/tftp --http-root /srv/http --server http://192.0.2.5:8080 \
#       --mac aa:bb:cc:dd:ee:ff --disk /dev/sda --hostname HOST-01 --ssh-key ~/.ssh/id_ed25519.pub [options of make-installer.sh]
#   provision/make-pxe.sh --remove --tftp-root /srv/tftp --http-root /srv/http --mac aa:bb:cc:dd:ee:ff
# For one machine it only writes files. You run the DHCP/TFTP server (dnsmasq, docs) and an HTTP server for --http-root yourself.
# Per machine it writes: <http-root>/<mac-with-dashes>.cfg (the preseed; holds the join code and the password hash: mode 600, so the HTTP server must run as the user that runs this script, or give the file to its group with chmod 640; serve it only on a trusted network),
#   <tftp-root>/debian-installer/amd64/pxelinux.cfg/01-<mac> (BIOS) and <tftp-root>/debian-installer/amd64/grub/mac/<mac>.cfg (UEFI).
# A machine whose MAC has no entry gets Debian's normal interactive menu: nothing is erased. A machine WITH an entry is erased without asking, so run
# --remove as soon as it has installed (the installer powers the machine off when done, so it does not reinstall itself in the meantime).
# The network setting comes from DHCP (PXE needs it anyway): give the machine a DHCP reservation for a fixed address; --ip is not available here.
# Other options (--join --join-code-file --timezone --console-password-hash-file --interface --mirror --mirror-dir --proxy --resolvers
# --label --suffix --generic --pick --reboot-when-done) are passed to make-installer.sh. --generic replaces --disk and --hostname.
# Get netboot.tar.gz from deb.debian.org/debian/dists/trixie/main/installer-amd64/current/images/netboot/ and check it
# against the SHA256SUMS next to it.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
netboot=""; tftp=""; http=""; server=""; mac=""; remove=0; pass=(); disk=""; host=""; pub=""; generic=0; batch=0; out=""
die() { echo "$*" >&2; exit 2; }
while [ $# -gt 0 ]; do
    case "$1" in
        --netboot) netboot="${2:?"$1 needs a value"}"; shift 2 ;;
        --tftp-root) tftp="${2:?"$1 needs a value"}"; shift 2 ;;
        --http-root) http="${2:?"$1 needs a value"}"; shift 2 ;;
        --server) server="${2:?"$1 needs a value"}"; shift 2 ;;
        --mac) mac="${2:?"$1 needs a value"}"; shift 2 ;;
        --remove) remove=1; shift ;;
        --batch) batch=1; shift ;;
        --out) out="${2:?"$1 needs a value"}"; shift 2 ;;
        --disk) disk="${2:?"$1 needs a value"}"; pass+=("$1" "$2"); shift 2 ;;
        --hostname) host="${2:?"$1 needs a value"}"; pass+=("$1" "$2"); shift 2 ;;
        --ssh-key) pub="${2:?"$1 needs a value"}"; pass+=("$1" "$2"); shift 2 ;;
        --generic) generic=1; pass+=("$1"); shift ;;
        --ip|--gateway|--dns) echo "$1 is not used with PXE: the address comes from DHCP (give the machine a reservation)" >&2; exit 2 ;;
        --join|--join-code-file|--timezone|--console-password-hash-file|--interface|--mirror|--mirror-dir|--proxy|--resolvers|--pick|--label|--suffix) pass+=("$1" "${2:?"$1 needs a value"}"); shift 2 ;;
        --reboot-when-done) pass+=("$1"); shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done
if [ "$batch" = 1 ]; then
    { [ -z "$mac$disk$host$tftp$http$server" ] && [ "$remove" = 0 ]; } || die "--batch is for any machine: no --mac, --disk, --hostname, --tftp-root, --http-root, --server or --remove"
    [ -n "$out" ] || die "--out: the folder to write"
    [ ! -e "$out" ] || die "--out: $out exists. Delete it (it can hold a join code) or give another name"
    [ -f "$netboot" ] || die "--netboot: netboot.tar.gz not found"
    umask 077
    mkdir "$out"; trap 'rm -rf "$out"' EXIT
    "$here/make-installer.sh" --preseed-only "$out/preseed.cfg" --generic --reboot-when-done "${pass[@]}"
    sed -i "s#^    touch /tmp/efdi-done\$#&; echo '$(base64 -w0 "$here/report-done.sh")' | base64 -d > /tmp/report-done.sh; sh /tmp/report-done.sh#" "$out/preseed.cfg"
    grep -q report-done "$out/preseed.cfg" || die "internal error: the report is not in the preseed"
    mkdir "$out/tftp"; tar -xzf "$netboot" -C "$out/tftp"
    amd="$out/tftp/debian-installer/amd64"
    if [ ! -f "$amd/linux" ] || [ ! -f "$amd/initrd.gz" ] || [ ! -f "$amd/grub/grub.cfg" ]; then die "$netboot does not look like Debian's netboot archive"; fi
    # pxe-server.sh puts its own address in place of @SERVER@ when it starts (it comes from DHCP and can change).
    # UEFI. "exit" goes to the firmware's setup screen on some machines (seen with OVMF), so the disk's own boot loader is started; "exit" is for a
    # disk without one. Not /EFI/BOOT/BOOTX64.EFI: our own installer stick has that file, and it erases without asking.
    # A finished machine gets "set default=1" from the file with its MAC address, or from the mark on its own disk (a later batch does not know it).
    # GRUB cannot test for a file over TFTP ([ -f ] is always false); reading one that is not there does no harm.
    mkdir "$amd/grub/finished"; printf 'set default=1\nset again=/again\n' > "$amd/grub/finished.cfg"
    cat > "$amd/grub/grub.cfg" <<'G'
set default=0
set timeout=10
if search --no-floppy --file --set=mark /EFI/debian/efdi-installed; then set default=1; fi
source $prefix/finished/$net_default_mac
menuentry "INSTALL Debian: ERASES THE WHOLE DISK. To stop: arrow down, then Enter" {
    linux /debian-installer/amd64/linux auto=true priority=critical BOOTIF=01-$net_default_mac url=http://@SERVER@$again/preseed.cfg --- quiet
    initrd /debian-installer/amd64/initrd.gz
}
menuentry "Start this computer from its own disk (nothing is erased)" {
    for f in /EFI/debian/shimx64.efi /EFI/Microsoft/Boot/bootmgfw.efi; do
        if search --no-floppy --file --set=root $f; then
            chainloader $f
            boot
        fi
    done
    exit
}
G
    # BIOS. ipappend 2 adds BOOTIF=01-<mac>. No key = install, Enter = own disk. In Debian's archive the folder is a link: "scp -r" would make two of it.
    bios="$out/tftp/pxelinux.cfg"; rm -rf "$bios" "$amd/pxelinux.cfg"; mkdir "$bios"
    cat > "$bios/default" <<'P'
say In 10 seconds Debian is INSTALLED. This ERASES THE WHOLE DISK of this computer.
say To stop: press Enter. The computer then starts from its own disk.
default disk
ontimeout install
prompt 1
timeout 100
label disk
    localboot 0
label install
    kernel debian-installer/amd64/linux
    ipappend 2
    append initrd=debian-installer/amd64/initrd.gz auto=true priority=critical url=http://@SERVER@/preseed.cfg --- quiet
P
    # The same for a finished machine: no key = own disk.
    sed -e '1s/.*/say Installed already. In 10 seconds this computer starts from its own disk./' \
        -e '2s/.*/say To install it again: type install, Enter. This ERASES THE WHOLE DISK./' \
        -e '/^ontimeout /d' -e 's#@SERVER@/#&again/#' "$bios/default" > "$bios/finished"
    mkdir "$out/machines"
    install -m 700 "$here/pxe-server.sh" "$here/pxe-http.py" "$out"
    trap - EXIT
    echo "network boot folder written: $out (it can hold the join code: treat it as a secret). Copy it to the machine that serves it and run there: sudo $(basename "$out")/pxe-server.sh start"
    exit 0
fi
[ -z "$out" ] || die "--out needs --batch"
[[ "$mac" =~ ^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$ ]] || { echo "--mac: the machine's MAC address, aa:bb:cc:dd:ee:ff" >&2; exit 2; }
mac="$(printf '%s' "$mac" | tr 'A-F' 'a-f')"; dashed="${mac//:/-}"
[ -d "$tftp" ] || { echo "--tftp-root: directory not found" >&2; exit 2; }
[ -d "$http" ] || { echo "--http-root: directory not found" >&2; exit 2; }
amd="$tftp/debian-installer/amd64"
if [ "$remove" = 1 ]; then
    rm -f "$http/$dashed.cfg" "$amd/pxelinux.cfg/01-$dashed" "$amd/grub/mac/$mac.cfg"
    echo "removed the entry for $mac (a machine with that MAC gets the normal Debian menu again)"
    exit 0
fi
[[ "$server" =~ ^http://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] || { echo "--server: the URL the installer fetches the preseed from, http://host[:port] (the HTTP server for --http-root)" >&2; exit 2; }
if [ -z "$pub" ] || { [ "$generic" = 0 ] && { [ -z "$disk" ] || [ -z "$host" ]; }; }; then echo "--ssh-key and either --generic or --disk and --hostname are required (as for make-installer.sh)" >&2; exit 2; fi
# --generic: the installer's late_command names the machine, so no hostname= on the boot line.
name_arg="${host:+hostname=$host }"; what="${host:-generic}"; erases="${disk:-the one internal disk}"
# 1. The netboot files, once.
if [ ! -f "$amd/linux" ]; then
    [ -f "$netboot" ] || { echo "--netboot: netboot.tar.gz not found (and $tftp has no netboot files yet)" >&2; exit 2; }
    tar -xzf "$netboot" -C "$tftp"
fi
if [ ! -f "$amd/linux" ] || [ ! -f "$amd/initrd.gz" ] || [ ! -f "$amd/grub/grub.cfg" ]; then echo "$tftp does not look like Debian's netboot tree" >&2; exit 2; fi
# 2. The preseed for this machine (mode 600: it can hold a key and a password hash; the TFTP files below stay readable for the TFTP server, they hold no secret).
( umask 077; "$here/make-installer.sh" --preseed-only "$http/$dashed.cfg" "${pass[@]}" )
# hostname= is needed here: the network comes up before the preseed is fetched, so the preseed hostname is too late (seen on a real PXE install: the machine kept "debian").
# BOOTIF= names the card it booted from (wired: PXE is): netcfg configures that one, never a Wi-Fi card that the automatic choice could take
# when the cable reports no link in time (seen with the stick installer, 2026-11-19). pxelinux IPAPPEND 2 does the same for BIOS only.
cmdline="auto=true priority=critical ${name_arg}BOOTIF=01-$dashed url=$server/$dashed.cfg --- quiet"
# 3. BIOS: pxelinux reads pxelinux.cfg/01-<mac> before the default menu.
mkdir -p "$amd/pxelinux.cfg"
cat > "$amd/pxelinux.cfg/01-$dashed" <<P
default install
prompt 0
timeout 100
label install
    kernel debian-installer/amd64/linux
    append initrd=debian-installer/amd64/initrd.gz $cmdline
P
# 4. UEFI: GRUB gets one extra file per MAC, found through net_default_mac; the stock menu stays for every other machine.
mkdir -p "$amd/grub/mac"
cat > "$amd/grub/mac/$mac.cfg" <<G
set timeout=10
menuentry "Unattended install of $what (ERASES THE DISK)" {
    linux /debian-installer/amd64/linux $cmdline
    initrd /debian-installer/amd64/initrd.gz
}
G
# shellcheck disable=SC2016  # GRUB's variables. An older hook: [ -f ] is always false over TFTP.
sed -i '/^if \[ -f \$prefix\/mac\//,/^fi$/c\configfile $prefix/mac/$net_default_mac.cfg' "$amd/grub/grub.cfg"
if ! grep -q 'efdi-per-mac' "$amd/grub/grub.cfg"; then
    {
        cat <<'H'
# efdi-per-mac: a machine with its own file under mac/ boots that entry
configfile $prefix/mac/$net_default_mac.cfg
H
        cat "$amd/grub/grub.cfg"
    } > "$amd/grub/grub.cfg.new"
    mv "$amd/grub/grub.cfg.new" "$amd/grub/grub.cfg"
fi
echo "PXE entry written for $mac ($what, ERASES $erases). Boot the machine from the network. When it has installed, run: $0 --remove --tftp-root $tftp --http-root $http --mac $mac"
