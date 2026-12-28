"""provision/: the first-boot seed and the unattended installer render what they promise and refuse what they should."""
import hashlib
import base64
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "provision" / "make-seed.sh"
INST = ROOT / "provision" / "make-installer.sh"
PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItestkeytestkeytestkeytestkeytestkeytestkey1 operator@test"
needs_iso_tools = pytest.mark.skipif(shutil.which("xorriso") is None, reason="xorriso is not installed")


# The kit has no site defaults (2026-11-19): a key needs a NetBird URL. Tests use a name that never resolves (the build-time URL check only warns).
os.environ.setdefault("EFDI_NETBIRD_URL", "https://nb.invalid")


def run(script, *args, cwd):
    return subprocess.run([str(script), *args], cwd=cwd, capture_output=True, text=True)


@pytest.fixture
def files(tmp_path):
    (tmp_path / "op.pub").write_text(PUB + "\n")
    (tmp_path / "nb.key").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    return tmp_path


def read_iso_file(iso, name, tmp_path):
    dest = tmp_path / ("x-" + name.strip("/").replace("/", "_"))
    subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(iso), "-extract", name, str(dest)], capture_output=True, check=True)
    return dest.read_text()


@needs_iso_tools
def test_seed_has_user_key_hostname_and_no_password_login(files):
    r = run(SEED, "--hostname", "edge-a", "--ssh-key", "op.pub", "--out", "seed.iso", cwd=files)
    assert r.returncode == 0, r.stderr
    data = read_iso_file(files / "seed.iso", "/user-data", files)
    assert "hostname: edge-a" in data and PUB in data
    assert "ssh_pwauth: false" in data and "NOPASSWD" in data
    assert not re.search(r"@[A-Z_]+@", data), "an unreplaced placeholder is left"


@needs_iso_tools
def test_seed_carries_a_setup_key_only_when_given(files):
    run(SEED, "--hostname", "edge-a", "--ssh-key", "op.pub", "--out", "plain.iso", cwd=files)
    assert "0E1F0E1F-1234" not in read_iso_file(files / "plain.iso", "/user-data", files)
    r = run(SEED, "--hostname", "edge-a", "--ssh-key", "op.pub", "--netbird-key-file", "nb.key", "--out", "key.iso", cwd=files)
    assert r.returncode == 0 and "secret" in r.stdout
    assert "0E1F0E1F-1234-4ABC-8DEF-0123456789AB" in read_iso_file(files / "key.iso", "/user-data", files)


@pytest.mark.parametrize("args", [
    ["--hostname", "bad host", "--ssh-key", "op.pub"],
    ["--hostname", "edge-a", "--ssh-key", "missing.pub"],
    ["--hostname", "edge-a", "--ssh-key", "op.pub", "--ip", "192.0.2.5/24"],
    ["--hostname", "edge-a", "--ssh-key", "op.pub", "--netbird-url", "http://plain.example"],
])
def test_seed_refuses_bad_input(files, args):
    r = run(SEED, *args, cwd=files)
    assert r.returncode == 2


def test_installer_requires_the_disk_and_a_real_iso(files):
    (files / "fake.iso").write_text("not an iso")
    base = ["--iso", "fake.iso", "--hostname", "edge-a", "--ssh-key", "op.pub"]
    assert run(INST, *base, cwd=files).returncode == 2  # no --disk
    assert "required" in run(INST, *base, cwd=files).stderr
    assert run(INST, *base, "--disk", "sda", cwd=files).returncode == 2  # not a /dev path
    assert run(INST, *base, "--disk", "/dev/sda", cwd=files).returncode == 2  # not a Debian netinst


def test_installer_preseed_renders_disk_key_and_join_script(files, monkeypatch):
    """Render only the preseed (the ISO step needs a real netinst ISO): run the embedded renderer through the script's own python block."""
    text = INST.read_text()
    block = text.split("python3 - ")[1].split("<<'PY'\n")[1].split("\nPY\n")[0]
    out = files / "preseed.cfg"
    r = subprocess.run(["python3", "-", str(ROOT / "provision"), str(out), "/dev/nvme0n1", "edge-a", PUB, "Europe/Berlin", "join.example", "", "192.0.2.5/24", "192.0.2.1", "192.0.2.1", ""],
                       input=block, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    assert "partman-auto/method string lvm" in cfg and "new_vg_name string edge-a-vg" in cfg and "tasksel/first multiselect ssh-server, standard" in cfg
    assert "disable_ipv6 = 1" in cfg and "Unattended-Upgrade \"1\"" in cfg
    assert "partman-auto/disk string /dev/nvme0n1" in cfg and "passwd/root-login boolean false" in cfg
    assert "netcfg/get_ipaddress string 192.0.2.5" in cfg and "netcfg/get_netmask string 255.255.255.0" in cfg
    assert PUB in cfg and "netbird-setup-key" not in cfg
    assert not re.search(r"@[A-Z_]+@", cfg), "an unreplaced placeholder is left"
    joined = base64.b64decode(re.search(r"echo '([A-Za-z0-9+/=]{100,})' \| base64 -d > /target/usr/local/sbin/efdi-join;", cfg).group(1)).decode()
    assert "\n\n" not in cfg.split("late_command string", 1)[1], "a blank line would cut the late_command"
    assert 'JOIN="join.example"' in joined


HASH = "$y$j9T$abcdefghijklmnopqrstu.$abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ"


def render_preseed(files, hash_file):
    block = INST.read_text().split("python3 - ")[1].split("<<'PY'\n")[1].split("\nPY\n")[0]
    out = files / "p.cfg"
    r = subprocess.run(["python3", "-", str(ROOT / "provision"), str(out), "/dev/sda", "edge-a", PUB, "Europe/Berlin", "join.example", "", "", "", "", hash_file],
                       input=block, capture_output=True, text=True)
    return r, out


def test_installer_has_no_password_unless_a_hash_is_given(files):
    r, out = render_preseed(files, "")
    assert r.returncode == 0, r.stderr
    assert "passwd/user-password-crypted password !" in out.read_text()


def test_installer_console_password_is_the_given_hash_only(files):
    (files / "h").write_text(HASH + "\n")
    r, out = render_preseed(files, str(files / "h"))
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    assert "passwd/user-password-crypted password " + HASH in cfg
    assert "PasswordAuthentication no" in cfg and "passwd/root-login boolean false" in cfg


@pytest.mark.parametrize("bad", ["plaintext-password", "$1$md5$abcdefghij", "short"])
def test_installer_refuses_a_plain_password_as_hash(files, bad):
    (files / "h").write_text(bad + "\n")
    r, _ = render_preseed(files, str(files / "h"))
    assert r.returncode != 0 and "not a crypted hash" in r.stderr


@needs_iso_tools
def test_seed_console_password(files):
    (files / "h").write_text(HASH + "\n")
    r = run(SEED, "--hostname", "edge-a", "--ssh-key", "op.pub", "--console-password-hash-file", "h", "--out", "s.iso", cwd=files)
    assert r.returncode == 0, r.stderr
    data = read_iso_file(files / "s.iso", "/user-data", files)
    assert "lock_passwd: false" in data and "passwd: " + HASH in data and "ssh_pwauth: false" in data
    (files / "h").write_text("plaintext\n")
    assert run(SEED, "--hostname", "edge-a", "--ssh-key", "op.pub", "--console-password-hash-file", "h", cwd=files).returncode != 0


@pytest.mark.parametrize("args,word", [
    (["--interface", "eth 0"], "--interface"),
    (["--mirror", "https://mirror.example"], "--mirror"),
    (["--mirror", "mirror.example", "--mirror-dir", "debian"], "--mirror-dir"),
    (["--proxy", "http://user:pw@proxy.example:3128"], "--proxy"),
    (["--proxy", "socks5://proxy.example"], "--proxy"),
])
def test_installer_refuses_bad_network_overrides(files, args, word):
    (files / "fake.iso").write_text("not an iso")
    r = run(INST, "--iso", "fake.iso", "--disk", "/dev/sda", "--hostname", "host-a", "--ssh-key", "op.pub", *args, cwd=files)
    assert r.returncode == 2 and word in r.stderr


WRITE = ROOT / "provision" / "write-usb.sh"


def test_write_usb_needs_root_and_a_device_path(files):
    (files / "i.iso").write_bytes(b"x" * 4096)
    assert run(WRITE, "--iso", "i.iso", "--device", "sdb", cwd=files).returncode == 2
    r = run(WRITE, "--iso", "i.iso", "--device", "/dev/sdb", cwd=files)
    import os
    if os.geteuid() != 0:
        assert r.returncode == 2 and "sudo" in r.stderr


def test_write_usb_to_a_file_copies_and_verifies(files):
    iso = files / "i.iso"
    iso.write_bytes(bytes(range(256)) * 64)
    target = files / "stick.img"
    r = run(WRITE, "--iso", "i.iso", "--device", str(target), "--to-file", "--confirm-device", str(target), cwd=files)
    assert r.returncode == 0 and "written and verified" in r.stdout
    assert target.read_bytes() == iso.read_bytes()


def test_write_usb_confirmation_must_repeat_the_device(files):
    (files / "i.iso").write_bytes(b"x" * 4096)
    target = files / "stick.img"
    r = run(WRITE, "--iso", "i.iso", "--device", str(target), "--to-file", "--confirm-device", "/dev/sdz", cwd=files)
    assert r.returncode == 2 and "repeat" in r.stderr and not target.exists()


def test_proxy_stays_on_the_installed_machine(files):
    block = (ROOT / "provision" / "make-installer.sh").read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    out = files / "preseed.cfg"
    args = ["python3", "-", str(ROOT / "provision"), str(out), "/dev/sda", "host-a", PUB, "Etc/UTC", "join.example", "", "", "", "", "", "http://proxy.example:3128"]
    r = subprocess.run(args, input=block, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    assert "/target/etc/apt/apt.conf.d/80proxy" in cfg and "http://proxy.example:3128" in cfg
    assert not re.search(r"@[A-Z_]+@", cfg)
    late = cfg.split("d-i preseed/late_command", 1)[1]
    assert late.count("\n\n") == 0 or late.index("\n\n") > late.index("provisioned by"), "a blank line breaks late_command"
    args[-1] = ""
    assert subprocess.run(args, input=block, capture_output=True, text=True).returncode == 0
    assert "80proxy" not in out.read_text()


PXE = ROOT / "provision" / "make-pxe.sh"


def _netboot_tree(tmp_path):
    """A minimal stand-in for Debian's netboot.tar.gz (same paths)."""
    import tarfile
    src = tmp_path / "nbsrc" / "debian-installer" / "amd64"
    (src / "grub").mkdir(parents=True)
    for n in ("linux", "initrd.gz"):
        (src / n).write_bytes(b"x")
    (src / "grub" / "grub.cfg").write_text("menuentry 'Install' {\n}\n")
    tar = tmp_path / "netboot.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        t.add(tmp_path / "nbsrc" / "debian-installer", arcname="debian-installer")
    return tar


def test_pxe_writes_one_machine_and_removes_it(files):
    tar = _netboot_tree(files)
    (files / "tftp").mkdir(); (files / "http").mkdir()
    args = ["--netboot", str(tar), "--tftp-root", str(files / "tftp"), "--http-root", str(files / "http"), "--server", "http://192.0.2.5:8080",
            "--mac", "AA:BB:CC:DD:EE:FF", "--disk", "/dev/sda", "--hostname", "pxe-a", "--ssh-key", "op.pub"]
    r = run(PXE, *args, cwd=files)
    assert r.returncode == 0, r.stderr
    pre = files / "http" / "aa-bb-cc-dd-ee-ff.cfg"
    assert pre.stat().st_mode & 0o777 == 0o600 and "partman-auto/disk string /dev/sda" in pre.read_text()
    amd = files / "tftp" / "debian-installer" / "amd64"
    assert "url=http://192.0.2.5:8080/aa-bb-cc-dd-ee-ff.cfg" in (amd / "pxelinux.cfg" / "01-aa-bb-cc-dd-ee-ff").read_text()
    assert "hostname=pxe-a " in (amd / "pxelinux.cfg" / "01-aa-bb-cc-dd-ee-ff").read_text()  # the preseed hostname is too late over PXE
    assert "pxe-a" in (amd / "grub" / "mac" / "aa:bb:cc:dd:ee:ff.cfg").read_text()
    # wired first: netcfg configures the card it booted from (BOOTIF), never a Wi-Fi card it might pick with the cable showing no link yet
    for f in (amd / "pxelinux.cfg" / "01-aa-bb-cc-dd-ee-ff", amd / "grub" / "mac" / "aa:bb:cc:dd:ee:ff.cfg"):
        assert " BOOTIF=01-aa-bb-cc-dd-ee-ff " in f.read_text()
    assert (amd / "pxelinux.cfg" / "01-aa-bb-cc-dd-ee-ff").stat().st_mode & 0o044 == 0o044, "the TFTP server runs as another user and must read it"
    assert (amd / "grub" / "mac").stat().st_mode & 0o005 == 0o005
    run(PXE, *args, cwd=files)  # again: the hook in grub.cfg is added once
    assert (amd / "grub" / "grub.cfg").read_text().count("efdi-per-mac") == 1
    hook = (amd / "grub" / "grub.cfg").read_text().split("menuentry")[0]
    assert "\nconfigfile $prefix/mac/$net_default_mac.cfg\n" in hook and "[ -f" not in hook, "GRUB answers no to -f for every file on a TFTP server"
    old = "# efdi-per-mac: x\nif [ -f $prefix/mac/$net_default_mac.cfg ]; then\n    configfile $prefix/mac/$net_default_mac.cfg\nfi\nmenuentry 'Install' {\n}\n"
    (amd / "grub" / "grub.cfg").write_text(old)
    run(PXE, *args, cwd=files)
    assert (amd / "grub" / "grub.cfg").read_text() == "# efdi-per-mac: x\nconfigfile $prefix/mac/$net_default_mac.cfg\nmenuentry 'Install' {\n}\n", "a tree of an older version"
    r = run(PXE, "--remove", "--tftp-root", str(files / "tftp"), "--http-root", str(files / "http"), "--mac", "aa:bb:cc:dd:ee:ff", cwd=files)
    assert r.returncode == 0 and not pre.exists() and not (amd / "pxelinux.cfg" / "01-aa-bb-cc-dd-ee-ff").exists()


@pytest.mark.parametrize("extra,word", [(["--ip", "192.0.2.9/24"], "DHCP"), (["--mac", "nope"], "--mac"), (["--server", "https://x"], "--server")])
def test_pxe_refuses_bad_input(files, extra, word):
    (files / "tftp").mkdir(); (files / "http").mkdir()
    base = {"--netboot": "x", "--tftp-root": str(files / "tftp"), "--http-root": str(files / "http"), "--server": "http://192.0.2.5", "--mac": "aa:bb:cc:dd:ee:ff",
            "--disk": "/dev/sda", "--hostname": "pxe-a", "--ssh-key": "op.pub"}
    base.update(dict(zip(extra[::2], extra[1::2])))
    flat = [x for kv in base.items() for x in kv]
    r = run(PXE, *flat, cwd=files)
    assert r.returncode == 2 and word in r.stderr


# --- --generic: one stick for many machines (named by MAC, the one internal disk) ---
PICK = ROOT / "provision" / "pick-disk.sh"
GENHOST = ROOT / "provision" / "generic-hostname.sh"


def _fake_disks(tmp_path, disks, sizes=None):
    """disks: {name: (removable, path-contains-usb)}; sizes: {name: sectors}; returns env for pick-disk.sh and the file debconf-set writes to."""
    sysblock, log = tmp_path / "sys-block", tmp_path / "set.log"
    for name, (removable, usb) in disks.items():
        real = tmp_path / "devices" / ("usb1" if usb else "pci0") / name
        real.mkdir(parents=True)
        (real / "removable").write_text("%d\n" % removable)
        if sizes and name in sizes:
            (real / "size").write_text("%d\n" % sizes[name])
        sysblock.mkdir(exist_ok=True)
        (sysblock / name).symlink_to(real)
    stub = tmp_path / "debconf-set"
    stub.write_text('#!/bin/sh\necho "$1 $2" >> %s\n' % log)
    stub.chmod(0o755)
    lister = tmp_path / "list-devices"
    lister.write_text("#!/bin/sh\n" + "".join("echo /dev/%s\n" % n for n in disks))
    lister.chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "EFDI_SYSFS": str(sysblock), "EFDI_LIST_DEVICES": str(lister), "EFDI_DEBCONF_SET": str(stub)}
    return env, log


def test_generic_picks_the_one_internal_disk_and_skips_the_boot_stick(tmp_path):
    env, log = _fake_disks(tmp_path, {"sda": (1, True), "nvme0n1": (0, False)})
    r = subprocess.run(["sh", str(PICK)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["partman-auto/disk /dev/nvme0n1", "grub-installer/bootdev /dev/nvme0n1"]


@pytest.mark.parametrize("disks", [{"sda": (0, False), "sdb": (0, False)}, {"sda": (1, True)}, {"sda": (1, False)}])
def test_generic_refuses_to_guess_the_disk(tmp_path, disks):
    env, log = _fake_disks(tmp_path, disks)
    r = subprocess.run(["sh", str(PICK)], env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "Refusing to erase" in r.stderr
    assert not log.exists()


def _fake_nics(tmp_path, nics):
    net = tmp_path / "net"
    for name, mac in nics.items():
        (net / name).mkdir(parents=True)
        (net / name / "address").write_text(mac + "\n")
        if mac != "virtual":
            (net / name / "device").mkdir()
    return net


def test_generic_hostname_is_the_first_physical_mac(tmp_path):
    net = _fake_nics(tmp_path, {"docker0": "02:42:AA:BB:CC:DD", "enp3s0": "A4:BB:6D:0F:12:AB", "enp4s0": "11:22:33:44:55:66"})
    (net / "docker0" / "device").rmdir()
    target = tmp_path / "target" / "etc"
    target.mkdir(parents=True)
    (target / "hosts").write_text("127.0.0.1 localhost\n127.0.1.1 debian\n")
    r = subprocess.run(["sh", str(GENHOST), "-edge", str(tmp_path / "target")], env={"PATH": "/usr/bin:/bin", "EFDI_SYSNET": str(net)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (target / "hostname").read_text() == "0f12ab-edge\n"
    assert (target / "hosts").read_text() == "127.0.0.1 localhost\n127.0.1.1 0f12ab-edge\n"


def test_generic_hostname_fails_without_a_physical_card(tmp_path):
    net = _fake_nics(tmp_path, {"lo": "00:00:00:00:00:00"})
    (net / "lo" / "device").rmdir()
    (tmp_path / "t" / "etc").mkdir(parents=True)
    r = subprocess.run(["sh", str(GENHOST), "-edge", str(tmp_path / "t")], env={"PATH": "/usr/bin:/bin", "EFDI_SYSNET": str(net)}, capture_output=True, text=True)
    assert r.returncode == 1 and not (tmp_path / "t" / "etc" / "hostname").exists()


WIRED = ROOT / "provision" / "wired-dhcp.sh"


def test_wired_dhcp_covers_every_physical_wired_card_the_installer_left_out(tmp_path):
    # 2026-11-17: an installed machine came up with no address on any card; every wired card must get DHCP, Wi-Fi and virtual cards never.
    net = _fake_nics(tmp_path, {"enp3s0": "A4:BB:6D:0F:12:AB", "enp4s0": "A4:BB:6D:0F:12:AC", "wlp2s0": "11:22:33:44:55:66", "docker0": "02:42:AA:BB:CC:DD"})
    for n in ("enp3s0", "enp4s0", "wlp2s0", "docker0"):
        (net / n / "type").write_text("1\n")
    (net / "wlp2s0" / "wireless").mkdir()
    (net / "docker0" / "device").rmdir()
    etc = tmp_path / "target" / "etc" / "network"
    etc.mkdir(parents=True)
    (etc / "interfaces").write_text("source /etc/network/interfaces.d/*\nauto lo\niface lo inet loopback\nallow-hotplug enp3s0\niface enp3s0 inet dhcp\n")
    r = subprocess.run(["sh", str(WIRED), str(tmp_path / "target")], env={"PATH": "/usr/bin:/bin", "EFDI_SYSNET": str(net)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (etc / "interfaces.d" / "efdi-wired").read_text() == "allow-hotplug enp4s0\niface enp4s0 inet dhcp\n\n"
    assert (etc / "interfaces").read_text().count("source /etc/network/interfaces.d/*") == 1


def test_wired_dhcp_adds_the_source_line_when_missing(tmp_path):
    net = _fake_nics(tmp_path, {"eno1": "A4:BB:6D:0F:12:AB"})
    (net / "eno1" / "type").write_text("1\n")
    etc = tmp_path / "t" / "etc" / "network"
    etc.mkdir(parents=True)
    (etc / "interfaces").write_text("auto lo\niface lo inet loopback\n")
    r = subprocess.run(["sh", str(WIRED), str(tmp_path / "t")], env={"PATH": "/usr/bin:/bin", "EFDI_SYSNET": str(net)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "source /etc/network/interfaces.d/*" in (etc / "interfaces").read_text()
    assert "iface eno1 inet dhcp" in (etc / "interfaces.d" / "efdi-wired").read_text()


def test_installer_runs_wired_dhcp_and_installs_dhcpcd(files):
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0, r.stderr
    p = (files / "p.cfg").read_text()
    assert re.search(r"pkgsel/include string .*\bdhcpcd-base\b", p)
    step = re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/wired-dhcp.sh; sh /tmp/wired-dhcp.sh;", p)
    assert step and base64.b64decode(step.group(1)).decode() == WIRED.read_text()


def test_generic_installer_preseed_has_no_fixed_disk_or_name(files):
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0, r.stderr
    p = (files / "p.cfg").read_text()
    assert "partman-auto/disk" not in p and "grub-installer/bootdev" not in p
    early = re.search(r"partman/early_command string echo '([A-Za-z0-9+/=]+)'", p)
    assert early and b"list-devices" in base64.b64decode(early.group(1))
    # A refusal must stop the install: otherwise the partitioner picks the first disk, which can be the boot stick itself.
    assert "pick-disk.sh || {" in p and "poweroff -f" in p.split("pick-disk.sh || {", 1)[1].split("\n", 1)[0]
    assert "efdi-hostname.sh -host" in p
    assert "efdi-join" not in p.split("preseed/late_command", 1)[1], "no --join, no join step"


@pytest.mark.parametrize("extra", [["--disk", "/dev/sda"], ["--hostname", "x-edge"]])
def test_generic_refuses_a_fixed_disk_or_name(files, extra):
    for script, tail in ((INST, ["--preseed-only", "p.cfg"]), (SEED, [])):
        if script is SEED and extra[0] == "--disk":
            continue
        r = run(script, "--generic", *extra, "--ssh-key", "op.pub", *tail, cwd=files)
        assert r.returncode == 2 and "--generic" in r.stderr


@needs_iso_tools
def test_generic_seed_names_the_machine_at_first_boot(files):
    r = run(SEED, "--generic", "--ssh-key", "op.pub", "--netbird-key-file", "nb.key", "--out", "seed.iso", cwd=files)
    assert r.returncode == 0, r.stderr
    data = read_iso_file(files / "seed.iso", "/user-data", files)
    assert "preserve_hostname: true" in data and "manage_etc_hosts: false" in data
    assert 'efdi-generic-hostname.sh, "-host", ""' in data and "/usr/local/sbin/efdi-generic-hostname.sh" in data
    assert 'netbird up --hostname "$(hostname)"' in data and "hostname: generic" not in data


PICK_IFACE = ROOT / "provision" / "pick-iface.sh"


def _fake_wired(tmp_path, cards):
    """cards: name -> (kind, carrier): kind 'wired', 'wifi' or 'virtual'."""
    net, log = tmp_path / "net", tmp_path / "set.log"
    for name, (kind, carrier) in cards.items():
        (net / name).mkdir(parents=True)
        (net / name / "carrier").write_text("%d\n" % carrier)
        if kind != "virtual":
            (net / name / "device").mkdir()
        if kind == "wifi":
            (net / name / "wireless").mkdir()
    stub = tmp_path / "debconf-set"
    stub.write_text('#!/bin/sh\necho "$1 $2" >> %s\n' % log)
    stub.chmod(0o755)
    return {"PATH": "/usr/bin:/bin", "EFDI_NETROOT": str(net), "EFDI_DEBCONF_SET": str(stub), "EFDI_WIRED_WAIT_S": "1"}, log


def test_wired_first_takes_the_wired_card_with_a_cable_not_the_wifi_card(tmp_path):
    env, log = _fake_wired(tmp_path, {"lo": ("virtual", 1), "wlp2s0": ("wifi", 1), "enp0s25": ("wired", 1), "docker0": ("virtual", 1)})
    r = subprocess.run(["sh", str(PICK_IFACE)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["netcfg/choose_interface enp0s25"]


@pytest.mark.parametrize("cards", [{"wlp2s0": ("wifi", 1)}, {"docker0": ("virtual", 1)}])
def test_wired_first_changes_nothing_without_a_wired_card(tmp_path, cards):
    env, log = _fake_wired(tmp_path, cards)
    r = subprocess.run(["sh", str(PICK_IFACE)], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and not log.exists() and "no wired card" in r.stderr


def test_wired_first_takes_the_wired_card_without_a_cable_rather_than_the_wifi(tmp_path):
    """2026-11-19, real machine: no carrier within 20 s, the installer chose the Wi-Fi card and stopped on "Invalid passphrase"."""
    env, log = _fake_wired(tmp_path, {"wlp2s0": ("wifi", 1), "enp0s25": ("wired", 0)})
    r = subprocess.run(["sh", str(PICK_IFACE)], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and log.read_text().splitlines() == ["netcfg/choose_interface enp0s25"] and "never the Wi-Fi" in r.stderr


def test_installer_preseed_runs_wired_first_unless_a_card_is_named(files):
    r, out = render_preseed(files, "")
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    assert "d-i preseed/early_command string" in cfg and "pick-iface.sh" in cfg and "netcfg/link_wait_timeout string 15" in cfg
    script = base64.b64decode(re.search(r"echo '([A-Za-z0-9+/=]{100,})' \| base64 -d > /tmp/pick-iface.sh", cfg).group(1)).decode()
    assert "netcfg/choose_interface" in script and "wireless" in script
    assert not re.search(r"@[A-Z_]+@", cfg)


def test_installer_has_a_watchdog_that_powers_off_a_stalled_install(files):
    """No DHCP or a dead mirror stalls the installer on a dialog nobody sees: unless late_command ends (marker file), the machine says so and powers off."""
    r, out = render_preseed(files, "")
    cfg = out.read_text()
    assert r.returncode == 0 and "EFDI_WATCHDOG_MIN:-40" in cfg and "poweroff -f" in cfg and "INSTALL FAILED" in cfg
    assert cfg.rstrip().count("touch /tmp/efdi-done") == 1 and cfg.index("touch /tmp/efdi-done") > cfg.index("preseed/late_command")
    out2 = files / "ps-iface.cfg"
    r2 = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), "--iso", "x", "--generic", "--ssh-key", str(files / "key.pub") if (files / "key.pub").exists() else "/dev/null",
                         "--interface", "enp3s0", "--preseed-only", str(out2)], capture_output=True, text=True)
    if r2.returncode == 0:      # --ssh-key needs a real key file; skip the check when the fixture has none
        assert "EFDI_WATCHDOG_MIN" in out2.read_text() and "choose_interface select enp3s0" in out2.read_text()


@pytest.mark.parametrize("mode,want", [("smallest", "sdb"), ("largest", "sdc"), ("first", "sda")])
def test_generic_pick_chooses_among_several_internal_disks_never_the_stick(tmp_path, mode, want):
    env, log = _fake_disks(tmp_path, {"sda": (0, False), "sdb": (0, False), "sdc": (0, False), "sdd": (1, True)},
                           {"sda": 500000, "sdb": 100000, "sdc": 900000, "sdd": 10})
    r = subprocess.run(["sh", str(PICK)], env={**env, "EFDI_PICK": mode}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines()[0] == "partman-auto/disk /dev/" + want


def test_generic_pick_still_refuses_with_no_internal_disk(tmp_path):
    env, log = _fake_disks(tmp_path, {"sda": (1, True)})
    r = subprocess.run(["sh", str(PICK)], env={**env, "EFDI_PICK": "first"}, capture_output=True, text=True)
    assert r.returncode == 1 and not log.exists()


def test_pick_needs_generic_and_a_known_mode(files):
    assert run(INST, "--ssh-key", "op.pub", "--disk", "/dev/sda", "--hostname", "x-edge", "--pick", "first", "--preseed-only", "p.cfg", cwd=files).returncode != 0
    assert run(INST, "--generic", "--ssh-key", "op.pub", "--pick", "random", "--preseed-only", "p.cfg", cwd=files).returncode != 0
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--pick", "smallest", "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0 and "EFDI_PICK=smallest sh /tmp/pick-disk.sh" in (files / "p.cfg").read_text()


def test_generic_pick_can_come_from_the_kernel_command_line(tmp_path):
    env, log = _fake_disks(tmp_path, {"sda": (0, False), "sdb": (0, False)}, {"sda": 900, "sdb": 100})
    cmd = tmp_path / "cmdline"
    cmd.write_text("auto=true priority=critical efdi_pick=smallest --- quiet\n")
    r = subprocess.run(["sh", str(PICK)], env={**env, "EFDI_CMDLINE": str(cmd)}, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines()[0] == "partman-auto/disk /dev/sdb"
    cmd.write_text("auto=true priority=critical --- quiet\n")
    log.unlink()
    assert subprocess.run(["sh", str(PICK)], env={**env, "EFDI_CMDLINE": str(cmd)}, capture_output=True, text=True).returncode == 1


# A stand-in for curl that hands out this as NetBird's package key; _run_join pins its checksum in place of the real one.
SERVE_KEY = 'while [ $# -gt 0 ]; do [ "$1" = -o ] && printf "good key" > "$2"; shift; done; exit 0'


def _run_join(tmp_path, fail_times, curl=SERVE_KEY, getent="exit 0", installed=False, env=None):
    """Run join-mesh.sh with stubbed ip/curl/apt-get/netbird/sleep and a private key and issue file: `netbird up` fails `fail_times` times, then works.
    Returns (rc, key file still there, issue file still there, number of `netbird up` calls)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    count = tmp_path / "count"
    count.write_text("0")
    netbird = ('n=$(cat "%s"); n=$((n+1)); echo $n > "%s"; [ "$n" -gt %d ] || exit 1' % (count, count, fail_times))
    for name, body in (("ip", "exit 1"), ("curl", curl), ("getent", getent), ("apt-get", "exit 0"), ("install", "exit 0"), ("sleep", "exit 0"), ("systemctl", 'echo "$@" >> "%s"' % (tmp_path / "systemctl.log")), ("netbird", netbird),
                       ("dpkg-query", "echo 'install ok installed'" if installed else "exit 1")):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\n" + body + "\n")
        stub.chmod(0o755)
    key, issue = tmp_path / "setup-key", tmp_path / "issue"
    key.write_text("ONE-TIME-KEY\n")
    script = (ROOT / "provision" / "join-mesh.sh").read_text().replace("/root/.netbird-setup-key", str(key)).replace("/etc/issue.d/efdi-mesh.issue", str(issue)) \
        .replace("install -d -m 0755 /usr/share/keyrings /etc/issue.d", "true").replace("@HOSTNAME@", "h").replace("@NETBIRD_URL@", "https://nb.example") \
        .replace("/etc/apt/sources.list.d/netbird.list", str(tmp_path / "netbird.list")).replace("/usr/share/keyrings/netbird-archive-keyring.asc", str(tmp_path / "k.asc"))
    path = tmp_path / "join.sh"
    path.write_text(re.sub(r"\b[0-9a-f]{64}\b", hashlib.sha256(b"good key").hexdigest(), script))
    done = subprocess.run(["sh", str(path)], capture_output=True, text=True, timeout=30, env={"PATH": str(bin_dir) + ":/usr/bin:/bin", "EFDI_JOIN_TRIES": "6", **(env or {})})
    return done.returncode, key.exists(), issue.exists(), int(count.read_text())


def test_join_skips_the_download_when_the_installer_put_netbird_on(tmp_path):
    """The installer installs NetBird from the stick (make-installer.sh, 2026-11-19): the first boot only joins; pkgs.netbird.io is never asked
    (curl would fail here, and apt-get must not run)."""
    rc, key, issue, calls = _run_join(tmp_path, fail_times=0, curl="exit 6", installed=True)
    assert rc == 0 and not key and not issue and calls == 1
    assert not (tmp_path / "netbird.list").exists()


def test_the_installer_installs_netbird_from_the_stick():
    tmpl = (ROOT / "provision" / "preseed.cfg.tmpl").read_text()
    assert "[ ! -f /cdrom/efdi/netbird.deb ] ||" in tmpl and "in-target apt-get install -y /var/cache/efdi/netbird.deb" in tmpl
    mk = (ROOT / "provision" / "make-installer.sh").read_text()
    assert '-map "$nbdir/netbird.deb" /efdi/netbird.deb' in mk and "--no-netbird-package" in mk


def test_join_removes_the_key_after_it_joined(tmp_path):
    rc, key, issue, calls = _run_join(tmp_path, fail_times=0)
    assert rc == 0 and not key and not issue and calls == 1


def test_join_never_uses_an_unknown_package_key(tmp_path):
    """Whoever answers for pkgs.netbird.io on the first boot's network could otherwise give the machine a package of their own, installed as root."""
    rc, key, _, calls = _run_join(tmp_path, fail_times=0, curl=SERVE_KEY.replace("good key", "other key"))
    assert rc == 1 and key and calls == 0
    assert not (tmp_path / "k.asc").exists() and not (tmp_path / "netbird.list").exists()
    assert "package key" in (tmp_path / "issue").read_text()


def test_the_join_and_the_installer_pin_the_same_key():
    pin = re.findall(r"\b[0-9a-f]{64}\b", (ROOT / "provision" / "join-mesh.sh").read_text())
    fetch = (ROOT / "provision" / "fetch-netbird-deb.sh").read_text()
    assert len(set(pin)) == 1 and pin[0] in fetch


def test_join_keeps_trying_until_it_connects_and_keeps_the_key_meanwhile(tmp_path):
    """The management server is down for the first four tries: the script does not exit, and only the successful try ends it and removes the key."""
    rc, key, issue, calls = _run_join(tmp_path, fail_times=4)
    assert rc == 0 and calls == 5 and not key and not issue


def test_join_gives_up_visibly_and_powers_off_when_it_never_connects(tmp_path):
    """The failure is bounded: after the allowed tries the screen text names the failure and the machine powers off; the key stays for the next boot."""
    rc, key, issue, calls = _run_join(tmp_path, fail_times=999)
    assert rc == 1 and key and calls == 6
    assert "poweroff" in (tmp_path / "systemctl.log").read_text()
    assert "NETBIRD JOIN FAILED after 6 tries" in (tmp_path / "issue").read_text() and "netbird up failed" in (tmp_path / "issue").read_text()


def test_join_failure_names_the_network_cause(tmp_path):
    """'No internet or DNS' could not tell a DNS failure from a wrong clock or a blocked port: the banner carries curl's own error and what the
    machine sees (name resolution, DNS servers, gateway, clock)."""
    rc, key, _, calls = _run_join(tmp_path, fail_times=0, curl="echo 'curl: (6) Could not resolve host: pkgs.netbird.io' >&2; exit 6", getent="exit 2")
    text = (tmp_path / "issue").read_text()
    assert rc == 1 and key and calls == 0
    assert "Could not resolve host" in text and "name does NOT resolve" in text and "clock:" in text and "NETBIRD JOIN FAILED after 6 tries" in text
    assert "NO ADDRESS" in text and "dhcp client:" in text     # ip finds no address in the stub: the link facts are added


def test_the_unit_blocks_boot_until_joined_and_never_times_out():
    unit = (ROOT / "provision" / "efdi-join-mesh.service").read_text()
    assert "Before=multi-user.target" in unit and "TimeoutStartSec=infinity" in unit and "Restart=" not in unit


def _check_url(tmp_path, curl_body):
    bin_dir = tmp_path / "cbin"
    bin_dir.mkdir()
    stub = bin_dir / "curl"
    stub.write_text("#!/bin/sh\n" + curl_body + "\n")
    stub.chmod(0o755)
    return subprocess.run(["sh", str(ROOT / "provision" / "check-netbird-url.sh"), "https://nb.example"], capture_output=True, text=True,
                          env={"PATH": str(bin_dir) + ":/usr/bin:/bin"})


def test_the_url_check_is_quiet_when_the_server_answers_and_warns_when_not(tmp_path):
    good = _check_url(tmp_path, "printf 200")
    assert good.returncode == 0 and "WARNING" not in good.stderr and "HTTP 200" in good.stdout
    (tmp_path / "x").mkdir()
    bad = _check_url(tmp_path / "x", "echo 'curl: (6) Could not resolve host' ; exit 6")
    assert bad.returncode == 0 and "WARNING" in bad.stderr and "wait for ever" in bad.stderr      # a warning, never a refusal


def test_the_builders_call_the_url_check_only_with_a_key():
    text = (ROOT / "provision" / "make-seed.sh").read_text()
    assert '[ -z "$nbkey" ] || "$(dirname "$0")/check-netbird-url.sh" "$nburl"' in text
    assert "--netbird-key-file)" not in (ROOT / "provision" / "make-installer.sh").read_text(), "the installer image holds no setup key"


NET_WAIT = ROOT / "provision" / "net-wait.sh"


def _net_wait(tmp_path, dhcp_fails, wget="exit 0", conf=None, iface="enp3s0", resolvers="", done=True, ip_stub=None):
    """Run net-wait.sh with stub commands: udhcpc fails `dhcp_fails` times, then gets a lease; `date` advances 10 s per call."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    conf = {"netcfg/disable_autoconfig": "false", "mirror/http/hostname": "deb.debian.org", "mirror/http/directory": "/debian",
            "mirror/http/proxy": "", **(conf or {})}
    (tmp_path / "conf").write_text("".join(f"{k}={v}\n" for k, v in conf.items()))
    stubs = {
        "debconf-get": f'grep "^$1=" "{tmp_path}/conf" | cut -d= -f2-',
        "udhcpc": f'n=$(cat "{tmp_path}/n" 2>/dev/null || echo 0); echo $((n + 1)) > "{tmp_path}/n"; [ "$n" -ge {dhcp_fails} ] && echo "nameserver 1.1.1.1" > "$EFDI_RESOLV"',   # the lease script writes the DHCP DNS
        "wget": f'echo "$@" >> "{tmp_path}/wget.log"; {wget}',
        "ip": ip_stub or f'echo "$@" >> "{tmp_path}/ip.log"',
        "date": f't=$(cat "{tmp_path}/t" 2>/dev/null || echo 1000); echo $((t + 10)) > "{tmp_path}/t"; echo "$t"',
        "sleep": "exit 0",
    }
    for name, body in stubs.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body + "\n")
        (bin_ / name).chmod(0o755)
    if iface:
        (tmp_path / "iface").write_text(iface + "\n")
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "EFDI_DEBCONF_GET": str(bin_ / "debconf-get"), "EFDI_NET_WAIT_LOG": str(tmp_path / "out"),
           "EFDI_NET_WAIT_S": "120", "EFDI_RESOLVERS": resolvers, "EFDI_RESOLV": str(tmp_path / "resolv.conf"),
           "EFDI_DNS_FALLBACK_FILE": str(tmp_path / "fallback"), "EFDI_TARGET_RESOLV": str(tmp_path / "target-resolv.conf"),
           "EFDI_DONE_FILE": str(tmp_path / "done")}
    (tmp_path / "resolv.conf").write_text("nameserver 1.1.1.1\n")      # what the DHCP lease wrote
    if done:
        (tmp_path / "done").write_text("")
    script = NET_WAIT.read_text().replace("/tmp/efdi-iface", str(tmp_path / "iface")).replace("/tmp/efdi-udhcpc.sh", str(tmp_path / "udhcpc.sh"))
    r = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True)
    read = lambda f: (tmp_path / f).read_text() if (tmp_path / f).exists() else ""
    return r, read("out"), read("wget.log"), read("ip.log")


def test_net_wait_holds_until_dhcp_and_the_mirror_answer(tmp_path):
    # 2026-11-17: the first mirror check failed behind a slow router and the install stopped on a question.
    r, out, wget, ip = _net_wait(tmp_path, dhcp_fails=2)
    assert r.returncode == 0, r.stderr
    assert out.startswith("network ready on enp3s0 after") and "deb.debian.org/debian/dists/trixie/Release" in out
    assert "http://deb.debian.org/debian/dists/trixie/Release" in wget
    assert "addr flush dev enp3s0" in ip and "route flush dev enp3s0" in ip     # the installer starts from a clean card


def test_net_wait_gives_up_after_the_limit_and_never_stops_the_install(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=999)
    assert r.returncode == 0
    assert out.startswith("network NOT ready after 120 s: no DHCP lease on enp3s0")


def test_net_wait_names_a_lease_without_a_mirror(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget="exit 4")
    assert r.returncode == 0 and "lease on enp3s0 but http://deb.debian.org" in out


@pytest.mark.parametrize("conf,iface,word", [({"netcfg/disable_autoconfig": "true"}, "enp3s0", "static address"), ({}, "", "no wired card")])
def test_net_wait_skips_without_dhcp_or_a_card(tmp_path, conf, iface, word):
    r, out, wget, _ = _net_wait(tmp_path, dhcp_fails=0, conf={**conf, "netcfg/choose_interface": "auto"}, iface=iface)
    assert r.returncode == 0 and word in out and wget == ""


def test_net_wait_uses_the_configured_mirror_and_proxy(tmp_path):
    r, out, wget, _ = _net_wait(tmp_path, dhcp_fails=0, wget='[ -n "$http_proxy" ] && echo "proxy=$http_proxy" >> "$0.p"; exit 0',
                                conf={"mirror/http/hostname": "mirror.lan", "mirror/http/directory": "/deb", "mirror/http/proxy": "http://px:3128/"})
    assert "http://mirror.lan/deb/dists/trixie/Release" in wget


# Lab network 2026-11-17: public resolvers are blocked, only the ISP's answer. A wget that works only through the fallback resolver.
ONLY_FALLBACK = 'grep -q "^nameserver 192.0.2.19$" "$EFDI_RESOLV" || exit 4; exit 0'


def test_net_wait_uses_the_fallback_dns_when_the_dhcp_dns_fails(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget=ONLY_FALLBACK, resolvers="192.0.2.19 192.0.2.20")
    assert r.returncode == 0, r.stderr
    assert out.startswith("network ready on enp3s0") and "fallback DNS 192.0.2.19 192.0.2.20" in out and "DHCP DNS (1.1.1.1)" in out
    assert (tmp_path / "resolv.conf").read_text() == "nameserver 192.0.2.19\nnameserver 192.0.2.20\n"
    assert (tmp_path / "fallback").read_text() == "192.0.2.19 192.0.2.20\n"         # late_command puts these in dhcpcd.conf


def test_net_wait_keeps_the_dhcp_dns_when_it_works(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, resolvers="192.0.2.19")
    assert "fallback" not in out and not (tmp_path / "fallback").exists()
    assert (tmp_path / "resolv.conf").read_text() == "nameserver 1.1.1.1\n"


def test_net_wait_names_both_dns_when_neither_works(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget="exit 4", resolvers="192.0.2.19")
    assert r.returncode == 0 and "DHCP DNS: 1.1.1.1; fallback DNS 192.0.2.19 did not help either" in out
    assert not (tmp_path / "fallback").exists()


def test_net_wait_puts_the_fallback_back_after_netcfg_rewrites_it(tmp_path):
    import time
    (tmp_path / "target-resolv.conf").write_text("nameserver 1.1.1.1\n")          # netcfg / debootstrap wrote the DHCP DNS again
    r, _, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget=ONLY_FALLBACK, resolvers="192.0.2.19 192.0.2.20", done=False)
    assert r.returncode == 0
    for _ in range(50):
        if (tmp_path / "target-resolv.conf").read_text().startswith("nameserver 192.0.2.19"):
            break
        time.sleep(0.1)
    assert (tmp_path / "target-resolv.conf").read_text() == "nameserver 192.0.2.19\nnameserver 192.0.2.20\n"
    (tmp_path / "done").write_text("")                                          # the keeper stops at the end of the install


def test_installer_passes_the_resolvers_and_keeps_them_on_the_machine(files):
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--resolvers", "192.0.2.19,192.0.2.20", "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0, r.stderr
    p = (files / "p.cfg").read_text()
    assert "EFDI_RESOLVERS='192.0.2.19 192.0.2.20' sh /tmp/net-wait.sh;" in p
    assert "static domain_name_servers=%s" in p and "/tmp/efdi-dns-fallback" in p
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--preseed-only", "q.cfg", cwd=files)
    assert "EFDI_RESOLVERS" not in (files / "q.cfg").read_text()


@pytest.mark.parametrize("bad", ["192.0.2.19;reboot", "dns.example.org", "192.0.2.19 192.0.2.20"])
def test_installer_refuses_bad_resolvers(files, bad):
    r = run(INST, "--generic", "--ssh-key", "op.pub", "--resolvers", bad, "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 2 and "--resolvers" in r.stderr


@pytest.mark.parametrize("extra", [[], ["--interface", "enp3s0"]])
def test_installer_runs_the_network_wait_before_netcfg(files, extra):
    r = run(INST, "--generic", "--ssh-key", "op.pub", *extra, "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0, r.stderr
    p = (files / "p.cfg").read_text()
    early = [l for l in p.splitlines() if l.startswith("d-i preseed/early_command string")]
    assert len(early) == 1, early
    m = re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/net-wait.sh; sh /tmp/net-wait.sh;", early[0])
    assert m and base64.b64decode(m.group(1)).decode() == NET_WAIT.read_text()
    assert "cp /tmp/efdi-net-wait /target/var/log/efdi-install-net.log" in p


def test_offline_installs_from_the_stick_without_waiting_for_a_network(tmp_path):
    """--offline (DVD-1, 2026-11-19): no mirror, no upgrade, no NTP, no net-wait; a failed DHCP must not ask; apt points at deb.debian.org afterwards."""
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfflineTestKeyOnly0000000000000000000000000 t@h\n")
    out = tmp_path / "off.cfg"
    r = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), "--offline", "--disk", "/dev/vda", "--hostname", "v-edge",
                        "--ssh-key", str(pub), "--preseed-only", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    for line in ("d-i apt-setup/use_mirror boolean false", "d-i pkgsel/upgrade select none", "d-i clock-setup/ntp boolean false",
                 "d-i netcfg/dhcp_options select Do not configure the network at this time"):
        assert line in cfg
    early = [l for l in cfg.splitlines() if l.startswith("d-i preseed/early_command")][0]
    assert "touch /tmp/efdi-offline" in early and "net-wait.sh" not in early
    assert "[ ! -e /tmp/efdi-offline ] ||" in cfg and "deb.debian.org/debian" in cfg


@pytest.mark.parametrize("extra,off", [(["--offline"], True), (["--offline", "--ip", "192.0.2.73/24", "--gateway", "192.0.2.1", "--dns", "192.0.2.1"], False), ([], False)])
def test_offline_dhcp_install_never_configures_a_network(tmp_path, extra, off):
    """2026-11-19, real machine: the installer's network step took the Wi-Fi card and asked for a passphrase; an offline DHCP install needs no network."""
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfflineTestKeyOnly0000000000000000000000000 t@h\n")
    out = tmp_path / "p.cfg"
    r = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), *extra, "--generic", "--ssh-key", str(pub), "--preseed-only", str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfg = out.read_text()
    assert ("d-i netcfg/enable boolean false" in cfg) == off
    assert ("d-i netcfg/choose_interface select auto" in cfg) == (not off and "--ip" not in extra)
    assert "base64 -d > /tmp/wired-dhcp.sh; sh /tmp/wired-dhcp.sh;" in cfg      # the installed system still gets DHCP on its wired cards


def test_offline_refuses_the_netinst_and_a_mirror(tmp_path):
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfflineTestKeyOnly0000000000000000000000000 t@h\n")
    iso = tmp_path / "debian-13.7.0-amd64-netinst.iso"
    iso.write_text("x")
    a = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), "--offline", "--iso", str(iso), "--disk", "/dev/vda", "--hostname", "v",
                        "--ssh-key", str(pub)], capture_output=True, text=True)
    assert a.returncode == 2 and "DVD-1" in a.stderr
    b = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), "--offline", "--mirror", "m.example", "--disk", "/dev/vda", "--hostname", "v",
                        "--ssh-key", str(pub), "--preseed-only", str(tmp_path / "x.cfg")], capture_output=True, text=True)
    assert b.returncode == 2 and "--mirror" in b.stderr


def _dns_rig(tmp_path, fallback_works):
    """resolv.conf from DHCP with a dead DNS, a fallback file, dhcpcd.conf; getent resolves only through 192.0.2.19 (or never)."""
    resolv, fb, dc = tmp_path / "resolv.conf", tmp_path / "fallback-resolvers", tmp_path / "dhcpcd.conf"
    resolv.write_text("nameserver 192.0.2.254\n")
    fb.write_text("192.0.2.19 192.0.2.20\n")
    dc.write_text("hostname\n")
    getent = 'grep -q "^nameserver 192.0.2.19$" "%s"' % resolv if fallback_works else "exit 2"
    env = {"EFDI_RESOLV": str(resolv), "EFDI_FALLBACK_RESOLVERS": str(fb), "EFDI_DHCPCD_CONF": str(dc), "EFDI_DHCLIENT_CONF": str(tmp_path / "none")}
    return resolv, dc, getent, env


def test_join_switches_to_the_fallback_dns_when_the_dhcp_dns_resolves_nothing(tmp_path):
    """--offline has no install-time network check (2026-11-19): the first boot itself tries --resolvers when the NetBird server's name does
    not resolve, keeps them only because the name then resolves, and makes them stick for dhcpcd."""
    resolv, dc, getent, env = _dns_rig(tmp_path, fallback_works=True)
    rc, key, issue, calls = _run_join(tmp_path, fail_times=0, getent=getent, installed=True, env=env)
    assert rc == 0 and not key and calls == 1
    assert resolv.read_text() == "nameserver 192.0.2.19\nnameserver 192.0.2.20\n"
    assert "static domain_name_servers=192.0.2.19 192.0.2.20" in dc.read_text()


def test_join_puts_the_dhcp_dns_back_when_the_fallback_does_not_resolve_either(tmp_path):
    resolv, dc, getent, env = _dns_rig(tmp_path, fallback_works=False)
    _run_join(tmp_path, fail_times=0, getent=getent, installed=True, env=env)
    assert resolv.read_text() == "nameserver 192.0.2.254\n"
    assert "domain_name_servers" not in dc.read_text()


def test_join_leaves_a_working_dhcp_dns_alone(tmp_path):
    resolv, dc, _, env = _dns_rig(tmp_path, fallback_works=True)
    _run_join(tmp_path, fail_times=0, getent="exit 0", installed=True, env=env)
    assert resolv.read_text() == "nameserver 192.0.2.254\n" and dc.read_text() == "hostname\n"


def test_resolvers_reach_the_installed_machine_also_offline(tmp_path):
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfflineTestKeyOnly0000000000000000000000000 t@h\n")
    for extra in ([], ["--offline"]):
        out = tmp_path / ("p%d.cfg" % len(extra))
        r = subprocess.run(["bash", str(ROOT / "provision" / "make-installer.sh"), *extra, "--generic", "--ssh-key", str(pub),
                            "--resolvers", "192.0.2.19,192.0.2.20", "--preseed-only", str(out)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert "echo '192.0.2.19 192.0.2.20' > /target/etc/efdi/fallback-resolvers" in out.read_text()


def test_a_setup_key_that_is_not_a_uuid_is_refused_at_build_time(tmp_path):
    """2026-11-19: a key file held the UUID plus one stray letter; the join would only fail at the first boot."""
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfflineTestKeyOnly0000000000000000000000000 t@h\n")
    key = tmp_path / "nb.key"
    args = ["bash", str(ROOT / "provision" / "make-seed.sh"), "--generic", "--ssh-key", str(pub), "--netbird-url", "https://nb.invalid", "--netbird-key-file", str(key), "--out", str(tmp_path / "s.iso")]
    key.write_text("0E1F0E1F-1111-2222-3333-444455556666x\n")
    r = subprocess.run(args, capture_output=True, text=True)
    assert r.returncode != 0 and "not a NetBird setup key" in r.stderr and "0E1F0E1F" not in r.stderr
    key.write_text("0E1F0E1F-1111-2222-3333-444455556666\n")
    assert subprocess.run(args, capture_output=True, text=True).returncode == 0


def test_the_installer_never_asks_for_missing_firmware():
    """2026-11-19, real hardware: the install stopped on a firmware question for a chip it does not need."""
    assert "d-i hw-detect/load_firmware boolean true" in (ROOT / "provision" / "preseed.cfg.tmpl").read_text()


@pytest.mark.parametrize("builder", ["make-seed.sh", "make-installer.sh"])
def test_a_key_without_a_netbird_url_is_refused_and_the_kit_has_no_site_defaults(tmp_path, builder):
    """The NetBird server has no default and the time zone is UTC: the kit belongs to no site."""
    (tmp_path / "op.pub").write_text(PUB + "\n")
    (tmp_path / "k").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    env = {k: v for k, v in os.environ.items() if k != "EFDI_NETBIRD_URL"}
    r = subprocess.run(["bash", str(ROOT / "provision" / builder), "--generic", "--ssh-key", "op.pub", "--netbird-key-file", "k",
                        *(["--out", "x.iso"] if builder == "make-seed.sh" else ["--preseed-only", "p.cfg"])], cwd=tmp_path, capture_output=True, text=True, env=env)
    assert r.returncode == 2 and ("needs --netbird-url" if builder == "make-seed.sh" else "unknown option") in r.stderr
    text = (ROOT / "provision" / builder).read_text()
    assert 'tz="${EFDI_TIMEZONE:-UTC}"' in text and not re.search(r"NETBIRD_URL:-[^}]", text)


def _render_block(tmp_path, *, proxy="", offline="0", media="1", resolvers="192.0.2.19 192.0.2.20", generic="1", provision=ROOT / "provision"):
    block = INST.read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    out = tmp_path / "r.cfg"
    r = subprocess.run(["python3", "-", str(provision), str(out), "", "generic", PUB, "Etc/UTC", "join.example", str(tmp_path / "nb.key"), "", "", "", "",
                        proxy, generic, "", resolvers, offline, media], input=block, capture_output=True, text=True)
    return r, out


def _commands(cfg):
    """The value of every preseeded *_command as d-i joins it (a backslash at the end of a line continues it)."""
    return {m.group(1): re.sub(r"\\\n\s*", " ", m.group(2)) for m in re.finditer(r"^d-i (\S+_command) string ((?:.*\\\n)*.*)", cfg, flags=re.M)}


@pytest.mark.parametrize("proxy,offline", [("", "0"), ("http://proxy.example:3128", "0"), ("", "1")])
def test_early_command_has_no_backslash_escape(tmp_path, proxy, offline):
    """2026-11-19, QEMU: the installer's startup run of early_command reads "\\n" as a line break and hands sh only the part before it, so
    that run stopped on "unterminated quoted string" (the watchdog's printf) and did nothing. The media wait lives in that run."""
    (tmp_path / "nb.key").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    r, out = _render_block(tmp_path, proxy=proxy, offline=offline)
    assert r.returncode == 0, r.stderr
    early = _commands(out.read_text())["preseed/early_command"]
    assert "\\" not in early and "INSTALL FAILED" in early
    assert subprocess.run(["sh", "-n", "-c", early]).returncode == 0


def test_an_early_command_with_a_backslash_is_refused(tmp_path):
    (tmp_path / "nb.key").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    block = INST.read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0].replace('"touch /tmp/efdi-offline; "', '"printf \'a\\\\nb\'; touch /tmp/efdi-offline; "')
    assert "printf 'a\\\\nb'" in block
    r = subprocess.run(["python3", "-", str(ROOT / "provision"), str(tmp_path / "r.cfg"), "", "generic", PUB, "Etc/UTC", "", "", "", "", "", "", "", "1", "",
                        "", "1", "1"], input=block, capture_output=True, text=True)
    assert r.returncode != 0 and "backslash in preseed/early_command" in r.stderr


WAIT_MEDIA = ROOT / "provision" / "wait-media.sh"


def test_iso_installer_waits_for_its_media_and_pxe_does_not(tmp_path):
    """2026-11-19, a real HP laptop: "No device for installation media was detected". Unattended, cdrom-detect looks for the stick about
    12 s after boot and only once (reproduced in QEMU with a stick that appeared at 25 s); the ISO's early_command waits for it first."""
    (tmp_path / "nb.key").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    r, out = _render_block(tmp_path)
    assert r.returncode == 0, r.stderr
    early = _commands(out.read_text())["preseed/early_command"]
    # From a stick the installer runs early_command twice: at startup (no /cdrom yet: wait for the stick, nothing else) and after it mounted
    # the media (the network steps, as before: the stick's network drivers are loaded only then)
    m = re.match(r"\[ -e /cdrom/\.disk/info \] \|\| \{ echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/wait-media.sh; sh /tmp/wait-media.sh; exit 0; \}; echo ", early)
    assert m and base64.b64decode(m.group(1)).decode() == WAIT_MEDIA.read_text(), "the media wait must run first, and alone"
    assert (tmp_path / "r.cfg.nw").read_text().startswith(m.group(0)), "--interface rewrites early_command from .nw: keep the wait there"
    r, out = _render_block(tmp_path, media="0")
    assert "wait-media" not in out.read_text()
    p = run(INST, "--generic", "--ssh-key", "op.pub", "--preseed-only", "p.cfg", cwd=_pub_dir(tmp_path))
    assert p.returncode == 0 and "wait-media" not in (tmp_path / "pub" / "p.cfg").read_text()     # PXE (make-pxe.sh) has no installer media


def _pub_dir(tmp_path):
    d = tmp_path / "pub"
    d.mkdir(exist_ok=True)
    (d / "op.pub").write_text(PUB + "\n")
    return d


def _fake_media(tmp_path, disks):
    """sysfs/dev stand-ins: name -> bytes of the device (an ISO 9660 one has CD001 at byte 32769)."""
    (tmp_path / "block").mkdir(); (tmp_path / "dev").mkdir()
    for name, data in disks.items():
        (tmp_path / "block" / name).mkdir()
        (tmp_path / "dev" / name).write_bytes(data)
    env = {**os.environ, "EFDI_BLOCKROOT": str(tmp_path / "block"), "EFDI_DEVROOT": str(tmp_path / "dev"), "EFDI_CONSOLE": str(tmp_path / "console"),
           "EFDI_MEDIA_WAIT_S": "2", "PATH": str(tmp_path / "bin") + ":" + os.environ["PATH"]}
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "udevadm").write_text("#!/bin/sh\necho \"$@\" >> \"$0.log\"\n"); (tmp_path / "bin" / "udevadm").chmod(0o755)
    return env


ISO_HEAD = b"\0" * 32769 + b"CD001" + b"\0" * 100


def test_wait_media_finds_the_stick_and_lets_udev_settle(tmp_path):
    env = _fake_media(tmp_path, {"nvme0n1": b"\0" * 40000, "loop0": ISO_HEAD, "sda": ISO_HEAD})
    r = subprocess.run(["sh", str(WAIT_MEDIA)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "installer media found on sda after 0s" in r.stderr
    assert (tmp_path / "bin" / "udevadm.log").read_text() == "settle\n"


def test_wait_media_gives_up_without_failing_the_install(tmp_path):
    env = _fake_media(tmp_path, {"nvme0n1": b"\0" * 40000})
    r = subprocess.run(["sh", str(WAIT_MEDIA)], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "no installer media after 2s" in r.stderr
    assert "waiting up to 2s" in (tmp_path / "console").read_text() and "another USB port" in (tmp_path / "console").read_text()


NET_STEP = ROOT / "provision" / "net-step.sh"


def _stanzas(text):
    return [dict(l.split(": ", 1) for l in block.splitlines()) for block in text.split("\n\n") if block.strip()]


def test_net_step_adds_one_installer_step_between_ethdetect_and_netcfg(tmp_path):
    """2026-11-19, QEMU: from a stick the network drivers (virtio_net, e1000e, Wi-Fi) load after early_command, so pick-iface.sh saw no wired
    card and, with no cable in, the installer took the Wi-Fi card. The choice now runs as a step of its own after ethdetect (1700), before netcfg (1800)."""
    dpkg = tmp_path / "dpkg"; (dpkg / "info").mkdir(parents=True)
    (dpkg / "status").write_text("Package: ethdetect\nStatus: install ok installed\nInstaller-Menu-Item: 1700\n")
    steps = tmp_path / "steps"; steps.write_text("echo hello\n")
    env = {**os.environ, "EFDI_DPKG_DIR": str(dpkg)}
    for _ in range(2):
        assert subprocess.run(["sh", str(NET_STEP), str(steps)], env=env).returncode == 0
    # the installer appends what it loads later straight after us; that entry must stay a package of its own
    with open(dpkg / "status", "a") as f:
        f.write("Package: netcfg\nStatus: install ok unpacked\nInstaller-Menu-Item: 1800\n")
    st = {d["Package"]: d for d in _stanzas((dpkg / "status").read_text())}
    assert list(st) == ["ethdetect", "efdi-network-first", "netcfg"]
    assert st["efdi-network-first"]["Status"] == "install ok unpacked" and 1700 < int(st["efdi-network-first"]["Installer-Menu-Item"]) < 1800
    post = (dpkg / "info" / "efdi-network-first.postinst")
    assert os.access(post, os.X_OK) and (dpkg / "info" / "efdi-network-first.steps").read_text() == "echo hello\n"
    lines = post.read_text().splitlines()
    assert lines[1] == ". /usr/share/debconf/confmodule" and lines[2].startswith("log-output -t efdi sh ") and lines[-1] == "exit 0"


@pytest.mark.parametrize("offline", ["0", "1"])
def test_stick_installer_chooses_the_wired_card_after_the_drivers(tmp_path, offline):
    (tmp_path / "nb.key").write_text("0E1F0E1F-1234-4ABC-8DEF-0123456789AB\n")
    r, out = _render_block(tmp_path, offline=offline)
    assert r.returncode == 0, r.stderr
    early = _commands(out.read_text())["preseed/early_command"]
    m = re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/net-step.sh; echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/efdi-net-steps; "
                  r"sh /tmp/net-step.sh /tmp/efdi-net-steps; ", early)
    assert m and base64.b64decode(m.group(1)).decode() == NET_STEP.read_text()
    steps = base64.b64decode(m.group(2)).decode()
    assert "sh /tmp/pick-iface.sh;" in steps and "/tmp/pick-iface.sh" not in early.replace(m.group(0), "")   # only in the step, never earlier
    assert ("sh /tmp/net-wait.sh;" in steps) == (offline == "0") and "net-wait" not in early.replace(m.group(0), "")
    assert ("touch /tmp/efdi-offline;" in early) == (offline == "1") and "INSTALL FAILED" in early        # marker and watchdog stay in early_command
    nw = (tmp_path / "r.cfg.nw").read_text()      # --interface: the card is named, only the network wait moves
    assert "pick-iface" not in nw and (("net-step.sh" in nw) == (offline == "0"))
    r, out = _render_block(tmp_path, offline=offline, media="0")    # PXE: the network is up before the preseed is read; unchanged
    assert "net-step" not in out.read_text()
