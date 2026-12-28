#!/bin/sh
# Run the network steps (pick-iface.sh, net-wait.sh) AFTER the installer has loaded the network drivers (runs in preseed/early_command, busybox sh).
# From a stick or CD, early_command runs before the installer installs the network drivers from the stick (load-cdrom, menu 1600) and loads
# them (ethdetect, 1700): pick-iface.sh found no wired card ("no wired card at all after 20s" in QEMU with a virtio card, whose driver is on the
# stick like e1000e's), and with the cable unplugged the installer's own choice took the Wi-Fi card (QEMU 2026-11-19, the same as on a real
# laptop). This registers FILE as an installer step of its own between ethdetect (1700) and netcfg (1800): main-menu runs every unpacked
# package that has an Installer-Menu-Item, in that order, by running its postinst. FILE's output goes to the installer's syslog.
# The entry ends with a blank line: the installer appends the packages it loads later to the same file, and without it the next entry ran
# into this one ("not installed", the step failed; QEMU 2026-11-19).
# Usage: sh net-step.sh FILE. Running it again replaces the step and adds no second entry.
DPKG="${EFDI_DPKG_DIR:-/var/lib/dpkg}"; PKG=efdi-network-first
# The step talks to debconf (pick-iface.sh sets netcfg/choose_interface): like preseed_command, it loads confmodule first. Without it
# debconf-set waited for ever and the install stood still after the choice (QEMU 2026-11-19).
{ echo '#!/bin/sh'; echo '. /usr/share/debconf/confmodule'; echo "log-output -t efdi sh $DPKG/info/$PKG.steps"; echo 'exit 0'; } > "$DPKG/info/$PKG.postinst"
cp "$1" "$DPKG/info/$PKG.steps"
chmod 755 "$DPKG/info/$PKG.postinst"
grep -q "^Package: $PKG\$" "$DPKG/status" 2>/dev/null ||
    printf '\nPackage: %s\nStatus: install ok unpacked\nVersion: 1\nArchitecture: all\nInstaller-Menu-Item: 1750\nDescription: choose the wired network card\n\n' "$PKG" >> "$DPKG/status"
exit 0
