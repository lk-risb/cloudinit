<div align="center">

# cloudinit

**Turns a blank machine into a named Debian 13 host that you can reach over SSH, without a keyboard.**

[![Tests](https://github.com/lk-risb/cloudinit/actions/workflows/tests.yml/badge.svg)](.github/workflows/tests.yml)
[![Debian](https://img.shields.io/badge/Debian-13_trixie-A81D33?logo=debian&logoColor=white)](https://www.debian.org/)
[![Secrets](https://img.shields.io/badge/secrets-gitleaks-blue)](SECURITY.md)
[![License](https://img.shields.io/badge/License-EUPL--1.2-blue)](LICENSE)

</div>

The machine gets a `debian` user with your SSH key, no SSH password login and automatic security updates. It can also join a NetBird
network at its first boot. Lietuviškai: [README-LT.md](README-LT.md).

**WARNING: INSTALL erases the whole disk.** The USB stick and network boot start the install after 10 seconds and ask nothing. While network
boot is on, every computer that boots from that network is erased, except the machines that are already finished.

| Way | Use for | Tools in `provision/` |
|---|---|---|
| USB stick | one machine, or many one after another | `make-installer.sh`, `write-usb.sh` |
| Network boot | many machines on one wired network | `make-pxe.sh --batch`, `pxe-server.sh` |
| Cloud seed | a virtual machine from a Debian cloud image | `make-seed.sh` |

The USB stick and network boot need a cable with DHCP and internet access (the stick also has `--offline`). Wi-Fi is not supported.

With `--generic`, one stick, folder or seed works for many machines. The name comes from the last 6 hex digits of the wired card's MAC address. The
installer takes the one internal disk; with none or several it erases nothing.

## Quick start

The build machine needs `python3`, `xorriso`, `cpio`, `gzip`, `curl` and `gpg`.

```bash
git clone https://github.com/lk-risb/cloudinit.git
cd cloudinit
```

### USB stick

Download the Debian 13 netinst ISO and check it against Debian's signed `SHA256SUMS`.

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-netinst.iso --generic --ssh-key ~/.ssh/id_ed25519.pub --out installer.iso
sudo provision/write-usb.sh --iso installer.iso
```

Boot the machine from the stick. It powers off when it is done. Remove the stick, then power on.

### Network boot

Download and check Debian's `netboot.tar.gz` ([how](docs/provisioning.md#before)). `SERVER` is a Debian 13 machine on the same wired network, with
`dnsmasq-base`.

```bash
provision/make-pxe.sh --batch --netboot netboot.tar.gz --out pxe --ssh-key ~/.ssh/id_ed25519.pub
scp -r pxe debian@SERVER:
```

On the server:

```bash
sudo pxe/pxe-server.sh start
sudo pxe/pxe-server.sh status
sudo pxe/pxe-server.sh stop
```

On each machine, choose network boot in its boot menu. Nothing else is pressed. Before `start`, read how to
[protect the machines that are already on that network](docs/provisioning.md#before).

### Cloud seed

```bash
provision/make-seed.sh --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub --out seed.iso
```

Attach `seed.iso` to the first boot of a Debian 13 genericcloud image.

## More

- [docs/provisioning.md](docs/provisioning.md): all options, the join, what is tested and what is not
- [CONTRIBUTING.md](CONTRIBUTING.md): checks and releases
- [SECURITY.md](SECURITY.md): what is a secret here, how to report a problem

## License

EUPL-1.2. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
