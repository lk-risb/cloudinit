# Provisioning a Debian 13 machine

The kit puts Debian 13 on a machine and makes it reachable: a `debian` user with your SSH key and passwordless `sudo`, SSH password login off,
root locked, automatic security updates (no automatic reboot), and optionally a join at the first boot. It installs nothing else.
Lietuviškai: [paruosimas.md](paruosimas.md).

## Choose a method

| Method | Use for | Tool |
|---|---|---|
| Installer ISO | bare metal, or a VM from scratch | `provision/make-installer.sh`, then `provision/write-usb.sh` |
| Network boot | many machines on one wired network | `provision/make-pxe.sh --batch`, then `pxe-server.sh` |
| Cloud-init seed | a Debian 13 genericcloud image | `provision/make-seed.sh` |

You need your SSH public key (`.pub` file). The builders need `python3` and `xorriso`; the installer ISO also needs `cpio`, `gzip` and,
for the NetBird package, `curl` and `gpg`.

## Common options

| Option | Meaning |
|---|---|
| `--hostname NAME` | host name (letters, digits, hyphens) |
| `--generic` | one stick or seed for many machines, see below |
| `--netbird-key-file FILE` | seed only: NetBird setup key (one UUID); needs `--netbird-url` or `EFDI_NETBIRD_URL` |
| `--timezone Area/City` | default UTC, or `EFDI_TIMEZONE` |
| `--console-password-hash-file FILE` | password for `debian` at keyboard and screen only; make the hash with `mkpasswd -m yescrypt` |
| `--label TEXT` | name shown in the boot menu, motd, user name and failure screen; default `Debian`, or `EFDI_LABEL` |
| `--suffix -name` | end of the host name with `--generic`; default `-host`, or `EFDI_HOST_SUFFIX` |

## Installer ISO

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-netinst.iso --disk /dev/sda --hostname host-01 \
    --ssh-key ~/.ssh/id_ed25519.pub --out installer.iso
sudo provision/write-usb.sh --iso installer.iso
```

Check the netinst ISO against Debian's signed `SHA256SUMS` first.

**Warning: the booted installer erases `--disk` without asking.** Check that the name is right for that machine. `write-usb.sh` also erases
the whole stick. It accepts only a USB disk that does not hold the running system, asks you to type `WIPE <device>`, and reads the stick back.

1. Connect a network cable with DHCP and internet access. Wi-Fi is not supported.
2. Boot the machine from the stick. The install starts after 10 seconds and asks nothing.
3. The machine powers off when it is done. Remove the stick, then power on. `--reboot-when-done` reboots instead; use it only if the machine
   cannot boot the stick again.

An install that does not finish in 40 minutes prints `INSTALL FAILED` and powers off.

| Option | Use when |
|---|---|
| `--ip a.b.c.d/nn --gateway IP [--dns IP]` | the address is static |
| `--interface enp3s0` | the installer must use one named card |
| `--mirror host[:port] [--mirror-dir /debian]` | you have your own Debian mirror |
| `--proxy http://host:port` | the internet is reachable only through a proxy (no user name or password) |
| `--resolvers IP[,IP]` | the DNS from DHCP does not resolve; used only then, and kept on the machine |
| `--join NAME`, `--join-code-file FILE` | join at the first boot, see below |
| `--netbird-version V`, `--netbird-package-dir DIR`, `--no-netbird-package` | control the NetBird package on the stick |

By default the build machine downloads the NetBird package and puts it on the ISO. It accepts only the pinned repository key
(`EFDI_NETBIRD_KEY_FPR` changes the pin) and checks the signature and checksums.

### Offline install

`--offline` needs the Debian DVD-1 ISO (8 GB stick or larger). The install uses no network. The machine installs `unattended-upgrades` at its
first boot that reaches `deb.debian.org`. The join also waits for the network.

## One stick or seed for many machines (`--generic`)

- The host name is the last 6 hex digits of the first wired card's MAC address (never Wi-Fi), plus the suffix.
- The installer erases the one internal disk (not USB, not removable). With no internal disk, or more than one, it erases nothing, shows
  a dialog with the reason and powers off after 60 seconds.
- `--pick smallest|largest|first` chooses among several internal disks. `efdi_pick=smallest` on the kernel line does the same at boot.
- An ISO with a join code is a secret. Anyone who has the stick can use the code.

## Network boot

For a batch of new machines on one wired network. One machine on that network (Debian 13, wired card, address by DHCP) serves the install.
A person only chooses network boot on each new machine. Nothing is pressed after that: it installs, restarts and joins.

**Warning: while network boot is on, every computer that boots from the network there is erased after 10 seconds, without a question.** The
screen says so in these 10 seconds. To stop it, press the down arrow and Enter (UEFI), or Enter (BIOS). The computer then starts from its own disk.

A machine is not installed twice by itself:

- At the end of its install, the machine reports to the server. The server keeps that in `pxe/machines/`, also after a restart of the server.
- From then on, the menu of that machine starts its own disk after 10 seconds. A person can still choose INSTALL to install it again.
- An install that failed half way gave no report. The next network boot installs the machine again.
- A machine that cannot reach the server at the end powers off instead of restarting, and `status` shows `no` for it. Its install is complete. Before
  you start it again, run `touch pxe/machines/aa-bb-cc-dd-ee-ff.finished` on the server with its MAC address. Without that, a BIOS machine is installed
  again while network boot is on.

The name, the disk choice, the SSH key and the join are the same as with `--generic` on the stick. UEFI (with Secure Boot) and BIOS both work.

If the network is first in the boot order of the machine, you do not have to change that. After the install it shows the menu for 10 seconds and
starts its own disk. When network boot is off, the firmware waits for the network for a short time and then starts the disk.

### Before

1. On your computer, get Debian's network boot files.

   ```bash
   curl -fsSLO https://deb.debian.org/debian/dists/trixie/main/installer-amd64/current/images/netboot/netboot.tar.gz
   ```

2. Get their checksums.

   ```bash
   curl -fsSLO https://deb.debian.org/debian/dists/trixie/main/installer-amd64/current/images/SHA256SUMS
   ```

3. Compare. The answer must be `netboot.tar.gz: OK`. After a new Debian point release, download again: old files stop with "no kernel modules".

   ```bash
   sed -n 's# ./netboot/netboot.tar.gz# netboot.tar.gz#p' SHA256SUMS | sha256sum -c
   ```

4. Make the folder. `--out` must not exist yet. `--batch` always means `--generic`. The other options of the installer ISO work here too, but not
   `--ip`, `--offline` and the NetBird package.

   ```bash
   provision/make-pxe.sh --batch --netboot netboot.tar.gz --out pxe --ssh-key ~/.ssh/id_ed25519.pub --suffix -edge \
       --join join.example --join-code-file code.txt
   ```

5. Copy the folder to the machine that serves it.

   ```bash
   scp -r pxe debian@SERVER:
   ```

6. On the server, install the DHCP and TFTP program. Take `dnsmasq-base`: the package `dnsmasq` also starts a DNS server at every boot.

   ```bash
   sudo apt-get install dnsmasq-base
   ```

7. Protect every machine that is on this network already and must keep its disk, if the network is first in its boot order. Write its MAC address with
   small letters and hyphens. A machine that an earlier batch installed on UEFI has a mark on its disk and needs nothing.

   ```bash
   touch pxe/machines/aa-bb-cc-dd-ee-ff.finished
   ```

### Install the machines

1. On the server, start network boot. It takes the wired card with the default route. For another card, add its name.

   ```bash
   sudo pxe/pxe-server.sh start
   ```

2. Connect each machine with a cable to the same network, on mains power. Install one machine alone first, then the others.
3. Start it and open the boot menu (often F12, F9 or Esc). Choose the network card, IPv4. Press nothing more. **This erases the disk.**
4. See the machines: name, started, finished. `no` means: not finished.

   ```bash
   sudo pxe/pxe-server.sh status
   ```

5. When every machine is finished, stop network boot. It also stops by itself after 12 hours.

   ```bash
   sudo pxe/pxe-server.sh stop
   ```

6. On the server, delete the answers. They hold the join code. Keep the rest of the folder: it knows the finished machines. For the next batch,
   copy the new folder over it (step 5 of "Before").

   ```bash
   rm pxe/preseed.cfg
   ```

7. On your computer, delete the folder.

   ```bash
   rm -r pxe
   ```

8. Log in through the server. The machine shows its name and address on its screen until it has joined.

   ```bash
   ssh -J debian@SERVER debian@ADDRESS
   ```

If a laptop does not offer network boot: turn on "network stack" or "PXE boot" in its firmware. If Secure Boot refuses the file: allow the "Microsoft
3rd party UEFI CA" there. The stick needs it too. If one of several machines shows a network error: start it again. A DHCP server can offer
the same address to two machines that ask in the same second.

The server knows a machine by the MAC address of the card it boots from:

- Do not use one USB network adapter or dock for several laptops. The second laptop then counts as finished and starts its own disk.
- A finished machine without UEFI that boots through another card counts as new and is erased.
- A machine with several wired cards can show another name in `status` than its own name.
- If an install that you chose by hand on a finished machine fails, choose INSTALL by hand again.
- "Failed to retrieve the preconfiguration file" on a finished machine: its menu did not reach it, and the server refused the install. Nothing is
  erased. Restart the machine.

### What the server does and does not do

- It gives out no addresses. The network's own DHCP server does that, for every client. Ours only adds "boot from here" (proxy-DHCP) for machines that
  ask for network boot.
- It answers on the one wired card only: UDP 67, 69 and 4011, TCP 8069. On an EFDI edge it opens these ports in the edge's firewall
  for that card and closes them again at `stop`.
- It is off until `start`, and off again after `stop`, after 12 hours or after a restart of the server. Nothing starts at boot.
- It accepts one thing from the network: the report "this MAC address is finished", for at most 200 machines. A report can only keep a disk, never erase
  one. Somebody on that network can send a false report. The machine then starts its own disk instead of the install.
- **While it runs, anybody on that network can read the answers of the installer (plain HTTP):** the join code, the SSH public key and, if you gave
  one, the hash of the console password. The code only leads into the waiting group (`WAITING`), which reaches nothing: a person has to let each machine
  further. Use a code for this batch only, let it end soon, and stop network boot after the last machine.

### What comes from the internet

| From | What | Per machine |
|---|---|---|
| the server | boot loader, kernel, installer, answers | about 60 MB |
| `deb.debian.org`, `security.debian.org` | all packages (the newest ones, so no second round of updates) | about 470 MB |
| the join name, `pkgs.netbird.io` | join script and NetBird, at the first boot | see the join script |

One install took 9 minutes in a virtual machine. Ten machines at once need about 5 GB. An install that is not ready after 40 minutes powers the
machine off, with its old disk already erased. So start ten at once only on a line of 50 Mbit/s or more; on a slower line, start them in groups.

The packages are not served locally: a mirror or cache is one more service on the server, and its address would stay in the package settings of every
installed machine.

Debian's network boot files hold no firmware for chips (Wi-Fi, graphics); the ISO does. Look on the first machine for what is missing:

```bash
sudo dmesg | grep -i firmware
```

### One machine by its MAC address

```bash
provision/make-pxe.sh --netboot netboot.tar.gz --tftp-root /srv/tftp --http-root /srv/http --server http://192.0.2.5:8080 \
    --mac aa:bb:cc:dd:ee:ff --disk /dev/sda --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub
provision/make-pxe.sh --remove --tftp-root /srv/tftp --http-root /srv/http --mac aa:bb:cc:dd:ee:ff
```

The script writes files for one MAC address. You run the DHCP, TFTP and HTTP servers. A BIOS machine boots `pxelinux.0`; a UEFI machine boots
`debian-installer/amd64/bootnetx64.efi`. The address comes from DHCP, so `--ip` is refused.

**Warning: a machine with an entry is erased without asking.** Run `--remove` after the install. The preseed holds the join code and travels
over plain HTTP: use an isolated network and a one-time code, and turn directory listing off.

## Cloud-init seed

```bash
provision/make-seed.sh --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub --out seed.iso
```

Attach `seed.iso` to the first boot of a Debian 13 genericcloud image. A static address needs `--ip`, `--gateway` and `--interface`.

## Join at the first boot (installer ISO and network boot)

The image holds no NetBird setup key. `--join NAME` installs `efdi-join.service`. The machine fetches `https://NAME/join/linux`, runs it only
after a complete download, and tries again until it succeeds, also after a restart: every 30 seconds while the download fails, every 5
minutes when the join script fails (the server counts wrong codes). A failure holds up nothing.
`/etc/efdi/join` (root, 0600) holds `NAME=` and `CODE=`. The code is removed after the join.

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-DVD-1.iso --offline --generic --suffix -edge --ssh-key ~/.ssh/id_ed25519.pub \
    --join join.example --join-code-file code.txt --no-netbird-package --out installer.iso
```

Without `--join-code-file` the console shows the machine name, its address and the line `sudo efdi-join`. Type it over SSH as `debian`; it asks for the code and does not show it.
You can type it at the keyboard only if the image has `--console-password-hash-file`.

```bash
sudo journalctl -u efdi-join
```

## NetBird join (cloud-init seed)

The join runs as `efdi-join-mesh.service`. It retries every 30 seconds and shows the last failure on the console. After 20 tries it prints
`NETBIRD JOIN FAILED` and powers the machine off. The key stays on the disk (mode 600) and the next boot tries again. The key is removed after
the join.

```bash
sudo systemctl status efdi-join-mesh
sudo journalctl -u efdi-join-mesh
```

The builders warn when the management URL does not answer over TLS. They cannot check the key: bring up one machine before you ship the rest.

## Secrets

An ISO, seed or preseed with a setup key, join code or password hash is a secret. Delete it after use. Use one-time codes where you can.

## Tests

`tools/release-test.sh` runs ShellCheck and the unit tests. Commands are stubbed. The offline generic installer ISO was run in virtual
machines: BIOS and UEFI with Secure Boot, the image as a USB stick, a stick that appears late, reinstall over an old install, two internal
disks, only the second network card connected, a join address that answers 404 and later the script, and the join script up to its key
request. Network boot (`--batch`) was run in virtual machines on a network with its own DHCP server, on BIOS and
UEFI with Secure Boot, with the network first in the boot order: from power-on to the call of the join line (a stand-in join service) with no key
pressed, two installs side by side, the next network boot of a finished machine (own disk, also after a restart of the server and with a lost menu
file), an install cut off half way (installed again), a machine that cannot report (powers off), a normal client, a DHCP server with a dead DNS
(`--resolvers`), the end by itself (with a shorter time). The entry for one MAC address was run on UEFI up to the start of the installer. Not tested:
network boot on real hardware, ten machines at once, a Windows disk behind the menu, a join with a real code, the watchdog message, the seed and
`--interface` paths.
